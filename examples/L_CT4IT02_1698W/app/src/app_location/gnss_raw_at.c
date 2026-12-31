/*
 * Temporary host -> GNSS UART bridge for TTFF bench tests.
 *
 * The AT parser owns the USB AT port, so vendor commands are carried as the
 * single AT argument. All output remains on the existing raw-NMEA path; these
 * handlers never log (the raw bench image compiles application traces out).
 */

#include "gnss_raw_at.h"

#include <stddef.h>
#include <string.h>

#include "gnss_service.h"

#define GNSS_RAW_AT_ASCII_MAX  LIOT_AT_CMD_MAX_ARG

static int gnss_raw_at_hex_nibble(char c)
{
    if (c >= '0' && c <= '9') return (int)(c - '0');
    if (c >= 'a' && c <= 'f') return (int)(c - 'a') + 10;
    if (c >= 'A' && c <= 'F') return (int)(c - 'A') + 10;
    return -1;
}

liot_at_result_enum_type gnss_raw_at_cmd_ascii(const liot_atCommand_Input *input)
{
    uint8_t payload[GNSS_RAW_AT_ASCII_MAX + 2U];
    size_t len;

    if (input == NULL) return LIOT_AT_ERROR;
    if (input->op == LIOT_AT_CMD_TEST) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+GNSSRAW: <ascii>");
    }
    if (input->op != LIOT_AT_CMD_SET) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    len = strlen(input->arg);
    if (len == 0U || len > GNSS_RAW_AT_ASCII_MAX) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    memcpy(payload, input->arg, len);
    payload[len++] = '\r';
    payload[len++] = '\n';
    if (gnss_service_send_raw(payload, len) != 0) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, NULL);
}

liot_at_result_enum_type gnss_raw_at_cmd_hex(const liot_atCommand_Input *input)
{
    uint8_t payload[LIOT_AT_CMD_MAX_ARG / 2U];
    size_t len;
    size_t i;

    if (input == NULL) return LIOT_AT_ERROR;
    if (input->op == LIOT_AT_CMD_TEST) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+GNSSHEX: <hex>");
    }
    if (input->op != LIOT_AT_CMD_SET) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    len = strlen(input->arg);
    if (len == 0U || (len & 1U) != 0U || (len / 2U) > sizeof(payload)) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    for (i = 0U; i < len; i += 2U) {
        int hi = gnss_raw_at_hex_nibble(input->arg[i]);
        int lo = gnss_raw_at_hex_nibble(input->arg[i + 1U]);

        if (hi < 0 || lo < 0) {
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        }
        payload[i / 2U] = (uint8_t)((hi << 4) | lo);
    }
    if (gnss_service_send_raw(payload, len / 2U) != 0) {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
    return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, NULL);
}
