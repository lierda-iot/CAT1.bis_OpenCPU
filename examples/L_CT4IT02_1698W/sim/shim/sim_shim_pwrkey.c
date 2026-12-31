/*
 * Power-key stand-in.
 *
 * Compiled for --feature demo and --feature board_map.  The demos react to the
 * power key through the callback slot (liot_pwrkey_callback_register); the board
 * map deliberately does not, and reads the level through liot_get_pwrkey_status
 * with a raised shutdown threshold.  Both surfaces exist here so a page can be
 * driven from the simulator instead of from a finger.
 *
 * Nothing fires on its own.  --pwrkey press|long|release hands an event to the
 * callback, which is the same call the device's key driver would make, so the
 * page's own handler, queue and state machine all run unchanged.
 */
#include <stdio.h>
#include <string.h>

/* liot_power.h is not self-sufficient: it uses UINT8/UINT32 without including the
 * header that defines them, which is why the firmware's include order matters.  It
 * is included first here for that reason (the queue shim gets the same types from
 * liot_os.h). */
#include "liot_os.h"
#include "liot_power.h"

#include "sim_shim.h"

static liot_pwrkey_callback g_callback;
static uint32_t g_shutdown_time_ms;
static uint8_t g_level;          /* 0 = released, 1 = pressed, as liot_get_pwrkey_status reports */
static unsigned g_delivered;

liot_power_errcode_e liot_pwrkey_callback_register(liot_pwrkey_callback pwrkey_cb)
{
    /* NULL is a legal request: the demo's failure path restores the stock slot. */
    g_callback = pwrkey_cb;
    return LIOT_POWER_POWD_SUCCESS;
}

liot_power_errcode_e liot_pwrkey_shutdown_time_set(UINT32 shutdown_time)
{
    g_shutdown_time_ms = shutdown_time;
    return LIOT_POWER_POWD_SUCCESS;
}

liot_power_errcode_e liot_get_pwrkey_status(UINT8 *pwrkey_status)
{
    if (pwrkey_status == NULL) {
        return LIOT_POWER_POWD_INVALID_PARAM_ERR;
    }
    *pwrkey_status = g_level;
    return LIOT_POWER_POWD_SUCCESS;
}

/* ------------------------------------------------------------------ injection */

void sim_shim_pwrkey_inject(liot_pwrkey_statusmode_e mode)
{
    g_level = (mode == LIOT_PWRKEY_RELEASE) ? 0u : 1u;
    if (g_callback != NULL) {
        g_callback(mode);
        g_delivered++;
    }
}

int sim_shim_pwrkey_inject_named(const char *name)
{
    if (name == NULL) {
        return -1;
    }
    if (strcmp(name, "press") == 0) {
        sim_shim_pwrkey_inject(LIOT_PWRKEY_PRESS);
        return 0;
    }
    if (strcmp(name, "long") == 0) {
        sim_shim_pwrkey_inject(LIOT_PWRKEY_LONGPRESS);
        return 0;
    }
    if (strcmp(name, "release") == 0) {
        sim_shim_pwrkey_inject(LIOT_PWRKEY_RELEASE);
        return 0;
    }
    /* A click is the two events a finger produces, in the order the driver
     * produces them.  Pages that act on RELEASE (so a hold cannot toggle first)
     * need this, and one flag is less error-prone than remembering to inject
     * both halves by hand. */
    if (strcmp(name, "click") == 0) {
        sim_shim_pwrkey_inject(LIOT_PWRKEY_PRESS);
        sim_shim_pwrkey_inject(LIOT_PWRKEY_RELEASE);
        return 0;
    }
    return -1;
}

unsigned sim_shim_pwrkey_delivered(void)
{
    return g_delivered;
}

int sim_shim_pwrkey_ready(void)
{
    return g_callback != NULL;
}

uint32_t sim_shim_pwrkey_shutdown_ms(void)
{
    return g_shutdown_time_ms;
}

void sim_shim_pwrkey_reset(void)
{
    g_callback = NULL;
    g_shutdown_time_ms = 0u;
    g_level = 0u;
    g_delivered = 0u;
}

/* ------------------------------------------------------------------- selftest */

static void selftest_callback(liot_pwrkey_statusmode_e mode)
{
    /* The callback is a witness, not a participant: registration and delivery are
     * counted by the shim itself. */
    (void)mode;
}

int sim_shim_pwrkey_selftest(void)
{
    int failures = 0;
    UINT8 level = 0xFFu;

    sim_shim_pwrkey_reset();
    if (liot_pwrkey_shutdown_time_set(1500u) != LIOT_POWER_POWD_SUCCESS ||
        sim_shim_pwrkey_shutdown_ms() != 1500u) {
        fprintf(stderr, "[pwrkey] shutdown time was not stored\n");
        failures++;
    }
    if (liot_pwrkey_callback_register(selftest_callback) != LIOT_POWER_POWD_SUCCESS) {
        fprintf(stderr, "[pwrkey] register failed\n");
        failures++;
    }
    sim_shim_pwrkey_inject(LIOT_PWRKEY_PRESS);
    if (sim_shim_pwrkey_delivered() != 1u) {
        fprintf(stderr, "[pwrkey] press was not delivered\n");
        failures++;
    }
    if (liot_get_pwrkey_status(&level) != LIOT_POWER_POWD_SUCCESS || level != 1u) {
        fprintf(stderr, "[pwrkey] press did not raise the level (%u)\n", (unsigned)level);
        failures++;
    }
    sim_shim_pwrkey_inject(LIOT_PWRKEY_RELEASE);
    if (liot_get_pwrkey_status(&level) != LIOT_POWER_POWD_SUCCESS || level != 0u) {
        fprintf(stderr, "[pwrkey] release did not lower the level (%u)\n", (unsigned)level);
        failures++;
    }
    if (sim_shim_pwrkey_delivered() != 2u) {
        fprintf(stderr, "[pwrkey] release was not delivered (%u)\n",
                (unsigned)sim_shim_pwrkey_delivered());
        failures++;
    }
    /* A NULL registration must not crash the next injection, and the event must not be
     * counted: "delivered" means the page's callback saw it. */
    {
        unsigned before = sim_shim_pwrkey_delivered();

        (void)liot_pwrkey_callback_register(NULL);
        sim_shim_pwrkey_inject(LIOT_PWRKEY_PRESS);
        if (sim_shim_pwrkey_delivered() != before) {
            fprintf(stderr, "[pwrkey] injected with no callback and counted it\n");
            failures++;
        }
    }
    /* Unknown names are refused, not silently mapped. */
    if (sim_shim_pwrkey_inject_named("nonsense") == 0 ||
        sim_shim_pwrkey_inject_named("long") != 0) {
        fprintf(stderr, "[pwrkey] name mapping is wrong\n");
        failures++;
    }
    sim_shim_pwrkey_reset();
    return failures == 0 ? 0 : 1;
}
