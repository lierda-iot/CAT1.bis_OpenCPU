/**
 * @file demo_sleep_core.c
 * @brief Implementation of the sleep demo's pure-logic seam (host-compilable,
 *        no liot_* header involved).
 *
 * @details
 * Only the C standard library is allowed here (stdio / string). Every SDK call
 * belongs to the shim: the moment someone adds `#include "liot_*.h"` to this
 * file, the host build under test/Makefile fails - that gate is intentional.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-04
 * @version 1.0
 */

#include "demo_sleep_core.h"

#include <stdio.h>
#include <string.h>

/* =========================================================================
 * Query / validate
 * ========================================================================= */

const char *demo_sleep_mode_name(demo_sleep_mode_t mode)
{
    switch (mode) {
    case DEMO_SLEEP_MODE_NORMAL:
        return "normal";
    case DEMO_SLEEP_MODE_LOW:
        return "low";
    case DEMO_SLEEP_MODE_DEEP_LOW:
        return "deep_low";
    default:
        return "invalid";
    }
}

bool demo_sleep_mode_valid(demo_sleep_mode_t mode)
{
    /* Compare as unsigned and only against the upper bound: whether the enum's
     * underlying type is signed or unsigned is compiler-dependent, and a
     * ">= 0" test would be a tautology that -Wtype-limits rejects. Casting to
     * unsigned makes a negative value wrap to a huge number and fail the upper
     * bound, which is the behaviour we want either way. */
    return ((unsigned)mode < (unsigned)DEMO_SLEEP_MODE_MAX);
}

bool demo_sleep_mode_parse(int32_t value, demo_sleep_mode_t *out)
{
    if (out == NULL) {
        return false;
    }
    if (value < (int32_t)DEMO_SLEEP_MODE_NORMAL ||
        value >= (int32_t)DEMO_SLEEP_MODE_MAX) {
        return false;
    }
    *out = (demo_sleep_mode_t)value;
    return true;
}

bool demo_sleep_mode_is_deep(demo_sleep_mode_t mode)
{
    return (mode == DEMO_SLEEP_MODE_DEEP_LOW);
}

bool demo_sleep_timer_sec_valid(uint32_t sec)
{
    if (sec == 0u) {
        return true; /* 0 means "timer not used", which is a legal configuration */
    }
    return (sec >= DEMO_SLEEP_TIMER_SEC_MIN) && (sec <= DEMO_SLEEP_TIMER_SEC_MAX);
}

const char *demo_sleep_wake_name(demo_sleep_wake_src_t src)
{
    switch (src) {
    case DEMO_SLEEP_WAKE_POR:
        return "por";
    case DEMO_SLEEP_WAKE_RTC:
        return "rtc";
    case DEMO_SLEEP_WAKE_PAD:
        return "pad";
    case DEMO_SLEEP_WAKE_LPUART:
        return "lpuart";
    case DEMO_SLEEP_WAKE_LPUSB:
        return "lpusb";
    case DEMO_SLEEP_WAKE_PWRKEY:
        return "pwrkey";
    case DEMO_SLEEP_WAKE_CHARG:
        return "charg";
    case DEMO_SLEEP_WAKE_T3412:
        return "t3412";
    default:
        return "unknown";
    }
}

bool demo_sleep_wake_src_valid(demo_sleep_wake_src_t src)
{
    /* Unsigned upper-bound test only; see demo_sleep_mode_valid(). */
    return ((unsigned)src < (unsigned)DEMO_SLEEP_WAKE_MAX);
}

/* =========================================================================
 * State bookkeeping
 * ========================================================================= */

void demo_sleep_state_init(demo_sleep_state_t *st)
{
    if (st == NULL) {
        return;
    }
    st->mode = DEMO_SLEEP_MODE_NORMAL;
    st->prev_mode = DEMO_SLEEP_MODE_NORMAL;
    st->timer_sec = 0u;
    st->wake_count = 0u;
}

demo_sleep_rc_t demo_sleep_state_set_mode(demo_sleep_state_t *st,
                                          demo_sleep_mode_t mode)
{
    if ((st == NULL) || !demo_sleep_mode_valid(mode)) {
        return DEMO_SLEEP_ERR_PARAM;
    }
    if (st->mode == mode) {
        return DEMO_SLEEP_NOOP;
    }
    st->prev_mode = st->mode;
    st->mode = mode;
    return DEMO_SLEEP_OK;
}

demo_sleep_rc_t demo_sleep_state_arm(demo_sleep_state_t *st, uint32_t sec)
{
    if ((st == NULL) || !demo_sleep_timer_sec_valid(sec)) {
        return DEMO_SLEEP_ERR_PARAM;
    }
    if (st->timer_sec == sec) {
        return DEMO_SLEEP_NOOP;
    }
    st->timer_sec = sec;
    return DEMO_SLEEP_OK;
}

void demo_sleep_state_note_wake(demo_sleep_state_t *st)
{
    if (st == NULL) {
        return;
    }
    st->wake_count++;
}

/* =========================================================================
 * Boot decision
 * ========================================================================= */

demo_sleep_rc_t demo_sleep_boot_plan(const demo_sleep_boot_in_t *in,
                                     demo_sleep_plan_t *out)
{
    bool woke;

    if ((in == NULL) || (out == NULL)) {
        return DEMO_SLEEP_ERR_PARAM;
    }
    if (!demo_sleep_wake_src_valid(in->wake_src) ||
        !demo_sleep_mode_valid(in->mode) ||
        !demo_sleep_timer_sec_valid(in->boot_autostart_sec)) {
        return DEMO_SLEEP_ERR_PARAM;
    }

    (void)memset(out, 0, sizeof(*out));

    /* Only POR counts as a real cold boot. Every other wake source (UNKNOWN
     * fallback included) means "we were just woken up": stay awake, do not
     * sleep again, and record this wake-up. */
    woke = (in->wake_src != DEMO_SLEEP_WAKE_POR);

    if (woke) {
        out->mode = DEMO_SLEEP_MODE_NORMAL;
        out->apply_mode = false; /* already NORMAL after a wake-up; do not resend */
        out->arm_timer = false;
        out->timer_sec = 0u;
        out->report_wake = true;
        return DEMO_SLEEP_OK;
    }

    out->mode = in->mode;
    out->report_wake = false;
    out->arm_timer = (in->boot_autostart_sec > 0u);
    out->timer_sec = in->boot_autostart_sec;
    /* Only an explicit autostart budget really enters sleep; without one the
     * demo stays awake and waits for AT. */
    out->apply_mode = out->arm_timer;
    return DEMO_SLEEP_OK;
}

/* =========================================================================
 * Formatting
 * ========================================================================= */

int demo_sleep_format_status(const demo_sleep_state_t *st, char *out, size_t cap)
{
    int n;

    if ((st == NULL) || (out == NULL) || (cap == 0u)) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }
    /* Cast to unsigned and print with %u: uint32_t is unsigned long on ARM
     * newlib but unsigned int on the host gcc, so %u + cast is correct on both. */
    n = snprintf(out, cap, "mode=%u,sec=%u,wake=%u,prev=%u",
                 (unsigned)st->mode,
                 (unsigned)st->timer_sec,
                 (unsigned)st->wake_count,
                 (unsigned)st->prev_mode);
    if ((n < 0) || ((size_t)n >= cap)) {
        return (int)DEMO_SLEEP_ERR_BUFFER;
    }
    return n;
}

int demo_sleep_format_mode_range(char *out, size_t cap)
{
    int n;

    if ((out == NULL) || (cap == 0u)) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }
    n = snprintf(out, cap, "(0-%u)", (unsigned)(DEMO_SLEEP_MODE_MAX - 1));
    if ((n < 0) || ((size_t)n >= cap)) {
        return (int)DEMO_SLEEP_ERR_BUFFER;
    }
    return n;
}

int demo_sleep_format_timer_range(char *out, size_t cap)
{
    int n;

    if ((out == NULL) || (cap == 0u)) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }
    n = snprintf(out, cap, "(0,%u-%u)",
                 (unsigned)DEMO_SLEEP_TIMER_SEC_MIN,
                 (unsigned)DEMO_SLEEP_TIMER_SEC_MAX);
    if ((n < 0) || ((size_t)n >= cap)) {
        return (int)DEMO_SLEEP_ERR_BUFFER;
    }
    return n;
}

/* =========================================================================
 * Peripheral quiesce plan
 * ========================================================================= */

const char *demo_sleep_pwr_step_name(demo_sleep_pwr_step_t step)
{
    switch (step) {
    case DEMO_SLEEP_PWR_AUDIO:
        return "audio";
    case DEMO_SLEEP_PWR_GSENSOR:
        return "gsensor";
    case DEMO_SLEEP_PWR_EXTFLASH:
        return "extflash";
    case DEMO_SLEEP_PWR_LCD:
        return "lcd";
    case DEMO_SLEEP_PWR_BAT_ADC:
        return "batadc";
    case DEMO_SLEEP_PWR_RAIL3V3:
        return "rail3v3";
    default:
        return "invalid";
    }
}

bool demo_sleep_pwr_step_valid(demo_sleep_pwr_step_t step)
{
    return ((unsigned)step < (unsigned)DEMO_SLEEP_PWR_MAX);
}

bool demo_sleep_pwr_mask_valid(unsigned mask)
{
    return ((mask & ~DEMO_SLEEP_PWR_ALL_MASK) == 0u);
}

bool demo_sleep_pwr_mask_has(unsigned mask, demo_sleep_pwr_step_t step)
{
    if (!demo_sleep_pwr_step_valid(step)) {
        return false;
    }
    return ((mask & DEMO_SLEEP_PWR_BIT(step)) != 0u);
}

demo_sleep_pwr_rail_decision_t demo_sleep_pwr_rail_decision(bool main_cut,
                                                             bool keep_aon33,
                                                             bool deep_target)
{
    demo_sleep_pwr_rail_decision_t decision;

    if (deep_target) {
        /* DEEP_LOW has measured entry requirements: keep the main rail high,
         * cut the AON rail and always drop the AON power control. The keep
         * lever only applies to SLEEP1. */
        decision.lower_main_3v3 = false;
        decision.lower_aon_3v3 = true;
        decision.aon_power_off = true;
        return decision;
    }

    decision.lower_main_3v3 = main_cut;
    decision.lower_aon_3v3 = !keep_aon33;
    decision.aon_power_off = !keep_aon33;
    return decision;
}

int demo_sleep_pwr_plan(unsigned mask, demo_sleep_pwr_step_t *out, size_t cap)
{
    unsigned step;
    int count = 0;

    if (out == NULL) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }
    if (!demo_sleep_pwr_mask_valid(mask)) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }

    /* Walk the enum in declaration order: that order is the execution order,
     * and the rail step is last on purpose. */
    for (step = 0u; step < (unsigned)DEMO_SLEEP_PWR_MAX; ++step) {
        if ((mask & DEMO_SLEEP_PWR_BIT(step)) == 0u) {
            continue;
        }
        if ((size_t)count >= cap) {
            return (int)DEMO_SLEEP_ERR_BUFFER;
        }
        out[count] = (demo_sleep_pwr_step_t)step;
        count++;
    }
    return count;
}

int demo_sleep_format_pwr(unsigned mask, char *out, size_t cap)
{
    int n;

    if ((out == NULL) || (cap == 0u)) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }
    if (!demo_sleep_pwr_mask_valid(mask)) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }
    n = snprintf(out, cap,
                 "mask=%u,audio=%u,gsensor=%u,extflash=%u,lcd=%u,batadc=%u,rail=%u",
                 mask,
                 demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_AUDIO) ? 1u : 0u,
                 demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_GSENSOR) ? 1u : 0u,
                 demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_EXTFLASH) ? 1u : 0u,
                 demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_LCD) ? 1u : 0u,
                 demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_BAT_ADC) ? 1u : 0u,
                 demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_RAIL3V3) ? 1u : 0u);
    if ((n < 0) || ((size_t)n >= cap)) {
        return (int)DEMO_SLEEP_ERR_BUFFER;
    }
    return n;
}
