/*
 * demo_audio_meter_ui.h - the meter page, as a task entry point.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */
#ifndef DEMO_AUDIO_METER_UI_H
#define DEMO_AUDIO_METER_UI_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DEMO_AUDIO_METER_UI_TICK_MS (50u)

/* Thread created by 0demo_main.c when HWDEMO_AUDIO_METER_EN is on. Brings up the
 * panel, starts the sampler, and never returns. */
void liot_audio_meter_demo_thread(void *argument);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_AUDIO_METER_UI_H */
