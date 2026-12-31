/**
 * @file demo_audio_es8375_at.c
 * @brief AT+TONEVOL handler for the ES8375 sound demo.
 *
 * Only the handler lives here: the table entry and the boot banner belong to
 * demo/src/demo_atcmd/demo_atcmd.c, because the OpenCPU SDK keeps exactly one
 * AT table per firmware and registering a second one replaces the first.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 2.0
 */

#include <stdio.h>
#include <stdlib.h>

#include "liot_at_cmd.h"
#include "liot_log.h"

#include "demo_audio_es8375.h"

liot_at_result_enum_type tone_volume_atcmd(const liot_atCommand_Input *input)
{
    char response[40] = {0};

    if (input == NULL) return LIOT_AT_ERROR;

    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        char *end = NULL;
        long volume;

        if (input->args_count != 1 || input->arg[0] == '\0')
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        volume = strtol(input->arg, &end, 10);
        if (end == input->arg || *end != '\0' || demo_audio_tone_set_volume((int)volume) != 0)
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        snprintf(response, sizeof(response), "+TONEVOL: %d", demo_audio_tone_get_volume());
        liot_trace("[tone-1khz] AT volume set=%d\n", demo_audio_tone_get_volume());
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    case LIOT_AT_CMD_READ:
        snprintf(response, sizeof(response), "+TONEVOL: %d", demo_audio_tone_get_volume());
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_TEST:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+TONEVOL: (0-100)");
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}
