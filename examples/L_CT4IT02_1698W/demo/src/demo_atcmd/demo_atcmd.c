/**
 * @file demo_atcmd.c
 * @brief The one OpenCPU AT table shared by every demo.
 *
 * @details
 * liot_atcmd_register() replaces the whole table, so the firmware must have a
 * single registration point. The handlers stay in their demo files; this file
 * only lists the enabled ones, registers once, and prints the boot banners.
 *
 * AT+DEMOAT is a read-only inventory: it reports how many demo commands this
 * firmware contains and prints one command name by index. It never changes a
 * demo state.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#include <stddef.h>
#include <stdio.h>

#include "liot_at_cmd.h"

#if LVGL_SCRSHOT_EN
#include "app_scrshot_at.h"
#endif
#include "liot_log.h"

#include "demo_atcmd.h"
#include "demo_atcmd_core.h"

/* The meter page adds one command; it is compiled only with that page. */
#if defined(HWDEMO_AUDIO_METER_EN)
#include "demo_audio_meter_at.h"
#endif

/* Bench UI control (touch injection + the shared frame request). This is the
 * page-agnostic half of "drive the UI over AT"; it is compiled only when
 * HWDEMO_ATCMD_UI_EN=y, which is never a product build. */
#if defined(DEMO_ATCMD_UI_EN)
#include "ui_control_at.h"
#endif

/* Handlers live in the demo translation units; declare only what is compiled. */
#if defined(DEMO_ATCMD_TONE_EN)
extern liot_at_result_enum_type tone_volume_atcmd(
    const liot_atCommand_Input *input);
#endif

#if defined(DEMO_ATCMD_MP3_EN)
extern liot_at_result_enum_type mp3_service_volume_atcmd(
    const liot_atCommand_Input *input);
#endif

#if defined(DEMO_ATCMD_BAT_EN)
extern liot_at_result_enum_type bat_src_atcmd(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type bat_status_atcmd(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type bat_chg_atcmd(
    const liot_atCommand_Input *input);
#endif

#if defined(HWDEMO_BUTTON_PWRKEY_EN)
extern liot_at_result_enum_type demo_button_pwrkey_at_keylog(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_button_pwrkey_at_key(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_button_pwrkey_at_keyset(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_button_pwrkey_at_keylog_legacy(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_button_pwrkey_at_key_legacy(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_button_pwrkey_at_keyset_legacy(
    const liot_atCommand_Input *input);
#endif

#if defined(HWDEMO_BUTTON_TOUCHKEY_EN) && !defined(HWDEMO_AUDIO_METER_EN)
extern liot_at_result_enum_type demo_button_touchkey_screen_atcmd(
    const liot_atCommand_Input *input);
#endif

#if defined(DEMO_ATCMD_SLEEP_EN)
extern liot_at_result_enum_type demo_sleep_at_slp(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slptmr(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slppwr(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slpvote(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slpq(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slpuart(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slpcutusb(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slplcd(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slptest(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slpaon(
    const liot_atCommand_Input *input);
extern liot_at_result_enum_type demo_sleep_at_slpkepaon(
    const liot_atCommand_Input *input);
#endif

static liot_at_result_enum_type demo_atcmd_list(
    const liot_atCommand_Input *input);

/*
 * LIOT_ATCMD already expands to "{name, handler},"; the trailing comma on the
 * last entry is legal C and keeps the #if blocks free of separator juggling.
 */
/* One screenshot owner: whichever page currently holds the panel. The bench UI
 * handler comes last so an existing meter/keymon image keeps its own handler.
 * When no page owns one, the mode-agnostic LVGL capture (also registered as
 * AT+SCRSHOT in app mode) is the fallback, so one command name covers both. */
#if defined(HWDEMO_AUDIO_METER_EN)
#define DEMO_SCRSHOT_HANDLER demo_audio_meter_screen_atcmd
#elif defined(HWDEMO_BUTTON_TOUCHKEY_EN)
#define DEMO_SCRSHOT_HANDLER demo_button_touchkey_screen_atcmd
#elif defined(DEMO_ATCMD_UI_EN)
#define DEMO_SCRSHOT_HANDLER ui_control_at_scrshot
#endif

#if LVGL_SCRSHOT_EN
extern liot_at_result_enum_type liot_app_atcmd_SCRSHOT(
    const liot_atCommand_Input *pAtInputCtx);
#if !defined(DEMO_SCRSHOT_HANDLER)
#define DEMO_SCRSHOT_HANDLER liot_app_atcmd_SCRSHOT
#endif
#endif

static const liot_atCommand g_demo_atcmd_table[] = {
    LIOT_ATCMD("+DEMOAT", demo_atcmd_list)
#if defined(DEMO_ATCMD_TONE_EN)
    LIOT_ATCMD("+TONEVOL", tone_volume_atcmd)
#endif
#if defined(DEMO_ATCMD_MP3_EN)
    LIOT_ATCMD("+MP3VOL", mp3_service_volume_atcmd)
#endif
#if defined(DEMO_ATCMD_BAT_EN)
    LIOT_ATCMD("+BATSRC", bat_src_atcmd)
    LIOT_ATCMD("+BAT", bat_status_atcmd)
    LIOT_ATCMD("+CHG", bat_chg_atcmd)
#endif
#if defined(HWDEMO_BUTTON_PWRKEY_EN)
    LIOT_ATCMD("+PWRKEYLOG", demo_button_pwrkey_at_keylog)
    LIOT_ATCMD("+PWRKEY", demo_button_pwrkey_at_key)
    LIOT_ATCMD("+PWRKEYSET", demo_button_pwrkey_at_keyset)
    /* Deprecated aliases: old scripts and the 2026-11/12 logs still use these.
     * New code and docs use the +PWRKEY* names above. */
    LIOT_ATCMD("+KEYLOG", demo_button_pwrkey_at_keylog_legacy)
    LIOT_ATCMD("+KEY", demo_button_pwrkey_at_key_legacy)
    LIOT_ATCMD("+KEYSET", demo_button_pwrkey_at_keyset_legacy)
#endif
#if defined(DEMO_ATCMD_UI_EN)
    LIOT_ATCMD("+UI", ui_control_at_ui)
#endif
#if LVGL_SCRSHOT_EN
    /* The bench loop shared with the app arm: press the panel. The capture half
     * is +SCRSHOT below, the same name app mode uses. */
    LIOT_ATCMD("+TOUCH", liot_app_atcmd_TOUCH)
#endif

    /* The panel has one owner, so the screenshot command has one too. The
     * handler is chosen by the preprocessor and the name appears once: the
     * static AT checker does not evaluate #if, so a second textual row would
     * read as a duplicate name. */
#if defined(DEMO_SCRSHOT_HANDLER)
    LIOT_ATCMD("+SCRSHOT", DEMO_SCRSHOT_HANDLER)
#endif
#if defined(DEMO_ATCMD_SLEEP_EN)
    LIOT_ATCMD("+SLP", demo_sleep_at_slp)
    LIOT_ATCMD("+SLPTMR", demo_sleep_at_slptmr)
    LIOT_ATCMD("+SLPPWR", demo_sleep_at_slppwr)
    LIOT_ATCMD("+SLPVOTE", demo_sleep_at_slpvote)
    LIOT_ATCMD("+SLPQ", demo_sleep_at_slpq)
    LIOT_ATCMD("+SLPUART", demo_sleep_at_slpuart)
    LIOT_ATCMD("+SLPCUTUSB", demo_sleep_at_slpcutusb)
    LIOT_ATCMD("+SLPLCD", demo_sleep_at_slplcd)
    LIOT_ATCMD("+SLPTEST", demo_sleep_at_slptest)
    LIOT_ATCMD("+SLPAON", demo_sleep_at_slpaon)
    LIOT_ATCMD("+SLPKEEPAON", demo_sleep_at_slpkepaon)
#endif
};

static unsigned demo_atcmd_count(void)
{
    return (unsigned)(sizeof(g_demo_atcmd_table) /
                      sizeof(g_demo_atcmd_table[0]));
}

static liot_at_result_enum_type demo_atcmd_list(
    const liot_atCommand_Input *input)
{
    char response[48];
    unsigned count;
    unsigned index;

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }

    count = demo_atcmd_count();
    switch (input->op) {
    case LIOT_AT_CMD_READ:
        snprintf(response, sizeof(response), "+DEMOAT: %u", count);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_TEST:
        snprintf(response, sizeof(response), "+DEMOAT: (0-%u)", count - 1u);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_SET:
        if (input->args_count != 1) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        if (demo_atcmd_parse_index(input->arg, count, &index) != 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        snprintf(response, sizeof(response), "+DEMOAT: %s",
                 g_demo_atcmd_table[index].pName);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

void demo_atcmd_init(void)
{
    unsigned count = demo_atcmd_count();

    /* The only registration point in the firmware: a second call would replace
     * this table (and may write past the smaller first allocation). */
    liot_atcmd_register((liot_atCommandP)g_demo_atcmd_table, (UINT32)count);
    liot_open_atcmd_init();

    liot_trace("[demo-atcmd] table=%u\n", count);
#if defined(DEMO_ATCMD_UI_EN)
    /* Bench builds only. Saying it at boot is how a capture proves which image
     * is on the board before a single command is sent. */
    liot_trace("[ui-at] AT ready: AT+UI=down|move|up|tap|slide, AT+SCRSHOT\n");
#endif
#if defined(DEMO_ATCMD_TONE_EN)
    liot_trace("[tone-1khz] AT ready: AT+TONEVOL=<0-100>, AT+TONEVOL?\n");
#endif
#if defined(DEMO_ATCMD_MP3_EN)
    liot_trace("[demo_mp3] AT ready: AT+MP3VOL=<0-100>, AT+MP3VOL?\n");
#endif
#if defined(DEMO_ATCMD_BAT_EN)
    liot_trace("[bat_adc] AT ready: AT+BATSRC, AT+BAT?, AT+CHG?\n");
#endif
    /* The sleep banner stays in demo_sleep.c: those commands are only truly
     * usable after g_sleep_ready is set. */
}
