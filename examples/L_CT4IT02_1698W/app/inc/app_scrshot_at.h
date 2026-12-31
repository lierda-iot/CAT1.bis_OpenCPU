#ifndef APP_SCRSHOT_AT_H
#define APP_SCRSHOT_AT_H

/*
 * The bench AT commands that let a host see and press a UI without a finger:
 *
 *   AT+SCRSHOT=x          capture the panel as SHOT log lines (x = 1 full, 2 half)
 *   AT+TOUCH=x,y[,ms]  tap (x,y), holding for ms (default 80)
 *   AT+SWIPE=x1,y1,x2,y2[,ms]  drag from one point to the other (default 120 ms)
 *
 * Both are compiled only when the build asks for them (LVGL_SCRSHOT_EN=y), so a
 * product build has neither the command nor the sampling nor the injector.
 *
 * The handlers live in app/src/app_scrshot_at.c and are here so that BOTH builds can
 * register them: app mode registers through the customer AT table, demo mode
 * through demo_atcmd.c (the SDK allows one registration point, and in demo mode
 * that point is demo_atcmd).
 */
#include "liot_at_cmd.h"

liot_at_result_enum_type liot_app_atcmd_SCRSHOT(const liot_atCommand_Input *pAtInputCtx);
liot_at_result_enum_type liot_app_atcmd_TOUCH(const liot_atCommand_Input *pAtInputCtx);
liot_at_result_enum_type liot_app_atcmd_SWIPE(const liot_atCommand_Input *pAtInputCtx);

#endif /* APP_SCRSHOT_AT_H */
