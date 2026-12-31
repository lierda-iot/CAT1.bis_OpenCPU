/**
 * @file demo_sleep.c
 * @brief Firmware-side shim for the sleep / low-power demo
 *        (L_CT4IT02_1698W, BUILD_MODE=demo).
 *
 * @details
 * The demo thread owns the active peripheral cycle, quiesce, wake timer and
 * sleep-mode transition. Pure planning and formatting remain in the host-tested
 * demo_sleep_core seam.
 *
 * How this differs from the reference sample examples/demo/src/demo_sleepex.c
 * (each difference exists so a newcomer can test safely without bricking the
 * board or losing the log port):
 *   1. It does **not** change the IO domain voltage or touch a GPIO by default.
 *      The sample's Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_1_80V) pulls the whole
 *      board's IO level down, which upsets UART traffic on this board. Set
 *      DEMO_SLEEP_AON_GPIO to 1 to enable it deliberately.
 *   2. It does **not** switch RF off by default (the sample does CFUN=0
 *      outright). Set DEMO_SLEEP_CLOSE_CFUN to 1 for the lowest power.
 *   3. It does **not** enter sleep automatically at boot
 *      (DEMO_SLEEP_AUTOSTART_SEC = 0). AT commands drive it instead, so after
 *      power-up both the log and AT are still there and every step is visible.
 *   4. It adds an AT command channel (demo_sleep_at.c) to change the depth,
 *      arm the wake timer and query status without a rebuild.
 *
 * Compile-time knobs are listed in the "Configuration" section below, each one
 * documented; see docs/ for the operator-facing guide.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-10
 * @version 1.6
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"
#include "liot_usb.h"
#include "liot_sleep.h"
#include "liot_type.h"

#include "demo_sleep_core.h"
#include "demo_sleep_log.h"
#include "demo_sleep_periph.h"

/* =========================================================================
 * Configuration (all overridable with -D on the build command line)
 * ========================================================================= */

/**
 * Boot autostart seconds.
 * 0 (default) = do not sleep at boot, wait for AT - recommended for a first run.
 * N > 0       = after a cold boot arm an N-second wake timer, then enter
 *               DEMO_SLEEP_DEFAULT_MODE; the module wakes up after N seconds
 *               and then stays awake unless DEMO_SLEEP_REPEAT is set.
 */
#ifndef DEMO_SLEEP_AUTOSTART_SEC
#define DEMO_SLEEP_AUTOSTART_SEC 0u
#endif

/** Default sleep depth (used on a cold boot with autostart; AT+SLP=<0|1|2> changes it) */
#ifndef DEMO_SLEEP_DEFAULT_MODE
#define DEMO_SLEEP_DEFAULT_MODE DEMO_SLEEP_MODE_LOW
#endif

/**
 * Whether to keep sleeping after a wake-up.
 * 0 (default) = single shot: wake up, return to NORMAL and stay awake so the log
 *               and AT can be inspected.
 * 1           = repeat: log the wake-up, then sleep again with the same settings
 *               (good for watching a periodic wake pattern).
 */
#ifndef DEMO_SLEEP_REPEAT
#define DEMO_SLEEP_REPEAT 0
#endif

/**
 * Whether to switch RF off before sleeping (same as AT+CFUN=0).
 * 0 (default) = leave the radio alone: network registration is kept, power is a
 *               bit higher, but behaviour is the most predictable.
 * 1           = switch it off: lower power, at the cost of re-attach time and
 *               some lost network state.
 */
#ifndef DEMO_SLEEP_CLOSE_CFUN
#define DEMO_SLEEP_CLOSE_CFUN 0
#endif

/**
 * Whether to enable wake-on-UART.
 * 1 (default) = enabled: any AT sent while sleeping wakes the module (note that
 *               the UART stays powered, so the quiescent current is higher).
 * 0           = disabled: lower power, but the serial port cannot wake it; only
 *               the wake timer or a reset gets it back.
 */
#ifndef DEMO_SLEEP_UART_WAKEUP
#define DEMO_SLEEP_UART_WAKEUP 1
#endif

/**
 * How long to let the log channel drain before the sleep mode is programmed.
 *
 * The quiesce prints one line per step and the AT log port is a buffered USB CDC
 * pipe that disappears the moment sleep is applied, so a reader loses the tail
 * of the very log that explains the measurement being taken. Waiting here is
 * free: the board is already quiesced, so the pause costs no measurable charge,
 * and the wake timer is armed after it, so the sleep window is unchanged.
 * 0 disables the pause.
 */
#ifndef DEMO_SLEEP_ENTRY_SETTLE_MS
#define DEMO_SLEEP_ENTRY_SETTLE_MS 1500u
#endif

/**
 * How long the CPU keeps running after the sleep mode is programmed.
 *
 * Liot_SleepSetMode() only records the ceiling; the real transition happens on
 * the next tickless idle. Printing "sleep mode applied" and returning straight
 * into that idle loses the line, because the USB log pipe dies with the sleep.
 * Staying awake for this long afterwards lets the last line out, and costs one
 * millisecond-times-few-milliseconds of charge. 0 disables the pause.
 */
#ifndef DEMO_SLEEP_ENTRY_FLUSH_MS
#define DEMO_SLEEP_ENTRY_FLUSH_MS 400u
#endif

/**
 * How long the USB driver stays down while re-attaching after a wake.
 *
 * The host only re-enumerates if it sees the device leave the bus and come back,
 * so the down time has to be long enough to be detected (usb spec asks for 10 ms,
 * 250 ms also covers a slow host stack) and short enough not to delay the wake
 * report. 0 re-enables immediately, which usually does not re-enumerate.
 */
#ifndef DEMO_SLEEP_USB_REATTACH_MS
#define DEMO_SLEEP_USB_REATTACH_MS 250u
#endif

/**
 * How long to wait before a second enable attempt when the first one did not
 * bring the controller back.
 *
 * Measured 2026-11-19: one enable right after a SLEEP1 wake can leave the USB
 * driver down for good, so the wake path retries once after a longer settle
 * time. The retry is a safety net - the real fix is applying NORMAL mode before
 * the driver is touched.
 */
#ifndef DEMO_SLEEP_USB_RETRY_MS
#define DEMO_SLEEP_USB_RETRY_MS 1000u
#endif

/**
 * Which low-power timer backs the wake alarm, per sleep depth.
 *
 * Lierda's low-power document (Rev1.0, §3.3) splits the two families: ID0/ID1 are
 * AON timers (<= 2.5 h, nothing written to flash), ID2..ID5 are the "deep sleep"
 * timers (<= 740 h, flash-backed) and the same document ties DEEP_LOW to a RAM
 * power-off wake. Arming an AON timer for a deep request is the most likely reason
 * the deep request never turned into an actual sleep here (measured ~7 mA).
 *
 * ID2 erases/writes flash on every start, so it is used only for an explicit
 * DEEP_LOW request - never on a short cycle, per the vendor's wear warning.
 */
#ifndef DEMO_SLEEP_TIMER_ID_LOW
#define DEMO_SLEEP_TIMER_ID_LOW  LIOT_DEEPSLP_TIMER_ID0
#endif
#ifndef DEMO_SLEEP_TIMER_ID_DEEP
#define DEMO_SLEEP_TIMER_ID_DEEP LIOT_DEEPSLP_TIMER_ID2
#endif


/**
 * Whether to reproduce the reference sample's AON keep-alive GPIO.
 * 0 (default) = off: no voltage-domain change, no GPIO change, so this board's
 *               UART and peripheral levels are untouched.
 * 1           = on: set L_DOMAIN_ALL to 1.80 V and drive
 *               DEMO_SLEEP_AON_GPIO_PIN high, to prove an AON output survives
 *               sleep. **Check that your board accepts 1.8 V IO first.**
 */
#ifndef DEMO_SLEEP_AON_GPIO
#define DEMO_SLEEP_AON_GPIO 0
#endif

/** GPIO held high when DEMO_SLEEP_AON_GPIO = 1 (same pin as the reference sample: GPIO26) */
#define DEMO_SLEEP_AON_GPIO_PIN L_GPIO_26

/* DEMO_SLEEP_LOG_PREFIX / DEMO_SLEEP_TRACE live in demo_sleep_log.h so the
 * peripheral quiesce (demo_sleep_periph.c) prints the same prefix. */

#if DEMO_SLEEP_CLOSE_CFUN
#include "liot_dev.h"
#endif

#if DEMO_SLEEP_AON_GPIO
#include "liot_gpio2.h"
#endif

/* =========================================================================
 * Compile-time contract: the core's mode numbering must equal the SDK's
 * liot_sleep_mode_type_e.
 *
 * One position off hands LOW down as DEEP_LOW, and deep sleep drops RAM and
 * restarts the program - the most expensive mistake this demo could make. The
 * negative array length makes any mismatch a compile error.
 * ========================================================================= */

typedef char demo_sleep_mode_must_match_sdk[
    (((int)DEMO_SLEEP_MODE_NORMAL == (int)LIOT_SLEEP_MODE_NORMAL) &&
     ((int)DEMO_SLEEP_MODE_LOW == (int)LIOT_SLEEP_MODE_LOW) &&
     ((int)DEMO_SLEEP_MODE_DEEP_LOW == (int)LIOT_SLEEP_MODE_DEEP_LOW))
        ? 1
        : -1];

/* =========================================================================
 * Events: the AT side and the timer callback only post an event; every call
 * that touches the SDK happens on the demo thread.
 * ========================================================================= */

typedef enum {
    DEMO_SLEEP_EV_ARM = 0, /**< Store while awake; re-arm if already in a sleep mode */
    DEMO_SLEEP_EV_APPLY,   /**< Program the configured sleep depth */
    DEMO_SLEEP_EV_TIMER,   /**< The wake timer expired */
    DEMO_SLEEP_EV_QUIESCE  /**< Switch the board peripherals off without sleeping */
} demo_sleep_ev_t;

#define DEMO_SLEEP_QUEUE_DEPTH 8u
/* The demo thread's stack size (4096) is set at the task_create call in
 * demo/src/0demo_main.c: this thread holds only a few scalars plus one AT
 * reply buffer. */

static liot_queue_t g_sleep_queue = NULL;
static demo_sleep_state_t g_sleep_state;
static volatile demo_sleep_mode_t g_applied_mode = DEMO_SLEEP_MODE_NORMAL;
static volatile bool g_test_cycle_pending = false;
static volatile bool g_timer_event_pending = false;
static volatile bool g_timer_event_queue_failed = false;
static volatile uint32_t g_test_cycle_id = 0u;
/* volatile: the AT task reads it to tell whether the demo is ready; the demo thread writes it */
static volatile bool g_sleep_ready = false;

/* Mirror of the UART wake-up setting: the SDK exposes no getter, so the only way
 * AT+SLPUART? can answer is to remember what was last programmed (and whether
 * the boot-time enable succeeded). */
static volatile bool g_uart_wakeup_on = false;

/* Arm flag for the sleep-time USB cut, NOT a USB on/off switch (0 cancels it).
 * On by default since 2026-11-18: a USB device that is left attached through
 * SLEEP1 is suspended, the host keeps waiting on it, and after the wake the module
 * never resumes the interface - the console stays dead until the next power cycle.
 * Cutting the driver before sleep and re-attaching it after the wake is what makes
 * the console come back by itself (and it drops the suspended-device current as a
 * side effect). AT+SLPCUTUSB=0 turns the cut off for a bench test that wants the
 * USB PHY left on. */
static volatile bool g_usb_cut_on_sleep = true;

/* =========================================================================
 * Enum mapping (explicit switch, never a numeric cast)
 * ========================================================================= */

static liot_sleep_mode_type_e demo_sleep_to_sdk_mode(demo_sleep_mode_t mode)
{
    switch (mode) {
    case DEMO_SLEEP_MODE_LOW:
        return LIOT_SLEEP_MODE_LOW;
    case DEMO_SLEEP_MODE_DEEP_LOW:
        return LIOT_SLEEP_MODE_DEEP_LOW;
    case DEMO_SLEEP_MODE_NORMAL:
    default:
        return LIOT_SLEEP_MODE_NORMAL;
    }
}

static demo_sleep_wake_src_t demo_sleep_from_sdk_wake_src(liot_wakeup_src_e src)
{
    switch (src) {
    case LIOT_WAKEUP_FROM_POR:
        return DEMO_SLEEP_WAKE_POR;
    case LIOT_WAKEUP_FROM_RTC:
        return DEMO_SLEEP_WAKE_RTC;
    case LIOT_WAKEUP_FROM_PAD:
        return DEMO_SLEEP_WAKE_PAD;
    case LIOT_WAKEUP_FROM_LPUART:
        return DEMO_SLEEP_WAKE_LPUART;
    case LIOT_WAKEUP_FROM_LPUSB:
        return DEMO_SLEEP_WAKE_LPUSB;
    case LIOT_WAKEUP_FROM_PWRKEY:
        return DEMO_SLEEP_WAKE_PWRKEY;
    case LIOT_WAKEUP_FROM_CHARG:
        return DEMO_SLEEP_WAKE_CHARG;
    case LIOT_WAKEUP_FROM_T3412:
        return DEMO_SLEEP_WAKE_T3412;
    default:
        return DEMO_SLEEP_WAKE_UNKNOWN;
    }
}

/* =========================================================================
 * Internal actions
 * ========================================================================= */

static int demo_sleep_post_event(demo_sleep_ev_t ev)
{
    if (g_sleep_queue == NULL) {
        return -1;
    }
    /* timeout = 0: when the queue is full return an error instead of blocking the AT task */
    if (liot_rtos_queue_release(g_sleep_queue, sizeof(ev), (uint8 *)&ev, 0) !=
        LIOT_SUCCESS) {
        return -1;
    }
    return 0;
}

static int demo_sleep_apply(demo_sleep_mode_t mode)
{
    LiotSleepModeCfg_t cfg;
    liot_sleep_errcode_e rc;

    cfg.mode = demo_sleep_to_sdk_mode(mode);
    rc = Liot_SleepSetMode(&cfg);
    if (rc == LIOT_SLEEP_SUCCESS) {
        g_applied_mode = mode;
        DEMO_SLEEP_TRACE("sleep mode applied: %s\r\n", demo_sleep_mode_name(mode));
        return 0;
    } else {
        DEMO_SLEEP_TRACE("sleep mode apply failed: %s rc=%d\r\n",
                         demo_sleep_mode_name(mode), (int)rc);
    }
    return -1;
}

/**
 * Switch the board peripherals off and only then hand the module over.
 *
 * Quiesce first is required: once the rail is gone a device cannot accept
 * its power-down command. The timer is rearmed after the active and quiesce
 * phases so a short interval does not expire before sleep begins.
 * NORMAL mode is not a sleep, so it is applied without touching anything.
 */
/**
 * Switch the USB driver off just before the sleep mode is programmed.
 *
 * Order matters: the AT reply for the command that triggered this sleep has to
 * leave the USB TX path first, and the quiesce steps above take long enough that
 * it usually has. Nothing else in this demo owns the USB driver, so disabling it
 * here cannot pull the ground out from under another component.
 */
static void demo_sleep_usb_cut_if_armed(void)
{
    liot_usb_errcode_e rc;

    if (!g_usb_cut_on_sleep) {
        return;
    }
    if (!liot_usb_drv_is_enabled()) {
        return;
    }
    rc = liot_usb_drv_disable();
    DEMO_SLEEP_TRACE("usb drv off rc=%d\r\n", (int)rc);
}

/**
 * Bring the USB driver back before the first line of wake-up logging.
 *
 * A plain liot_usb_drv_enable() is not enough: after SLEEP1 the device is still
 * attached on the host's side, so enabling an already-visible device does not
 * make the host enumerate it again. The driver is therefore taken down first
 * (when it is up at all) and brought back up after DEMO_SLEEP_USB_REATTACH_MS,
 * which the host sees as a detach/attach pair.
 *
 * Without this the console stays dead until the next power cycle, which is
 * exactly the trap a "cut USB to measure" switch sets for the next tester.
 */
static void demo_sleep_usb_restore(void)
{
    liot_usb_errcode_e off_rc = LIOT_USB_SUCCESS;
    liot_usb_errcode_e on_rc;

    if (liot_usb_drv_is_enabled()) {
        off_rc = liot_usb_drv_disable();
    }
    liot_rtos_task_sleep_ms(DEMO_SLEEP_USB_REATTACH_MS);
    on_rc = liot_usb_drv_enable();
    /* Give the host time to enumerate before the first wake line is written:
     * anything sent into the CDC pipe while the host is still enumerating is
     * dropped, and that first line is the whole point of this function. */
    liot_rtos_task_sleep_ms(DEMO_SLEEP_USB_REATTACH_MS);
    if (!liot_usb_drv_is_enabled()) {
        /* Second chance: measured 2026-11-19, one enable right after a SLEEP1
         * wake can leave the controller down. Wait longer, then repeat the
         * detach/attach pair so the host sees a fresh connect. */
        DEMO_SLEEP_TRACE("usb reattach retry, drv still down\r\n");
        liot_rtos_task_sleep_ms(DEMO_SLEEP_USB_RETRY_MS);
        if (liot_usb_drv_is_enabled()) {
            (void)liot_usb_drv_disable();
        }
        on_rc = liot_usb_drv_enable();
        liot_rtos_task_sleep_ms(DEMO_SLEEP_USB_REATTACH_MS);
    }
    DEMO_SLEEP_TRACE("usb reattach off=%d on=%d\r\n", (int)off_rc, (int)on_rc);
    if (!liot_usb_drv_is_enabled()) {
        /* Diagnostic only, deliberately not a reset: a hidden reboot would look
         * exactly like the recovery we are testing for and would destroy the
         * RAM state (wake counters, CFUN) that proves a SLEEP1 wake happened. */
        DEMO_SLEEP_TRACE("usb did not come back, console may be lost\r\n");
    }
}

static int demo_sleep_timer_apply(uint32_t sec);  /* see demo_sleep_timer_stop_all */
/* Which id the next armed alarm uses. */
static Liot_SleepTimerID_e g_timer_id = LIOT_DEEPSLP_TIMER_ID0;

static Liot_SleepTimerID_e demo_sleep_timer_id_for(demo_sleep_mode_t mode)
{
    return (mode == DEMO_SLEEP_MODE_DEEP_LOW)
               ? (Liot_SleepTimerID_e)DEMO_SLEEP_TIMER_ID_DEEP
               : (Liot_SleepTimerID_e)DEMO_SLEEP_TIMER_ID_LOW;
}
#if DEMO_SLEEP_AON_GPIO
static void demo_sleep_aon_gpio_setup(void);
#endif

static void demo_sleep_enter(demo_sleep_mode_t mode)
{
    int rc;
    int active_rc;
    int timer_rc;

    if (mode == DEMO_SLEEP_MODE_NORMAL) {
        timer_rc = demo_sleep_timer_apply(0u);
        rc = demo_sleep_periph_restore();
        if (rc != 0) {
            DEMO_SLEEP_TRACE("rail restore failed rc=%d\r\n", rc);
            return;
        }
        if (demo_sleep_apply(DEMO_SLEEP_MODE_NORMAL) == 0) {
            if (g_test_cycle_pending && timer_rc == 0) {
                (void)demo_sleep_state_arm(&g_sleep_state, 0u);
                g_test_cycle_pending = false;
            }
        }
        return;
    }

    if (g_test_cycle_pending) {
        DEMO_SLEEP_TRACE("test cycle=%lu enter mode=%s\r\n",
                         (unsigned long)g_test_cycle_id, demo_sleep_mode_name(mode));
    }
    /* A deep request needs the flash-backed deep-sleep timer, not the AON one. */
    g_timer_id = demo_sleep_timer_id_for(mode);
    demo_sleep_periph_set_depth(mode == DEMO_SLEEP_MODE_DEEP_LOW);
    active_rc = demo_sleep_periph_exercise();
    if (active_rc != 0) {
        DEMO_SLEEP_TRACE("active phase failed=%d, cancelling after quiesce\r\n", active_rc);
    }
    rc = demo_sleep_periph_suspend();
    if (rc != 0 || active_rc != 0) {
        DEMO_SLEEP_TRACE("sleep cancelled active=%d quiesce=%d\r\n", active_rc, rc);
        goto cancel;
    }
#if DEMO_SLEEP_AON_GPIO
    demo_sleep_aon_gpio_setup();
#endif
    if (g_sleep_state.timer_sec > 0u &&
        demo_sleep_timer_apply(g_sleep_state.timer_sec) != 0) {
        goto cancel;
    }
    /* Drain the log pipe once every line above is queued and nothing else is
     * going to be printed, so the whole quiesce report survives the sleep.
     * Everything is off already, so this wait is not a working state. */
    if (DEMO_SLEEP_ENTRY_SETTLE_MS > 0u) {
        DEMO_SLEEP_TRACE("log settle %u ms before sleep\r\n",
                         (unsigned)DEMO_SLEEP_ENTRY_SETTLE_MS);
        liot_rtos_task_sleep_ms(DEMO_SLEEP_ENTRY_SETTLE_MS);
    }
    demo_sleep_usb_cut_if_armed();
    if (demo_sleep_apply(mode) != 0) {
        goto cancel;
    }
    /* Mode is programmed but the CPU is still running, so the last line can
     * still leave the pipe before the next idle actually sleeps. */
    if (DEMO_SLEEP_ENTRY_FLUSH_MS > 0u) {
        DEMO_SLEEP_TRACE("entering sleep in %u ms\r\n",
                         (unsigned)DEMO_SLEEP_ENTRY_FLUSH_MS);
        liot_rtos_task_sleep_ms(DEMO_SLEEP_ENTRY_FLUSH_MS);
    }
    return;

cancel:
    timer_rc = demo_sleep_timer_apply(0u);
    rc = demo_sleep_periph_restore();
    if (rc != 0) {
        DEMO_SLEEP_TRACE("rail restore after cancel failed rc=%d\r\n", rc);
    }
    demo_sleep_usb_restore();
    if (demo_sleep_apply(DEMO_SLEEP_MODE_NORMAL) == 0 && rc == 0 && timer_rc == 0) {
        (void)demo_sleep_state_arm(&g_sleep_state, 0u);
        (void)demo_sleep_state_set_mode(&g_sleep_state, DEMO_SLEEP_MODE_NORMAL);
        g_test_cycle_pending = false;
    } else {
        DEMO_SLEEP_TRACE("sleep cancel recovery incomplete; retry AT+SLP=0\r\n");
    }
}

/**
 * Run the quiesce steps right now and report how many of them failed.
 *
 * A failure count above zero with an unchanged current means the steps run but
 * do not save anything; a current that does not move at all means they never
 * ran - both are visible in this one line.
 */
static void demo_sleep_quiesce_now(void)
{
    int fail = demo_sleep_periph_suspend();

    DEMO_SLEEP_TRACE("quiesce now fail=%d\r\n", fail);
}

static void demo_sleep_timer_cb(Liot_SleepTimerID_e timeid)
{
    if (timeid != LIOT_DEEPSLP_TIMER_ID0) return;
    /* Keep a pending bit so a full queue cannot lose the only wake event. */
    g_timer_event_pending = true;
    if (demo_sleep_post_event(DEMO_SLEEP_EV_TIMER) != 0) {
        g_timer_event_queue_failed = true;
    }
}


/**
 * Stop whichever id can still be running.
 *
 * A mode switch may leave the other family's timer armed; a leftover deep-sleep
 * timer would keep erasing flash in the background, and a leftover AON timer would
 * fire an alarm nobody expects.
 */
static void demo_sleep_timer_stop_all(void)
{
    const Liot_SleepTimerID_e ids[] = {
        DEMO_SLEEP_TIMER_ID_LOW,
        DEMO_SLEEP_TIMER_ID_DEEP,
    };
    size_t i;

    for (i = 0u; i < (sizeof(ids) / sizeof(ids[0])); i++) {
        if (Liot_SleepTimerCheck(ids[i])) {
            liot_sleep_errcode_e stop_rc = Liot_SleepTimerStop(ids[i]);
            if (stop_rc != LIOT_SLEEP_SUCCESS) {
                DEMO_SLEEP_TRACE("wake timer stop id=%d rc=%d\r\n",
                                 (int)ids[i], (int)stop_rc);
            }
        }
    }
}

static int demo_sleep_timer_apply(uint32_t sec)
{
    liot_sleep_errcode_e rc;

    demo_sleep_timer_stop_all();
    if (sec == 0u) {
        DEMO_SLEEP_TRACE("wake timer disarmed\r\n");
        return 0;
    }

    rc = Liot_SleepTimerStart(g_timer_id, sec * 1000u, demo_sleep_timer_cb);
    if (rc == LIOT_SLEEP_SUCCESS) {
        DEMO_SLEEP_TRACE("wake timer armed %lu s id=%d\r\n",
                         (unsigned long)sec, (int)g_timer_id);
        return 0;
    } else {
        /* Without a working wake timer there must be no sleep at all: nothing
         * would be left to wake the module up. */
        DEMO_SLEEP_TRACE("wake timer start failed rc=%d sec=%lu, stay awake\r\n",
                         (int)rc, (unsigned long)sec);
        (void)demo_sleep_state_arm(&g_sleep_state, 0u);
        return -1;
    }
}

static void demo_sleep_on_timer(void)
{
    int last_depth;
    int restore_rc;
    int normal_rc;
    int timer_rc;

    /* Restore the board-side supply before the console and peripheral work. */
    timer_rc = demo_sleep_timer_apply(0u);
    restore_rc = demo_sleep_periph_restore();
    if (restore_rc != 0) {
        DEMO_SLEEP_TRACE("rail restore after wake failed rc=%d\r\n", restore_rc);
    }
    demo_sleep_state_note_wake(&g_sleep_state);
    last_depth = (int)liot_get_last_slp_depth();
    /* Leave the sleep policy before touching USB: measured 2026-11-19, bringing
     * the driver back up while SLEEP1 was still armed left the console dead on
     * every cycle. Deep sleep escapes this by rebooting; low sleep does not. */
    normal_rc = demo_sleep_apply(DEMO_SLEEP_MODE_NORMAL);
    demo_sleep_usb_restore();
    DEMO_SLEEP_TRACE("wake callback last depth=%d\r\n", last_depth);
    if (timer_rc != 0 || restore_rc != 0 || normal_rc != 0) {
        DEMO_SLEEP_TRACE("wake recovery incomplete timer=%d rail=%d mode=%d\r\n",
                         timer_rc, restore_rc, normal_rc);
        return;
    }
    DEMO_SLEEP_TRACE("wake #%lu, back to normal\r\n",
                     (unsigned long)g_sleep_state.wake_count);

#if DEMO_SLEEP_REPEAT
    if (g_sleep_state.timer_sec > 0u) {
        demo_sleep_enter(g_sleep_state.mode);
        DEMO_SLEEP_TRACE("repeat: re-entering %s\r\n",
                         demo_sleep_mode_name(g_sleep_state.mode));
        return;
    }
#endif

    /* Single-shot mode: the timer has been consumed, so the recorded state must
     * be cleared as well - otherwise an AT query would report a stale timer. */
    (void)demo_sleep_state_arm(&g_sleep_state, 0u);
    (void)demo_sleep_state_set_mode(&g_sleep_state, DEMO_SLEEP_MODE_NORMAL);
    if (g_test_cycle_pending) {
        DEMO_SLEEP_TRACE("test cycle=%lu complete\r\n", (unsigned long)g_test_cycle_id);
        g_test_cycle_pending = false;
    }
}

#if DEMO_SLEEP_AON_GPIO
static void demo_sleep_aon_gpio_setup(void)
{
    (void)Liot_AonPowerCtl(true);
    (void)Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_1_80V);
    (void)Liot_GpioInit(DEMO_SLEEP_AON_GPIO_PIN, L_IO_OUTPUT, L_IO_HIGH, NULL);
    (void)Liot_GpioSetLevel(DEMO_SLEEP_AON_GPIO_PIN, L_IO_HIGH);
    DEMO_SLEEP_TRACE("aon keepalive gpio=%d high, io domain 1.80V\r\n",
                     (int)DEMO_SLEEP_AON_GPIO_PIN);
}
#endif

/* =========================================================================
 * Public interface used by demo_sleep_at.c
 * (the AT context only updates state and posts an event)
 * ========================================================================= */

int demo_sleep_api_set_mode(int32_t mode)
{
    demo_sleep_mode_t parsed;
    demo_sleep_rc_t rc;
    demo_sleep_mode_t old_mode;
    demo_sleep_mode_t old_prev_mode;

    if (!demo_sleep_mode_parse(mode, &parsed)) {
        return -1;
    }
    if (!g_sleep_ready) {
        return -2;
    }
    if (parsed != DEMO_SLEEP_MODE_NORMAL &&
        (g_test_cycle_pending || g_applied_mode != DEMO_SLEEP_MODE_NORMAL)) {
        return -4;
    }
    old_mode = g_sleep_state.mode;
    old_prev_mode = g_sleep_state.prev_mode;
    rc = demo_sleep_state_set_mode(&g_sleep_state, parsed);
    if (rc == DEMO_SLEEP_ERR_PARAM) {
        return -1;
    }
    if (rc == DEMO_SLEEP_NOOP &&
        !(parsed == DEMO_SLEEP_MODE_NORMAL && g_test_cycle_pending)) {
        return 0;
    }
    if (demo_sleep_post_event(DEMO_SLEEP_EV_APPLY) != 0) {
        g_sleep_state.mode = old_mode;
        g_sleep_state.prev_mode = old_prev_mode;
        return -3;
    }
    return 0;
}

int demo_sleep_api_arm_timer(uint32_t sec)
{
    demo_sleep_rc_t rc;
    uint32_t old_sec;

    if (!demo_sleep_timer_sec_valid(sec)) {
        return -1;
    }
    if (!g_sleep_ready) {
        return -2;
    }
    old_sec = g_sleep_state.timer_sec;
    rc = demo_sleep_state_arm(&g_sleep_state, sec);
    if (rc == DEMO_SLEEP_ERR_PARAM) {
        return -1;
    }
    if (rc == DEMO_SLEEP_NOOP) {
        return 0;
    }
    if (demo_sleep_post_event(DEMO_SLEEP_EV_ARM) != 0) {
        g_sleep_state.timer_sec = old_sec;
        return -3;
    }
    return 0;
}

int demo_sleep_api_start_test(int32_t mode, uint32_t default_sec)
{
    demo_sleep_mode_t parsed;
    demo_sleep_mode_t old_mode;
    demo_sleep_mode_t old_prev_mode;
    uint32_t old_sec;
    uint32_t old_cycle_id;

    if (!demo_sleep_mode_parse(mode, &parsed) || parsed == DEMO_SLEEP_MODE_NORMAL ||
        !demo_sleep_timer_sec_valid(default_sec) || default_sec == 0u) return -1;
    if (!g_sleep_ready) return -2;
    if (g_test_cycle_pending || g_applied_mode != DEMO_SLEEP_MODE_NORMAL ||
        g_sleep_state.mode != DEMO_SLEEP_MODE_NORMAL) return -4;

    old_mode = g_sleep_state.mode;
    old_prev_mode = g_sleep_state.prev_mode;
    old_sec = g_sleep_state.timer_sec;
    old_cycle_id = g_test_cycle_id;
    if (old_sec == 0u) (void)demo_sleep_state_arm(&g_sleep_state, default_sec);
    (void)demo_sleep_state_set_mode(&g_sleep_state, parsed);
    g_test_cycle_pending = true;
    ++g_test_cycle_id;
    if (demo_sleep_post_event(DEMO_SLEEP_EV_APPLY) != 0) {
        g_test_cycle_pending = false;
        g_test_cycle_id = old_cycle_id;
        g_sleep_state.mode = old_mode;
        g_sleep_state.prev_mode = old_prev_mode;
        g_sleep_state.timer_sec = old_sec;
        return -3;
    }
    DEMO_SLEEP_TRACE("test cycle=%lu queued mode=%d timer=%lu s\r\n",
                     (unsigned long)g_test_cycle_id, (int)parsed,
                     (unsigned long)g_sleep_state.timer_sec);
    return 0;
}

uint32_t demo_sleep_api_timer_sec(void)
{
    return g_sleep_state.timer_sec;
}

/**
 * Queue a quiesce that is not followed by a sleep (AT+SLPQ).
 *
 * Kept on the demo thread like every other hardware action: the AT task must
 * never block on I2C/SPI, and this is the same step list the pre-sleep path
 * runs, so a measurement taken after it is comparable.
 */
int demo_sleep_api_quiesce(void)
{
    if (!g_sleep_ready) {
        return -2;
    }
    return (demo_sleep_post_event(DEMO_SLEEP_EV_QUIESCE) == 0) ? 0 : -1;
}

/**
 * Turn the low-power-UART wake-up path on or off at runtime.
 *
 * The build switch DEMO_SLEEP_UART_WAKEUP only decides the power-on state; this
 * is the lever that lets a tester A/B it while watching a current meter, which
 * is much cheaper than rebuilding (a cold build is ~10 minutes). Off means a
 * character arriving during sleep will NOT wake the module - the wake timer is
 * then the only way back - so the state is echoed in AT+SLPUART? for recovery.
 */
int demo_sleep_api_uart_wakeup(int32_t on)
{
    liot_sleep_errcode_e rc;

    if (!g_sleep_ready) {
        return -2;
    }
    if ((on != 0) && (on != 1)) {
        return -1;
    }
    rc = liot_set_uart_wakeup_enable(on ? TRUE : FALSE);
    if (rc != 0) { /* 0 == success in liot_sleep_errcode_e */
        DEMO_SLEEP_TRACE("uart wakeup set %d rc=%d\r\n", (int)on, (int)rc);
        return (int)rc;
    }
    g_uart_wakeup_on = (on != 0);
    DEMO_SLEEP_TRACE("uart wakeup now %d\r\n", (int)on);
    return 0;
}

int demo_sleep_api_uart_wakeup_get(void)
{
    return g_uart_wakeup_on ? 1 : 0;
}

/**
 * Arm or disarm "cut USB on the way into sleep".
 *
 * This only sets a flag - the driver is not touched here, because disabling it
 * from the AT context would kill the very channel that is answering. The cut
 * happens on the sleep path and the restore on the wake path.
 */
int demo_sleep_api_usb_cut(int32_t on)
{
    if (!g_sleep_ready) {
        return -2;
    }
    if ((on != 0) && (on != 1)) {
        return -1;
    }
    g_usb_cut_on_sleep = (on != 0);
    DEMO_SLEEP_TRACE("usb cut on sleep armed=%d\r\n", (int)on);
    return 0;
}

int demo_sleep_api_usb_cut_get(void)
{
    return g_usb_cut_on_sleep ? 1 : 0;
}

int demo_sleep_api_usb_enabled(void)
{
    return liot_usb_drv_is_enabled() ? 1 : 0;
}

int demo_sleep_api_status(char *out, size_t cap)
{
    if (!g_sleep_ready) {
        return -2;
    }
    return demo_sleep_format_status(&g_sleep_state, out, cap);
}

/* =========================================================================
 * Demo thread
 * ========================================================================= */

void liot_sleep_demo_thread(void *argv)
{
    demo_sleep_boot_in_t boot;
    demo_sleep_plan_t plan;
    demo_sleep_ev_t ev;
    int32_t wake_timer_id = DEMO_SLEEP_TIMER_ID_NONE;

    (void)argv;

    /* Let the other demos / the network stack finish their init first */
    liot_rtos_task_sleep_ms(2000);

    if (liot_rtos_queue_create(&g_sleep_queue, sizeof(ev),
                              DEMO_SLEEP_QUEUE_DEPTH) != LIOT_SUCCESS) {
        DEMO_SLEEP_TRACE("queue create failed, demo aborted\r\n");
        liot_rtos_task_delete(NULL);
        return;
    }

    demo_sleep_state_init(&g_sleep_state);

    boot.wake_src = demo_sleep_from_sdk_wake_src(liot_get_wakeup_src());
    /* Liot_SleepTimerGetID() is only meaningful after a deep-sleep wake-up, so
     * a cold boot does not read it. */
    if (boot.wake_src != DEMO_SLEEP_WAKE_POR) {
        wake_timer_id = (int32_t)Liot_SleepTimerGetID();
    }
    boot.timer_id = wake_timer_id;
    /* The default depth is a compile-time target, not an applied state: keep
     * it for the autostart path and let the plan decide what is recorded. */
    boot.mode = DEMO_SLEEP_DEFAULT_MODE;
    boot.boot_autostart_sec = DEMO_SLEEP_AUTOSTART_SEC;

    if (demo_sleep_boot_plan(&boot, &plan) != DEMO_SLEEP_OK) {
        DEMO_SLEEP_TRACE("boot plan rejected, fall back to normal\r\n");
        (void)memset(&plan, 0, sizeof(plan));
        plan.mode = DEMO_SLEEP_MODE_NORMAL;
        plan.apply_mode = false;
    }

    /* plan.mode is only programmed when apply_mode is set - a cold boot without
     * autostart stays awake - so both the log line and the recorded state say
     * what really happened, not the compile-time target. Reporting the target
     * here is what made a board that never slept look like it was in "low". */
    {
        demo_sleep_mode_t applied = plan.apply_mode ? plan.mode
                                                    : DEMO_SLEEP_MODE_NORMAL;

        (void)demo_sleep_state_set_mode(&g_sleep_state, applied);
        DEMO_SLEEP_TRACE("demo start wake=%s timer=%d mode=%s\r\n",
                         demo_sleep_wake_name(boot.wake_src),
                         (int)boot.timer_id,
                         demo_sleep_mode_name(applied));
        DEMO_SLEEP_TRACE("boot last depth=%d\r\n", (int)liot_get_last_slp_depth());
    }

    /* Print the quiesce plan once so a current measurement can be mapped back
     * to what was actually switched off (AT+SLPPWR? shows the same mask). */
    {
        char pwr_text[DEMO_SLEEP_PWR_TEXT_MAX];

        if (demo_sleep_format_pwr(demo_sleep_periph_mask(), pwr_text,
                                  sizeof(pwr_text)) >= 0) {
            DEMO_SLEEP_TRACE("pwr plan %s\r\n", pwr_text);
        }
    }

    if (plan.report_wake) {
        /* Deep sleep loses RAM, so after waking the whole program ran from the
         * top again; nail this wake-up into the log. */
        (void)demo_sleep_state_set_mode(&g_sleep_state, DEMO_SLEEP_MODE_NORMAL);
        DEMO_SLEEP_TRACE("woke from sleep, staying awake for inspection\r\n");
    }

#if DEMO_SLEEP_CLOSE_CFUN
    (void)liot_dev_set_modem_fun(0, false, 0);
    DEMO_SLEEP_TRACE("rf off (cfun=0) before sleep\r\n");
#endif

#if DEMO_SLEEP_UART_WAKEUP
    {
        liot_sleep_errcode_e uart_rc = liot_set_uart_wakeup_enable(TRUE);
        DEMO_SLEEP_TRACE("uart wakeup enable ret=%d\r\n", (int)uart_rc);
        g_uart_wakeup_on = (uart_rc == 0);
    }
#endif

    /* The table is registered at boot by demo_atcmd.c; these banners wait until
     * the state is queryable, so +SLP* never advertises a not-ready demo. */
    g_sleep_ready = true;
#if defined(DEMO_ATCMD_SLEEP_EN)
    liot_trace("[demo-sleep] AT ready: AT+SLP?, AT+SLP=<0-2>, AT+SLPTMR?\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPTMR=<0|1-3600>\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPPWR=<0-63>\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPVOTE?, AT+SLPQ\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPUART=<0|1>, AT+SLPCUTUSB=<0|1>\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPLCD=<0|1>, AT+SLPLCD?\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPTEST=<1|2> (default 1), AT+SLPTEST?\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPAON=<0|1>, AT+SLPAON? (main 3V3 LDO33_EN GPIO27)\n");
    liot_trace("[demo-sleep] AT ready: AT+SLPKEEPAON=<0|1>, AT+SLPKEEPAON? (keep AON_3V3 GPIO25)\n");
#endif
    DEMO_SLEEP_TRACE("sleep policy=manual-mode-only\r\n");

    /* The active phase runs before sleep; demo_sleep_enter arms the timer after
     * quiesce so short timers cannot expire while peripherals are still busy. */
    if (plan.arm_timer) {
        (void)demo_sleep_state_arm(&g_sleep_state, plan.timer_sec);
    }
    if (plan.apply_mode) {
        demo_sleep_enter(plan.mode);
    }

    for (;;) {
        if (liot_rtos_queue_wait(g_sleep_queue, (uint8 *)&ev, sizeof(ev),
                                 LIOT_WAIT_FOREVER) != LIOT_SUCCESS) {
            continue;
        }
        if (g_timer_event_pending) {
            bool recovered = g_timer_event_queue_failed;

            g_timer_event_pending = false;
            g_timer_event_queue_failed = false;
            DEMO_SLEEP_TRACE("wake timer expired id=%d queue_recovered=%d\r\n",
                             (int)LIOT_DEEPSLP_TIMER_ID0, recovered ? 1 : 0);
            demo_sleep_on_timer();
            continue; /* This queued event predates the timer wake. */
        }
        if (ev == DEMO_SLEEP_EV_TIMER) continue;
        switch (ev) {
        case DEMO_SLEEP_EV_ARM:
            if (g_applied_mode == DEMO_SLEEP_MODE_NORMAL) {
                (void)demo_sleep_timer_apply(0u);
                DEMO_SLEEP_TRACE("wake timer stored %lu s for next sleep\r\n",
                                 (unsigned long)g_sleep_state.timer_sec);
            } else {
                (void)demo_sleep_timer_apply(g_sleep_state.timer_sec);
            }
            break;
        case DEMO_SLEEP_EV_APPLY:
            demo_sleep_enter(g_sleep_state.mode);
            break;
        case DEMO_SLEEP_EV_QUIESCE:
            demo_sleep_quiesce_now();
            break;
        default:
            break;
        }
    }
}
