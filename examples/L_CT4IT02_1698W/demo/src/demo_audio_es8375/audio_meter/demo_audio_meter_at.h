/*
 * demo_audio_meter_at.h - the AT entry points this page adds.
 *
 * Separate from demo_audio_meter_screen.h because it needs liot_at_cmd.h: keeping
 * the AT types out of the page header lets the header stay testable on the host
 * and keeps the one place that talks AT in one file.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */
#ifndef DEMO_AUDIO_METER_AT_H
#define DEMO_AUDIO_METER_AT_H

#include "liot_at_cmd.h"

#ifdef __cplusplus
extern "C" {
#endif

/* AT+SCRSHOT - request one binary screenshot (SCRSHOT_V1).
 *
 * The handler does not stream: it raises a request flag and replies at once.
 * The page's timer serves it from the thread that owns LVGL, because the AT task
 * context is undocumented and LVGL is not thread-safe. */
liot_at_result_enum_type demo_audio_meter_screen_atcmd(
    const liot_atCommand_Input *input);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_AUDIO_METER_AT_H */
