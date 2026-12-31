/**
 * @file demo_sleep_at.c
 * @brief AT command channel for the sleep demo: AT+SLP / AT+SLPTMR /
 *        AT+SLPPWR / AT+SLPVOTE? / AT+SLPQ / AT+SLPUART / AT+SLPCUTUSB /
 *        AT+SLPLCD / AT+SLPTEST / AT+SLPAON / AT+SLPKEEPAON.
 *
 * @details
 * Why AT: everything the sleep demo does shows up as "the serial port went quiet
 * and then came back", which is hard to test with a fixed boot sequence. With
 * these commands a tester can change the sleep depth, arm or clear the wake
 * timer, switch board peripherals off and query the current state without
 * rebuilding and reflashing.
 *
 *   AT+SLP?            read status     -> +SLP: mode=0,sec=30,wake=0,prev=0
 *   AT+SLP=<mode>      set depth       -> 0=normal 1=low 2=deep_low
 *   AT+SLP=?           query range     -> +SLP: (0-2)
 *   AT+SLPTMR?         read timer      -> +SLPTMR: 30
 *   AT+SLPTMR=<sec>    arm / clear     -> 0=clear, 1..3600=arm
 *   AT+SLPTMR=?        query range     -> +SLPTMR: (0,1-3600)
 *   AT+SLPPWR?         read quiesce    -> +SLPPWR: mask=31,audio=1,...
 *   AT+SLPPWR=<mask>   set quiesce     -> bit0=audio bit1=gsensor bit2=extflash
 *                                          bit3=lcd bit4=batadc bit5=rail3v3
 *   AT+SLPPWR=?        query range     -> +SLPPWR: (0-63)
 *   AT+SLPVOTE?        sleep diagnosis -> vote table + last depth, changes nothing
 *   AT+SLPQ            quiesce now     -> run the steps right away, no sleep
 *   AT+SLPUART=<0|1>   UART wake-up    -> 1=enabled, 0=disabled (timer-only wake)
 *   AT+SLPCUTUSB=<0|1>  arm USB cut     -> 1=arm sleep-time cut, 0=cancel (arm flag)
 *   AT+SLPLCD=<0|1>    panel presence  -> 1=fitted, 0=no panel (skip LCD actions)
 *   AT+SLPLCD?         read presence   -> +SLPLCD: present=<0|1>
 *   AT+SLPTEST         one-key low-power test (default SLEEP1)
 *   AT+SLPTEST=<1|2>   enter SLEEP1=low / SLEEP2=deep_low
 *   AT+SLPTEST?        read status     -> +SLP: mode=0,sec=0,wake=0,prev=0
 *   AT+SLPTEST=?       query range     -> +SLPTEST: (1,2)
 *   AT+SLPAON=<0|1>    main 3V3 cut  -> 1=lower LDO33_EN (GPIO27) on sleep
 *                                     (historical name; the AON rail is GPIO25)
 *   AT+SLPAON?         read lever      -> +SLPAON: cut=<0|1>
 *   AT+SLPAON=?        query range     -> +SLPAON: (0,1)
 *   AT+SLPKEEPAON=<0|1> keep AON_3V3 (LDOAON33_EN / GPIO25) high in SLEEP1
 *                                     1=keep, 0=legacy (SLEEP2 ignores it)
 *   AT+SLPKEEPAON?     read lever      -> +SLPKEEPAON: keep=<0|1>
 *   AT+SLPKEEPAON=?    query range     -> +SLPKEEPAON: (0,1)
 *
 * Parse and reply only: every real SDK action goes through demo_sleep_api_* to
 * the demo thread. The AT task context never drives the sleep state machine
 * itself.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-10
 * @version 1.6
 */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "liot_at_cmd.h"
#include "liot_log.h"
#include "liot_power.h"

#include "demo_sleep_core.h"
#include "demo_sleep_periph.h"

/* Interface provided by the shim (demo_sleep.c) */
int demo_sleep_api_set_mode(int32_t mode);
int demo_sleep_api_arm_timer(uint32_t sec);
int demo_sleep_api_start_test(int32_t mode, uint32_t default_sec);
uint32_t demo_sleep_api_timer_sec(void);
int demo_sleep_api_status(char *out, size_t cap);
int demo_sleep_api_quiesce(void);
int demo_sleep_api_uart_wakeup(int32_t on);
int demo_sleep_api_uart_wakeup_get(void);
int demo_sleep_api_usb_cut(int32_t on);
int demo_sleep_api_usb_cut_get(void);
int demo_sleep_api_usb_enabled(void);

/* Longest status string is "mode=2,sec=3600,wake=4294967295,prev=2"; 48 is
 * already enough, 72 leaves headroom. */
#define DEMO_SLEEP_AT_BUF 72

/* One-key test entry arms this wake timer only when none is set, so the module
 * always comes back without extra setup. */
#define DEMO_SLEEP_TEST_TIMER_SEC 60

/* "+SLPPWR: " + the 58-byte mask text + terminator */
#define DEMO_SLEEP_AT_PWR_BUF (DEMO_SLEEP_PWR_TEXT_MAX + 16)

/**
 * @brief Parse the AT argument field into a decimal integer (strict: the whole
 *        string must be numeric).
 * @return true on success
 *
 * Nothing else is accepted: `AT+SLP=1abc`, `AT+SLP=` and `AT+SLP= 1` are all
 * rejected. Being strict beats strtol's tolerance here - an AT command should
 * report an error rather than guess what the user meant.
 */
static bool demo_sleep_at_parse_long(const char *text, long *out)
{
    char *end = NULL;
    long value;

    if ((text == NULL) || (out == NULL) || (text[0] == '\0')) {
        return false;
    }
    value = strtol(text, &end, 10);
    if ((end == text) || (end == NULL) || (*end != '\0')) {
        return false;
    }
    *out = value;
    return true;
}

/** Build the AT+SLP READ/SET reply body (without the trailing "OK") */
static int demo_sleep_at_status_text(char *buf, size_t cap)
{
    char status[DEMO_SLEEP_AT_BUF];
    int n;

    if (demo_sleep_api_status(status, sizeof(status)) < 0) {
        return -1;
    }
    n = snprintf(buf, cap, "+SLP: %s", status);
    if ((n < 0) || ((size_t)n >= cap)) {
        return -1;
    }
    return n;
}

liot_at_result_enum_type demo_sleep_at_slp(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_BUF + 8];

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long mode = 0;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &mode)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (demo_sleep_api_set_mode((int32_t)mode) != 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (demo_sleep_at_status_text(response, sizeof(response)) < 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        liot_trace("[demo-sleep] AT set mode=%d\n", (int)mode);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    case LIOT_AT_CMD_READ:
        if (demo_sleep_at_status_text(response, sizeof(response)) < 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_TEST: {
        char range[16];
        int n;

        if (demo_sleep_format_mode_range(range, sizeof(range)) < 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        n = snprintf(response, sizeof(response), "+SLP: %s", range);
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

/**
 * @brief AT+SLPTEST: one-key entry into the lowest-power mode for measurement.
 *
 * A thin wrapper over the manual AT+SLP=<mode> path: it queues the same
 * active-phase + quiesce + sleep sequence, so no separate "switch the
 * peripherals off" step is needed beforehand. Default (no argument) enters
 * SLEEP1 (low); =2 enters SLEEP2 (deep_low). To make it genuinely one-key, a
 * default 60 s wake timer is armed only when none is currently set - the tester
 * never has to pre-arm a timer just to get the module back.
 *
 * Whether the quiesce also cuts the main 3V3 rail LDO33_EN (L_GPIO_27) is a
 * separate run-time lever, AT+SLPAON=<0|1> (the command keeps the historical
 * "AON" name: the AON rail itself is L_GPIO_25 and always cut by the rail step).
 * The SDK AT parser supports only one argument
 * per command, so it cannot be a second parameter here; keeping it independent
 * also lets AT+SLP=1 use the same setting. The trace below records what the
 * one-key request actually carried into the sleep path.
 */
liot_at_result_enum_type demo_sleep_at_slptest(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_BUF + 8];
    long m = 1;  /* default: SLEEP1 */
    int n;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET:
        if (input->args_count > 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (input->args_count == 1) {
            if (!demo_sleep_at_parse_long(input->arg, &m)) {
                return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
            }
        }
        if ((m != 1) && (m != 2)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (demo_sleep_api_start_test((int32_t)m, DEMO_SLEEP_TEST_TIMER_SEC) != 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        liot_trace("[demo-sleep] AT one-key test mode=%ld aon3v3_cut=%d timer=%lu s\n",
                   m, demo_sleep_periph_aon3v3_cut() ? 1 : 0,
                   (unsigned long)demo_sleep_api_timer_sec());
        break;
    case LIOT_AT_CMD_READ:
    case LIOT_AT_CMD_TEST:
        break;
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    if (input->op == LIOT_AT_CMD_TEST) {
        n = snprintf(response, sizeof(response), "+SLPTEST: (1,2)");
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }

    if (demo_sleep_at_status_text(response, sizeof(response)) < 0) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
}

/**
 * @brief AT+SLPAON: run-time lever for the main 3V3 (LDO33_EN / L_GPIO_27) cut.
 *
 * The command keeps its historical "AON" name; it really cuts the main rail.
 * Polarity: 1 = lower L_GPIO_27 together with the AON rail in the rail3v3
 * quiesce step, 0 = keep it high (the default). SET only records a RAM flag; the
 * GPIO is driven by the demo thread right before sleep and restored on wake, so
 * nothing is switched off from the AT context. READ reports the lever, which
 * is what AT+SLPTEST=1 will carry into its one-key sleep.
 */
liot_at_result_enum_type demo_sleep_at_slpaon(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_BUF];
    int n;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long cut = 0;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &cut)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if ((cut != 0) && (cut != 1)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        demo_sleep_periph_aon3v3_cut_set(cut != 0);
        break;
    }
    case LIOT_AT_CMD_READ:
        break;
    case LIOT_AT_CMD_TEST:
        n = snprintf(response, sizeof(response), "+SLPAON: (0,1)");
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    n = snprintf(response, sizeof(response), "+SLPAON: cut=%d",
                 demo_sleep_periph_aon3v3_cut() ? 1 : 0);
    if ((n < 0) || ((size_t)n >= sizeof(response))) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    liot_trace("[demo-sleep] AT aon_v3_3 cut=%d gpio=27\n",
               demo_sleep_periph_aon3v3_cut() ? 1 : 0);
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
}

/**
 * @brief AT+SLPKEEPAON: keep AON_3V3 (LDOAON33_EN / L_GPIO_25) high in SLEEP1.
 *
 * Unlike the historical AT+SLPAON name (which controls the MAIN 3V3 rail
 * LDO33_EN / L_GPIO_27), this command names the AON rail explicitly. SET only
 * records a RAM flag: 1 skips both lowering L_GPIO_25 and Liot_AonPowerCtl(false)
 * in the rail3v3 step, while the main rail still follows AT+SLPAON. 0 keeps the
 * legacy behaviour. SLEEP2 (deep_low) ignores the lever because deep sleep
 * requires the AON domain to be powered down. Nothing is driven from the AT
 * context; the demo thread applies the flag in its next rail step.
 */
liot_at_result_enum_type demo_sleep_at_slpkepaon(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_BUF];
    int n;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long keep = 0;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &keep)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if ((keep != 0) && (keep != 1)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        demo_sleep_periph_aon33_keep_set(keep != 0);
        break;
    }
    case LIOT_AT_CMD_READ:
        break;
    case LIOT_AT_CMD_TEST:
        n = snprintf(response, sizeof(response), "+SLPKEEPAON: (0,1)");
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    n = snprintf(response, sizeof(response), "+SLPKEEPAON: keep=%d",
                 demo_sleep_periph_aon33_keep() ? 1 : 0);
    if ((n < 0) || ((size_t)n >= sizeof(response))) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    liot_trace("[demo-sleep] AT keep_aon33=%d\n",
               demo_sleep_periph_aon33_keep() ? 1 : 0);
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
}

liot_at_result_enum_type demo_sleep_at_slptmr(const liot_atCommand_Input *input)
{
    char response[24];

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long sec = 0;
        int n;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &sec)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        /* Reject the sign first: casting a negative to uint32 turns it into an
         * astronomical value and the error message would be meaningless. The
         * upper bound is left to demo_sleep_timer_sec_valid() in the core so the
         * range is defined in exactly one place. */
        if ((sec < 0) || (demo_sleep_api_arm_timer((uint32_t)sec) != 0)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        n = snprintf(response, sizeof(response), "+SLPTMR: %lu",
                     (unsigned long)demo_sleep_api_timer_sec());
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        liot_trace("[demo-sleep] AT arm timer=%ld s\n", sec);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    case LIOT_AT_CMD_READ: {
        int n = snprintf(response, sizeof(response), "+SLPTMR: %lu",
                         (unsigned long)demo_sleep_api_timer_sec());
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    case LIOT_AT_CMD_TEST: {
        char range[20];
        int n;

        if (demo_sleep_format_timer_range(range, sizeof(range)) < 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        n = snprintf(response, sizeof(response), "+SLPTMR: %s", range);
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

/**
 * @brief AT+SLPPWR: read or write the peripheral quiesce mask.
 *
 * The mask has one bit per demo_sleep_pwr_step_t. Changing it only records the
 * bits - nothing is switched off here - so a tester can prepare a measurement
 * while the module is awake and the hardware changes happen on the demo thread
 * right before the next sleep. That also means the AT layer needs no queue
 * event: it is plain RAM, not a sleep-state change.
 *
 * Reply is always the mask in force, as "mask=<n>,<name>=<0|1>,...", so a wrong
 * bit number shows up immediately instead of after the next wake-up.
 */
liot_at_result_enum_type demo_sleep_at_slppwr(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_PWR_BUF];
    char text[DEMO_SLEEP_PWR_TEXT_MAX];
    int n;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long mask = 0;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &mask)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        /* The range check lives in the core (DEMO_SLEEP_PWR_ALL_MASK), so a
         * negative value and a bit past the last step are rejected alike. */
        if ((mask < 0) || (demo_sleep_periph_set_mask((unsigned)mask) != 0)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        break;
    }
    case LIOT_AT_CMD_READ:
        break;
    case LIOT_AT_CMD_TEST:
        n = snprintf(response, sizeof(response), "+SLPPWR: (0-%u)",
                     (unsigned)DEMO_SLEEP_PWR_ALL_MASK);
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    if (demo_sleep_format_pwr(demo_sleep_periph_mask(), text, sizeof(text)) < 0) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    n = snprintf(response, sizeof(response), "+SLPPWR: %s", text);
    if ((n < 0) || ((size_t)n >= sizeof(response))) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    liot_trace("[demo-sleep] AT pwr mask=%u\n", (unsigned)demo_sleep_periph_mask());
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
}

/**
 * @brief AT+SLPVOTE?: dump the sleep vote table and the last sleep depth.
 *
 * The one question a current measurement cannot answer by itself: who refuses
 * the sleep right now. liot_check_sleep_vote_status() prints every voting
 * subsystem with its verdict, and the last depth says whether a sleep was ever
 * reached (depth 0/1 - active/idle - means it never went down at all).
 *
 * Read-only: nothing here changes the sleep state, so it is safe at any time.
 */
liot_at_result_enum_type demo_sleep_at_slpvote(const liot_atCommand_Input *input)
{
    liot_at_result_enum_type reply;
    liot_sleep_errcode_e vote_rc;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }
    if (input->op != LIOT_AT_CMD_READ) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    /* Reply before dumping: the vote table is raw log output and must not be
     * taken for the command result by the host parser.
     *
     * On basePkg F9D_A liot_check_sleep_vote_status() links but prints nothing
     * (the image carries no vote strings at all), so its return code is all it
     * can contribute - printing it keeps the silence from looking like a bug
     * in this command. The depth is the part that always works: 0/1 means the
     * module never reached slp1, 2/3 mean it did. */
    reply = liot_atcmd_reply(input->atHandle, LIOT_AT_OK, NULL);
    vote_rc = liot_check_sleep_vote_status();
    liot_trace("[demo-sleep] vote rc=%d depth=%d wake=%d\n",
               (int)vote_rc,
               (int)liot_get_last_slp_depth(),
               (int)liot_get_wakeup_src());
    return reply;
}

/**
 * @brief AT+SLPUART: read or reprogram the low-power-UART wake-up path.
 *
 * Runtime A/B lever for a current measurement: the SDK has no getter, so READ
 * answers from the demo's mirror. Turning it off means the serial port can no
 * longer wake the module - the timer must - which is exactly why the state is
 * readable instead of write-only.
 */
liot_at_result_enum_type demo_sleep_at_slpuart(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_BUF];
    int n;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long on = 0;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &on)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (demo_sleep_api_uart_wakeup((int32_t)on) != 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        break;
    }
    case LIOT_AT_CMD_READ:
        break;
    case LIOT_AT_CMD_TEST:
        n = snprintf(response, sizeof(response), "+SLPUART: (0,1)");
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    n = snprintf(response, sizeof(response), "+SLPUART: %d",
                 demo_sleep_api_uart_wakeup_get());
    if ((n < 0) || ((size_t)n >= sizeof(response))) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
}

/**
 * @brief AT+SLPLCD: read or declare whether an LCD panel is fitted.
 *
 * CON300 has no panel-detect pin and the LCD API has no read-ID call, so the
 * board cannot sense an unplugged QSPI panel by itself. This is the runtime
 * declaration used by the active phase and the quiesce plan: with 0, neither
 * liot_lcd_init() nor any backlight/reset/PWM action runs. RAM only - it never
 * powers the panel up or down, so set it before AT+SLP=1.
 */
liot_at_result_enum_type demo_sleep_at_slplcd(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_BUF];
    int n;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long present = 0;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &present)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if ((present != 0) && (present != 1)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        demo_sleep_periph_lcd_present_set(present != 0);
        break;
    }
    case LIOT_AT_CMD_READ:
        break;
    case LIOT_AT_CMD_TEST:
        n = snprintf(response, sizeof(response), "+SLPLCD: (0,1)");
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    n = snprintf(response, sizeof(response), "+SLPLCD: present=%d",
                 demo_sleep_periph_lcd_present() ? 1 : 0);
    if ((n < 0) || ((size_t)n >= sizeof(response))) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
}

/**
 * @brief AT+SLPCUTUSB: cut the USB driver on the way into sleep.
 *
 * Polarity: 1 = arm the sleep-time USB cut, 0 = cancel (the default). The
 * parameter is an arm flag, NOT the USB state: READ right after SET=1 still
 * reports drv=1 because the driver is not touched here. The console of this
 * demo is the USB AT port, so the driver cannot be touched
 * from the AT context - SET only arms a flag and the demo thread does the cut
 * right before programming the sleep mode, then restores it on wake. READ
 * reports both the armed flag and the live driver state, which is the only way
 * to tell "armed" from "already cut".
 */
liot_at_result_enum_type demo_sleep_at_slpcutusb(const liot_atCommand_Input *input)
{
    char response[DEMO_SLEEP_AT_BUF];
    int n;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        long on = 0;

        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (!demo_sleep_at_parse_long(input->arg, &on)) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (demo_sleep_api_usb_cut((int32_t)on) != 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        break;
    }
    case LIOT_AT_CMD_READ:
        break;
    case LIOT_AT_CMD_TEST:
        n = snprintf(response, sizeof(response), "+SLPCUTUSB: (0,1)");
        if ((n < 0) || ((size_t)n >= sizeof(response))) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }

    n = snprintf(response, sizeof(response), "+SLPCUTUSB: armed=%d,drv=%d",
                 demo_sleep_api_usb_cut_get(), demo_sleep_api_usb_enabled());
    if ((n < 0) || ((size_t)n >= sizeof(response))) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
}

/**
 * @brief AT+SLPQ: run the peripheral quiesce now, without going to sleep.
 *
 * The quiesce normally runs only when a sleep is about to be entered, so on a
 * board that never sleeps there is no way to tell whether the steps work at
 * all. This one runs the same steps on the demo thread and answers "does the
 * current drop right after this?" - no sleep required, no state changed.
 */
liot_at_result_enum_type demo_sleep_at_slpq(const liot_atCommand_Input *input)
{
    if (input == NULL) {
        return LIOT_AT_ERROR;
    }
    if (input->op != LIOT_AT_CMD_EXE) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    if (demo_sleep_api_quiesce() != 0) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    liot_trace("[demo-sleep] AT quiesce now queued\n");
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, NULL);
}
