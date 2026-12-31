/*
 * demo_button_pwrkey_at.c - the AT face of the button black box
 *
 * The handlers are deliberately thin: validate, call one demo_button_pwrkey_* entry
 * point, answer. Judging still happens in the demo thread, so an injected
 * event takes the same path as a real one and the ring cannot disagree with
 * what the page did.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-27
 * @version 1.0
 */

#include "demo_button_pwrkey_at.h"

#include <stdio.h>
#include <string.h>

#include "demo_button_pwrkey.h"

/** Parse a bare unsigned integer; anything else is a parse failure. */
static bool button_at_parse_u32(const char *text, uint32_t *out)
{
    uint32_t value = 0u;
    const char *cursor = text;

    if ((text == NULL) || (out == NULL) || (*text == '\0'))
    {
        return false;
    }

    while ((*cursor >= '0') && (*cursor <= '9'))
    {
        /* Reject anything that would overflow long before it does. */
        if (value > 1000000u)
        {
            return false;
        }
        value = (value * 10u) + (uint32_t)(*cursor - '0');
        ++cursor;
    }

    if (*cursor != '\0')
    {
        return false;
    }

    *out = value;
    return true;
}

liot_at_result_enum_type demo_button_pwrkey_at_keylog(const liot_atCommand_Input *input)
{
    char response[64];
    uint32_t index = 0u;

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    switch (input->op)
    {
        case LIOT_AT_CMD_READ:
            (void)snprintf(response, sizeof(response), "+PWRKEYLOG: %u,%u",
                           (unsigned int)demo_button_pwrkey_log_count(),
                           (unsigned int)demo_button_pwrkey_log_total());
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);

        case LIOT_AT_CMD_TEST:
            (void)snprintf(response, sizeof(response), "+PWRKEYLOG: (0-%u)",
                           (unsigned int)(DEMO_BUTTON_PWRKEY_RING_CAP - 1u));
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);

        case LIOT_AT_CMD_SET:
            if ((input->arg != NULL) && (strcmp(input->arg, "clear") == 0))
            {
                demo_button_pwrkey_log_clear();
                return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+PWRKEYLOG: cleared");
            }
            if (!button_at_parse_u32(input->arg, &index))
            {
                return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
            }
            else
            {
                demo_button_pwrkey_rec_t rec;

                if (!demo_button_pwrkey_log_peek((uint16_t)index, &rec))
                {
                    return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
                }
                (void)snprintf(response, sizeof(response), "+PWRKEYLOG: %u,%u,%s,%s",
                               (unsigned int)rec.seq, (unsigned int)rec.uptime_ms,
                               demo_button_pwrkey_ev_name(rec.ev), demo_button_pwrkey_act_name(rec.act));
                return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
            }

        default:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

liot_at_result_enum_type demo_button_pwrkey_at_key(const liot_atCommand_Input *input)
{

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    switch (input->op)
    {
        case LIOT_AT_CMD_TEST:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                    "+PWRKEY: press|release|long|repeat");

        case LIOT_AT_CMD_READ:
            /* No state to read: say what the command accepts instead of
             * pretending an event happened. */
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                    "+PWRKEY: press|release|long|repeat");

        case LIOT_AT_CMD_SET:
        {   /* Braces: a declaration may not sit directly under a label. */
#if DEMO_BUTTON_PWRKEY_INJECT_EN
            demo_button_pwrkey_ev_t ev;
            char response[32];

            if (!demo_button_pwrkey_ev_parse(input->arg, &ev))
            {
                return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
            }
            if (!demo_button_pwrkey_inject(ev))
            {
                return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
            }
            (void)snprintf(response, sizeof(response), "+PWRKEY: %s",
                           demo_button_pwrkey_ev_name((uint8_t)ev));
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
#else
            /* Bench-only by design: a software key must never reach a shipped
             * build, so the command exists but refuses. */
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
#endif
        }

        case LIOT_AT_CMD_EXE:
            /* Bare AT+PWRKEY has nothing to inject; ask for an argument. */
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);

        default:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

liot_at_result_enum_type demo_button_pwrkey_at_keyset(const liot_atCommand_Input *input)
{
    char response[48];
    uint32_t ms = 0u;

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    switch (input->op)
    {
        case LIOT_AT_CMD_READ:
            (void)snprintf(response, sizeof(response), "+PWRKEYSET: %u",
                           (unsigned int)demo_button_pwrkey_longpress_ms_get());
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);

        case LIOT_AT_CMD_TEST:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+PWRKEYSET: (1-32767)");

        case LIOT_AT_CMD_SET:
            if (!button_at_parse_u32(input->arg, &ms))
            {
                return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
            }
            if (demo_button_pwrkey_longpress_ms_set(ms) != 0)
            {
                return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
            }
            (void)snprintf(response, sizeof(response), "+PWRKEYSET: %u",
                           (unsigned int)demo_button_pwrkey_longpress_ms_get());
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);

        default:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

/* Compatibility wrappers: deprecated +KEY* names keep their own symbols so the
 * AT table still has one handler per row. */
liot_at_result_enum_type demo_button_pwrkey_at_keylog_legacy(const liot_atCommand_Input *input)
{
    return demo_button_pwrkey_at_keylog(input);
}
liot_at_result_enum_type demo_button_pwrkey_at_key_legacy(const liot_atCommand_Input *input)
{
    return demo_button_pwrkey_at_key(input);
}
liot_at_result_enum_type demo_button_pwrkey_at_keyset_legacy(const liot_atCommand_Input *input)
{
    return demo_button_pwrkey_at_keyset(input);
}
