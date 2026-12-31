/**
 * @file app_atcmd.c
 * @brief The app mode's one AT registration point.
 *
 * Demo mode has demo/src/demo_atcmd/demo_atcmd.c: a single table that lists the
 * commands the build enables and registers once. App mode had no equivalent - the
 * customer table happened to live in app_scrshot_at.c, so any app-side AT command
 * meant editing the frame-capture file. This file is that equivalent; the table
 * is here, the handlers stay with their feature.
 *
 * Scope: the product table is still compiled only for LVGL_SCRSHOT_EN. The
 * temporary raw-GNSS bench switch adds AT+GNSSRAW / AT+GNSSHEX to this same
 * single table and is off in product builds.
 */
#include <stdio.h>

#ifndef LVGL_SCRSHOT_EN
#define LVGL_SCRSHOT_EN 0
#endif

#if LVGL_SCRSHOT_EN || (defined(APP_GNSS_RAW_AT_EN) && APP_GNSS_RAW_AT_EN)

#include "lierda_app_main.h"
#include "liot_at_cmd.h"
#include "liot_log.h"

#if LVGL_SCRSHOT_EN
#include "app_scrshot_at.h"
#endif
#if defined(APP_GNSS_RAW_AT_EN) && APP_GNSS_RAW_AT_EN
#include "gnss_raw_at.h"
#endif

/* One row per command. LIOT_ATCMD already carries the trailing comma
 * (liot_at_cmd.h:24), so the rows do not add one. */
static const liot_atCommand g_app_atcmd_table[] = {
#if LVGL_SCRSHOT_EN
    LIOT_ATCMD("+SCRSHOT", liot_app_atcmd_SCRSHOT)
    LIOT_ATCMD("+TOUCH", liot_app_atcmd_TOUCH)
    LIOT_ATCMD("+SWIPE", liot_app_atcmd_SWIPE)
#endif
#if defined(APP_GNSS_RAW_AT_EN) && APP_GNSS_RAW_AT_EN
    LIOT_ATCMD("+GNSSRAW", gnss_raw_at_cmd_ascii)
    LIOT_ATCMD("+GNSSHEX", gnss_raw_at_cmd_hex)
#endif
};

int LIOT_GetCustomer_ATtable_Size(void)
{
    return (int)(sizeof(g_app_atcmd_table) / sizeof(g_app_atcmd_table[0]));
}

void app_atcmd_init(void)
{
    UINT32 size = (UINT32)LIOT_GetCustomer_ATtable_Size();

    /* Exactly one registration point in app mode, mirroring demo_atcmd.c: a
     * second call would replace this table. */
    liot_atcmd_register((liot_atCommandP)&g_app_atcmd_table[0], size);
    liot_open_atcmd_init();
    liot_trace("[app-atcmd] table=%u (AT+SCRSHOT, AT+TOUCH, AT+SWIPE)", size);
}

#endif /* LVGL_SCRSHOT_EN || APP_GNSS_RAW_AT_EN */
