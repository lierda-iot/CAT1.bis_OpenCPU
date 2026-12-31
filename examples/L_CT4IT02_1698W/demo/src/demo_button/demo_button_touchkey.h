/**
 * @file demo_button_touchkey.h
 * @brief Key monitor page: the black box, drawn on the panel
 *
 * @details
 * `demo_button` owns the key, the decision table and the ring; this page only
 * reads them through `demo_button_pwrkey.h` and draws. Keeping the split means the
 * diagnostic module stays free of LVGL and this page can be dropped from a
 * build by switching `HWDEMO_BUTTON_TOUCHKEY_EN` off again.
 *
 * Requires `HWDEMO_BUTTON_PWRKEY_EN=y`: with no button thread there is nothing to
 * display and the page would sit on an empty ring forever.
 *
 * `AT+SCRSHOT` is registered by this page so a host can turn what the panel
 * shows into a PNG (`tools/flashtools/flash_cli/screen_shot.py`); the command
 * name belongs to whichever page owns the panel, so this one yields to the
 * sound meter when both are somehow enabled.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-27
 * @version 1.0
 */

#ifndef DEMO_BUTTON_TOUCHKEY_H
#define DEMO_BUTTON_TOUCHKEY_H

#include <stdint.h>

#include "liot_at_cmd.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Demo task: own the panel, then mirror the black box onto it.
 *
 * @param argv Unused.
 */
void liot_button_touchkey_demo_thread(void *argv);

/**
 * @brief Ask the page to emit one screenshot frame on its next loop passes.
 *
 * @param scale 1 = full panel, 2 = half; anything else falls back to 2.
 *
 * @note Asynchronous on purpose: the frame has to be sampled by the flush path,
 *       which only runs on the page thread.
 */
void demo_button_touchkey_screen_request(uint32_t scale);

/**
 * @brief AT+SCRSHOT: one screenshot frame as text lines on the log port.
 *
 * @param input AT input.
 *
 * @return AT result.
 */
liot_at_result_enum_type demo_button_touchkey_screen_atcmd(const liot_atCommand_Input *input);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_BUTTON_TOUCHKEY_H */
