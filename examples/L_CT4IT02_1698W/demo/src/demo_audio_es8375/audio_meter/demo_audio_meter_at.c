/*
 * demo_audio_meter_at.c - AT+SCRSHOT, the trigger for one screenshot frame.
 *
 * The handler is deliberately thin: it validates the scale, raises a request and
 * answers. The page timer does the capture and the streaming, because LVGL is not
 * thread-safe and the AT task's context is not ours to assume.
 *
 *     AT+SCRSHOT       take one frame at the default scale
 *     AT+SCRSHOT=1     take one frame at full resolution
 *     AT+SCRSHOT=?     report the accepted range
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 2.0
 */

#include "demo_audio_meter_at.h"

#include <stdio.h>

#include "liot_log.h"

#include "demo_audio_meter_screen.h"

/* Parse a bare unsigned integer argument. Anything else - empty, negative,
 * trailing garbage, absurdly long - falls back to the default scale instead of
 * guessing: a wrong scale is a cosmetic problem, a wrong reply is a bug report. */
static uint32_t screen_parse_scale(const liot_atCommand_Input *input)
{
    uint32_t scale = 0u;
    const char *cursor = input->arg;

    if ((input->args_count == 0u) || (cursor == NULL) || (*cursor == '\0')) {
        return DEMO_AUDIO_METER_SCREEN_SCALE_DEFAULT;
    }
    while ((*cursor >= '0') && (*cursor <= '9')) {
        scale = (scale * 10u) + (uint32_t)(*cursor - '0');
        if (scale > (uint32_t)DEMO_AUDIO_METER_SCREEN_SCALE_MAX) {
            return DEMO_AUDIO_METER_SCREEN_SCALE_DEFAULT;
        }
        ++cursor;
    }
    if (*cursor != '\0') {
        return DEMO_AUDIO_METER_SCREEN_SCALE_DEFAULT;
    }
    return demo_audio_meter_screen_scale_or_default((int32_t)scale);
}

liot_at_result_enum_type demo_audio_meter_screen_atcmd(
    const liot_atCommand_Input *input)
{
    char response[32];

    if (input == NULL) {
        return LIOT_AT_ERROR;
    }
    switch (input->op) {
    case LIOT_AT_CMD_TEST:
        (void)snprintf(response, sizeof(response), "+SCRSHOT: (1-4)");
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_EXE:   /* AT+SCRSHOT, the short form */
    case LIOT_AT_CMD_READ:  /* AT+SCRSHOT? shows the same range */
    case LIOT_AT_CMD_SET:   /* AT+SCRSHOT=<scale> */
        demo_audio_meter_screen_request(screen_parse_scale(input));
        (void)snprintf(response, sizeof(response), "+SCRSHOT: 1");
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}
