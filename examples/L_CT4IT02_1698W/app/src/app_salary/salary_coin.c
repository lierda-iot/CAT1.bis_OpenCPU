/**
 * @file salary_coin.c
 * @brief The salary calculator's coin sound: one playback task, no page.
 *
 * This was the audio half of demo/src/demo_salary_calculator, which the layer
 * plan deleted. It belongs to the app: the page calls play_coin_sound() when the
 * user calculates, and the sample it plays is coin_burst_wav.c in this same
 * directory.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "lvgl.h"
#include "liot_audio2.h"
#include "liot_gpio2.h"
#include "liot_log.h"
#include "liot_nv.h"
#include "liot_os.h"
#include "liot_rtc.h"

#include "salary_core_utils.h"
#include "salary_internal.h"
#include "salary_page.h"
#include "audio_volume.h"
#if defined(MP3_ENGINE_EN)
#include "mp3_service.h"
#endif

/* Asset blobs: the coin audio and the mp3 snippet are linked from
 * coin_burst_wav.c, so their symbols are declared where they are used. */
extern const uint8_t g_coin_burst_wav[];
extern const unsigned int g_coin_burst_wav_len;
extern const uint8_t g_salary_coin_mp3_start[];
extern const uint8_t g_salary_coin_mp3_end[];

/* g_salary and the RTC/config/arithmetic helpers live in salary_service.c;
 * salary_internal.h declares them. The asset blobs stay here because the coin
 * audio below is this file's. */

static void salary_audio_callback(Liot_AudEvent_e event, void *context)
{
    (void)context;
    switch (event) {
    case L_AUD_EVT_START:
        liot_trace("salary L_AUD_EVT_START\n");
        break;
    case L_AUD_EVT_PAUSE:
        liot_trace("salary L_AUD_EVT_PAUSE\n");
        break;
    case L_AUD_EVT_FINISH:
        liot_trace("salary L_AUD_EVT_FINISH\n");
        break;
    case L_AUD_EVT_CLOSE:
        liot_trace("salary L_AUD_EVT_CLOSE\n");
        break;
    case L_AUD_EVT_RESUME:
        liot_trace("salary L_AUD_EVT_RESUME\n");
        break;
    default:
        break;
    }
}

static void audio_init_once(void)
{
    if (g_salary.audio_ready) return;
#if defined(MP3_ENGINE_EN)
    if (mp3_service_audio_is_ready()) {
        g_salary.audio_ready = true;
        (void)app_audio_volume_apply();
        liot_trace("salary reuse shared 44.1k audio\n");
        return;
    }
#endif

    salary_diag_log("audio init begin");
    liot_rtos_task_sleep_ms(2000);
    liot_trace("salary open audio power\n");
    Liot_AonPowerCtl(TRUE);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);

    Liot_AudHwConfig_t cfg = {
        .i2cNum = 0,
        .i2sNum = 0,
        .paGpioNum = -1,
        .codecType = L_AUD_ES8375,
        .channel = L_AUD_MONO_RIGHT,
        .role = L_AUD_ROLE_SLAVE,
        .mode = L_AUD_MODE_I2S,
        .frameSize = L_AUD_FRAMESIZE_16_16,
        .samples = L_AUD_16K_SAMPLES,
        .callback = salary_audio_callback,
    };
    liot_trace("salary AudioInit\n");
    Liot_AudErr_e ret = Liot_AudioInit(&cfg);
    liot_trace("salary AudioInit ret=%d\n", ret);
    if (ret == L_AUD_ERR_SUCCESS) {
        liot_trace("salary Audio Set Shared Volume\n");
        (void)app_audio_volume_audio_ready();
        liot_trace("salary Audio Set Mic Volume\n");
        Liot_AudioSetMicVolume(8, 200);
        g_salary.audio_ready = true;
    }
    salary_diag_log("audio init end");
}

static void coin_sound_task(void *argv)
{
    Liot_AudErr_e stop_ret;
    Liot_AudErr_e play_ret;

    (void)argv;
    if (!g_salary.page_active) {
        g_salary.audio_playing = false;
        liot_rtos_task_delete(NULL);
        return;
    }
    audio_init_once();
    if (!g_salary.audio_ready) {
        liot_trace("salary coin audio not ready\n");
        g_salary.audio_playing = false;
        liot_rtos_task_delete(NULL);
        return;
    }

    stop_ret = Liot_AudioStop();
    liot_trace("salary coin AudioStop ret=%d\n", (int)stop_ret);
    liot_rtos_task_sleep_ms(100);
    {
        uint32_t mp3_len = (uint32_t)(g_salary_coin_mp3_end - g_salary_coin_mp3_start);
        play_ret = Liot_AudioPlayMp3((uint8_t *)g_salary_coin_mp3_start, (int)mp3_len);
        liot_trace("salary coin AudioPlayMp3 ret=%d len=%u\n", (int)play_ret,
                   (unsigned int)mp3_len);
    }
    if (play_ret == L_AUD_ERR_SUCCESS) {
        Liot_AudErr_e pause_ret;
        Liot_AudErr_e resume_ret;
        Liot_AudErr_e wait_ret;
        liot_rtos_task_sleep_ms(500);
        pause_ret = Liot_AudioPlayPause();
        liot_rtos_task_sleep_ms(80);
        resume_ret = Liot_AudioPlayResume();
        liot_trace("salary coin kick pause=%d resume=%d\n", (int)pause_ret, (int)resume_ret);
        wait_ret = Liot_AudioWaitPlayFinish(5000);
        liot_trace("salary coin wait ret=%d\n", (int)wait_ret);
        (void)Liot_AudioStop();
        g_salary.audio_warmed = (wait_ret == L_AUD_ERR_SUCCESS);
    }
    g_salary.audio_playing = false;
    liot_rtos_task_delete(NULL);
}

void play_coin_sound(void)
{
    liot_task_t task = NULL;
    LiotOSStatus_t ret;
    if (g_salary.audio_playing) return;
    g_salary.audio_playing = true;
    ret = liot_rtos_task_create(&task, 16 * 1024, LIOT_APP_TASK_PRIORITY,
                                "coin_sound", coin_sound_task, NULL);
    liot_trace("salary coin task create ret=%d handle=%p\n", (int)ret, task);
    if (ret != LIOT_OSI_SUCCESS) {
        g_salary.audio_playing = false;
    }
}
