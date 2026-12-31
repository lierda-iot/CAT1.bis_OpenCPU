/**
 * @file demo_button_pwrkey.c
 * @brief PWRKEY long/short press demo for L_CT4IT02_1698W
 *
 * @details
 * The module exposes exactly one user-visible key, the base-package PWRKEY.
 * This demo takes the key over and gives it two actions:
 *
 *   short press  released before the threshold -> one log line, counted
 *   long press   held to the threshold         -> liot_power_down(LIOT_POWD_NORMAL)
 *
 * The long-press action is switchable at compile time
 * (DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF): with 0 the demo only logs, which is how the
 * behaviour is verified on the bench before the shutdown path is trusted.
 *
 * The shape of this file follows six facts about the base package, measured on
 * components/basePkg/F9D_A/ap_lierda_app.elf with arm-none-eabi-objdump on
 * 2026-11-23:
 *
 *  1. liot_pwrkey_callback_register() (@0xa0d200) overwrites a single callback
 *     slot (`str r3,[gPwrKeyInfo+12]`) and NULL restores the stock callback, so
 *     taking the key over and handing it back are one call each.
 *  2. The stock callback is powerKeyStatusUpdate (@0x8dca70): it shuts the
 *     module down on LIOT_PWRKEY_LONGPRESS. Once this demo registers, that
 *     500 ms stock shutdown is gone and this file is the only thing that can
 *     power the unit off.
 *  3. The threshold is a *signed 16-bit* field: the setter writes it with
 *     `strh` (@0xa0d218) and pwrKeyTask reads it with `ldrsh` (@0x8e077e).
 *     Values outside 1..32767 become a negative tick count, so the range is
 *     enforced at compile time below.
 *  4. The callback runs on pwrKeyTask, whose stack is 512 bytes
 *     (osThreadNew(..., 0x200, prio 25) @0x8e0982). It must not log, allocate
 *     or block: it only pushes one byte into the queue owned by this demo.
 *  5. The event sequence is fixed: PRESS -> [LONGPRESS -> REPEAT every 500 ms]
 *     -> RELEASE, with RELEASE always last. All timing decisions therefore come
 *     from the platform and the state machine needs no timer.
 *  6. liot_power_down() (@0xa0d1c4) asks slpMan to power off and returns 0
 *     immediately, so its return value says nothing about the outcome. The
 *     one-shot latch below exists because of that.
 *
 * Everything that is a decision lives in demo_button_pwrkey_core.h and is covered by
 * test/ on the host; this file is only glue: queue, task, registration, log.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#include <stdbool.h>
#include <stdint.h>

#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"

#include "demo_button_pwrkey.h"

#define DEMO_LOG_PREFIX "[pwrkey]"

/** Queue depth: one press cycle is 3 events (PRESS, LONGPRESS, RELEASE) plus
 *  the REPEATs the callback drops, so 8 leaves room for two full cycles. */
#define DEMO_BUTTON_PWRKEY_QUEUE_DEPTH 8u

/** Wait before touching the key: powerKeyFuncInit()/pwrKeyInit() run during
 *  platform start-up and install the stock callback. Registering earlier would
 *  be overwritten silently (fact 1 in the file header). */
#define DEMO_BUTTON_PWRKEY_BOOT_SETTLE_MS 200u

/* -------------------------------------------------------------------------
 * Compile-time knobs
 *
 * Defaults live in the project Makefile and reach this file as -D so a build
 * without the Makefile (host tooling, manual gcc) still compiles.
 * ------------------------------------------------------------------------- */

#ifndef DEMO_BUTTON_PWRKEY_LONGPRESS_MS
#define DEMO_BUTTON_PWRKEY_LONGPRESS_MS 2000
#endif

#ifndef DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF
#define DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF 1
#endif

#if (DEMO_BUTTON_PWRKEY_LONGPRESS_MS < 1) || (DEMO_BUTTON_PWRKEY_LONGPRESS_MS > 32767)
#error "DEMO_BUTTON_PWRKEY_LONGPRESS_MS must stay within 1..32767 (the base package stores it in a signed 16-bit field)"
#endif

/* The glue passes the platform event value straight through as
 * demo_button_pwrkey_ev_t; a changed enum in the base package must be a build error,
 * not a silent mis-decode at runtime. The casts keep -Wenum-compare quiet about
 * comparing two distinct enum types in a constant expression. */
_Static_assert((int)LIOT_PWRKEY_RELEASE == (int)DEMO_BUTTON_PWRKEY_EV_RELEASE, "event id mismatch");
_Static_assert((int)LIOT_PWRKEY_PRESS == (int)DEMO_BUTTON_PWRKEY_EV_PRESS, "event id mismatch");
_Static_assert((int)LIOT_PWRKEY_LONGPRESS == (int)DEMO_BUTTON_PWRKEY_EV_LONGPRESS, "event id mismatch");
_Static_assert((int)LIOT_PWRKEY_REPEAT == (int)DEMO_BUTTON_PWRKEY_EV_REPEAT, "event id mismatch");

/* -------------------------------------------------------------------------
 * Module state
 * ------------------------------------------------------------------------- */

static liot_queue_t s_queue;        /**< Owned by liot_button_pwrkey_demo_thread */
static demo_button_pwrkey_sm_t s_sm;       /**< Touched by the demo thread only */
static uint32_t s_short_count;      /**< Demo thread only */
static demo_button_pwrkey_ring_t s_ring;   /**< Black box; guarded by the critical section */
static uint32_t s_longpress_ms = (uint32_t)DEMO_BUTTON_PWRKEY_LONGPRESS_MS;

#if DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF
static bool s_latched;              /**< Shutdown already requested */
#endif

/* -------------------------------------------------------------------------
 * Glue
 * ------------------------------------------------------------------------- */

/**
 * @brief Base-package key callback.
 *
 * Runs on pwrKeyTask with a 512-byte stack (fact 4 in the file header): no log,
 * no allocation, no blocking call in here. Only the four platform events are
 * translated and queued; REPEAT is discarded.
 *
 * @param status Platform event.
 */
static void demo_button_pwrkey_pwrkey_cb(liot_pwrkey_statusmode_e status)
{
    uint8_t ev;

    if (s_queue == NULL)
    {
        return;
    }

    switch (status)
    {
        case LIOT_PWRKEY_RELEASE:
            ev = (uint8_t)DEMO_BUTTON_PWRKEY_EV_RELEASE;
            break;

        case LIOT_PWRKEY_PRESS:
            ev = (uint8_t)DEMO_BUTTON_PWRKEY_EV_PRESS;
            break;

        case LIOT_PWRKEY_LONGPRESS:
            ev = (uint8_t)DEMO_BUTTON_PWRKEY_EV_LONGPRESS;
            break;

        case LIOT_PWRKEY_REPEAT:
        default:
            /* Every 500 ms while the key is held; carries nothing new. */
            return;
    }

    /* A full queue drops the event instead of blocking a platform task. With
     * one key and a consumer that only logs, this is a theoretical case. */
    (void)liot_rtos_queue_release(s_queue, sizeof(ev), &ev, LIOT_NO_WAIT);
}

/**
 * @brief Act on a long press: request shutdown (or just log when disabled).
 */
static void demo_button_pwrkey_on_long_press(void)
{
#if DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF
    if (s_latched)
    {
        return;
    }
    s_latched = true;

    liot_trace(DEMO_LOG_PREFIX " long press -> power off\n");

    /* Returns immediately and always 0 (fact 6): the module keeps running for a
     * moment, so the log above is the last evidence of this path. */
    (void)liot_power_down(LIOT_POWD_NORMAL);
#else
    liot_trace(DEMO_LOG_PREFIX " long press (poweroff disabled)\n");
#endif
}

/**
 * @brief Demo task: own the key, then turn events into actions.
 *
 * @param argv Unused.
 */
void liot_button_pwrkey_demo_thread(void *argv)
{
    UINT8 pwrkey_status = 0u;

    (void)argv;

    liot_rtos_task_sleep_ms(DEMO_BUTTON_PWRKEY_BOOT_SETTLE_MS);

    if (liot_rtos_queue_create(&s_queue, sizeof(uint8_t), DEMO_BUTTON_PWRKEY_QUEUE_DEPTH) != LIOT_SUCCESS)
    {
        liot_trace(DEMO_LOG_PREFIX " queue create failed\n");
        liot_rtos_task_delete(NULL);
        return;
    }

    if (liot_pwrkey_shutdown_time_set(DEMO_BUTTON_PWRKEY_LONGPRESS_MS) != LIOT_POWER_POWD_SUCCESS)
    {
        /* Nothing registered yet, so the stock 500 ms shutdown still works. */
        liot_trace(DEMO_LOG_PREFIX " long press time set failed\n");
        liot_rtos_task_delete(NULL);
        return;
    }

    if (liot_pwrkey_callback_register(demo_button_pwrkey_pwrkey_cb) != LIOT_POWER_POWD_SUCCESS)
    {
        (void)liot_pwrkey_callback_register(NULL);
        liot_trace(DEMO_LOG_PREFIX " register failed, stock restored\n");
        liot_rtos_task_delete(NULL);
        return;
    }

    /* A unit switched on by holding the key must not power off when the user
     * finally releases it, so sample the level once and let the core ignore
     * this first cycle. */
    if (liot_get_pwrkey_status(&pwrkey_status) != LIOT_POWER_POWD_SUCCESS)
    {
        pwrkey_status = 0u;
    }
    demo_button_pwrkey_sm_init(&s_sm, pwrkey_status != 0u);

    liot_trace(DEMO_LOG_PREFIX " demo start long=%dms poweroff=%d boot_hold=%d\n",
               (int)DEMO_BUTTON_PWRKEY_LONGPRESS_MS,
               (int)DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF,
               (int)pwrkey_status);

    for (;;)
    {
        uint8_t ev;
        demo_button_pwrkey_act_t act;

        if (liot_rtos_queue_wait(s_queue, &ev, sizeof(ev), LIOT_WAIT_FOREVER) != LIOT_SUCCESS)
        {
            continue;
        }

        act = demo_button_pwrkey_sm_feed(&s_sm, (demo_button_pwrkey_ev_t)ev);

        /* Judge first, then record: the black box keeps the decision, not
         * just the edge, which is what a post-mortem asks for. */
        liot_rtos_enter_critical();
        demo_button_pwrkey_ring_record(&s_ring, (demo_button_pwrkey_ev_t)ev, act,
                               liot_rtos_get_running_time());
        liot_rtos_exit_critical();

        if (act == DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS)
        {
            s_short_count++;
            liot_trace(DEMO_LOG_PREFIX " short press n=%u\n", (unsigned int)s_short_count);
        }
        else if (act == DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS)
        {
            demo_button_pwrkey_on_long_press();
        }
    }
}

/* -------------------------------------------------------------------------
 * Public surface (demo_button_pwrkey.h): black box, injection, threshold
 * ------------------------------------------------------------------------- */

bool demo_button_pwrkey_inject(demo_button_pwrkey_ev_t ev)
{
    uint8_t code = (uint8_t)ev;

    if ((s_queue == NULL) || (ev > DEMO_BUTTON_PWRKEY_EV_REPEAT))
    {
        return false;
    }

    return liot_rtos_queue_release(s_queue, sizeof(code), &code, LIOT_NO_WAIT) == LIOT_SUCCESS;
}

uint16_t demo_button_pwrkey_log_count(void)
{
    uint16_t count;

    liot_rtos_enter_critical();
    count = demo_button_pwrkey_ring_count(&s_ring);
    liot_rtos_exit_critical();

    return count;
}

uint32_t demo_button_pwrkey_log_total(void)
{
    uint32_t total;

    liot_rtos_enter_critical();
    total = demo_button_pwrkey_ring_total(&s_ring);
    liot_rtos_exit_critical();

    return total;
}

bool demo_button_pwrkey_log_peek(uint16_t index, demo_button_pwrkey_rec_t *out)
{
    bool ok;

    if (out == NULL)
    {
        return false;
    }

    liot_rtos_enter_critical();
    ok = demo_button_pwrkey_ring_peek(&s_ring, index, out);
    liot_rtos_exit_critical();

    return ok;
}

void demo_button_pwrkey_log_clear(void)
{
    liot_rtos_enter_critical();
    demo_button_pwrkey_ring_clear(&s_ring);
    liot_rtos_exit_critical();
}

int demo_button_pwrkey_longpress_ms_set(uint32_t ms)
{
    if ((ms < 1u) || (ms > 32767u))
    {
        return -1;
    }

    if (liot_pwrkey_shutdown_time_set(ms) != LIOT_POWER_POWD_SUCCESS)
    {
        return -1;
    }

    s_longpress_ms = ms;
    liot_trace(DEMO_LOG_PREFIX " long press threshold -> %dms\n", (int)ms);

    return 0;
}

uint32_t demo_button_pwrkey_longpress_ms_get(void)
{
    return s_longpress_ms;
}
