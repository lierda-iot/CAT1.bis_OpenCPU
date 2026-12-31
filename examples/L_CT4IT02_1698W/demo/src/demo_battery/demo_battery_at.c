/**
 * @file demo_battery_at.c
 * @brief `AT+BATSRC` / `AT+BAT` / `AT+CHG` implementation
 *
 * @details
 * This file only translates "AT syntax -> service state":
 *  - syntax parsing and value validation all go through the pure functions in
 *    demo_battery_core.h, so they are host-testable;
 *  - `AT+BATSRC` echoes the new source immediately; the sampling task prints
 *    "source switched" on the next period;
 *  - `AT+BAT?` returns voltage/percentage/charging state so it can be compared
 *    against the screen item by item;
 *  - `AT+CHG?` also echoes the `pin/infer/override` origin, with
 *    `chrg=/stdby=` levels when it is `pin`;
 *  - `AT+CHG=<real|idle|charging|full|fault>[,<pct>]` is a bench override only;
 *    `real`/`auto` clears it and returns to the real state driven by the
 *    ETA40543 status pins.
 *
 * Registration: the handlers below are listed in demo/src/demo_atcmd/demo_atcmd.c,
 * the only place that calls liot_atcmd_register(). The SDK replaces the whole
 * table on every call, so this file must not register one itself.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 2.0
 */

#include <stdio.h>

#include "liot_at_cmd.h"
#include "liot_log.h"

#include "battery_service.h"
#include "battery_core.h"

#define DEMO_LOG_PREFIX                 "[bat_adc]"

liot_at_result_enum_type bat_src_atcmd(const liot_atCommand_Input *input)
{
    char response[40] = {0};
    demo_bat_source_e source;

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    switch (input->op)
    {
    case LIOT_AT_CMD_SET:
    {
        if ((input->args_count != 1) || (input->arg[0] == '\0'))
        {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }

        if (!demo_bat_source_parse(input->arg, &source))
        {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }

        demo_bat_source_set(source);
        snprintf(response, sizeof(response), "+BATSRC: %s", demo_bat_source_name(source));
        liot_trace("%s AT source set=%s\n", DEMO_LOG_PREFIX, demo_bat_source_name(source));
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    case LIOT_AT_CMD_READ:
        snprintf(response, sizeof(response), "+BATSRC: %s",
                 demo_bat_source_name(demo_bat_source_get()));
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_TEST:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+BATSRC: (vbat,aio,bypass)");
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

liot_at_result_enum_type bat_status_atcmd(const liot_atCommand_Input *input)
{
    char response[64] = {0};
    demo_bat_status_t status;

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    switch (input->op)
    {
    case LIOT_AT_CMD_READ:
        demo_battery_get_status(&status);
        snprintf(response, sizeof(response), "+BAT: %d,%d,%s",
                 status.mv,
                 status.percent,
                 demo_bat_chg_name(status.chg));
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_TEST:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                "+BAT: <mv>,<percent>,<idle|charging|full>");
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

liot_at_result_enum_type bat_chg_atcmd(const liot_atCommand_Input *input)
{
    char response[64] = {0};
    demo_bat_status_t status;
    bool real = false;
    demo_bat_chg_state_e state = DEMO_BAT_CHG_IDLE;
    int percent = -1;

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    switch (input->op)
    {
    case LIOT_AT_CMD_READ:
        demo_battery_get_status(&status);
        if (status.chg_source == DEMO_BAT_CHG_SRC_PIN)
        {
            snprintf(response, sizeof(response), "+CHG: %s,%d,%s,chrg=%d,stdby=%d",
                     demo_bat_chg_name(status.chg),
                     status.percent,
                     demo_bat_chg_source_name(status.chg_source),
                     status.chrg_active,
                     status.stdby_active);
        }
        else
        {
            snprintf(response, sizeof(response), "+CHG: %s,%d,%s",
                     demo_bat_chg_name(status.chg),
                     status.percent,
                     demo_bat_chg_source_name(status.chg_source));
        }
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);

    case LIOT_AT_CMD_TEST:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                "+CHG: (real,idle,charging,full,fault)[,0-100]");

    case LIOT_AT_CMD_SET:
    {
        if ((input->args_count != 1) || (input->arg[0] == '\0'))
        {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }

        if (!demo_bat_chg_parse_set(input->arg, &real, &state, &percent))
        {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }

        if (real)
        {
            demo_battery_override_clear();
            liot_trace("%s AT chg=real\n", DEMO_LOG_PREFIX);
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+CHG: real");
        }

        demo_battery_override_chg(state, percent);
        demo_battery_get_status(&status);
        snprintf(response, sizeof(response), "+CHG: %s,%d",
                 demo_bat_chg_name(status.chg),
                 status.percent);
        liot_trace("%s AT chg=%s pct=%d\n",
                   DEMO_LOG_PREFIX,
                   demo_bat_chg_name(status.chg),
                   status.percent);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }

    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}
