/**
 * @file demo_audio_es8375.c
 * @brief ES8375 sound demo: tone (default), record/play, or 30 s speaker test.
 *
 * All modes share one power sequence, one codec init and one play helper; the
 * only build-time differences are HWDEMO_AUDIO_MODE_RECORD and
 * HWDEMO_AUDIO_MODE_SPEAKER. The AT command body lives in
 * demo_audio_es8375_at.c and is registered by demo_atcmd.c.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 2.0
 */

#include <stdint.h>

#include "liot_audio2.h"
#include "liot_gpio2.h"
#include "liot_log.h"
#include "liot_os.h"

#include "demo_audio_es8375.h"
#include "demo_audio_speaker_core.h"
#include "demo_audio_tone_core.h"

#if defined(HWDEMO_AUDIO_MODE_RECORD) && defined(HWDEMO_AUDIO_MODE_SPEAKER)
#error "HWDEMO_AUDIO_MODE selects exactly one shape"
#endif

#ifdef HWDEMO_AUDIO_MODE_RECORD
#define DEMO_SOUND_REC_BUF_BYTES (1280)
#endif

static demo_audio_tone_core_volume_t g_tone_volume = { DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT };
static volatile int g_tone_audio_ready;
static uint32_t g_play_seq;

#ifdef HWDEMO_AUDIO_MODE_RECORD
static uint8_t g_rec_buf[DEMO_SOUND_REC_BUF_BYTES];
#endif

/* The only place that touches the codec volume pair: startup and AT share it. */
static void apply_volume(int volume)
{
    int sw_ret = (int)Liot_AudioSetVolume(volume);
    int codec_ret = (int)Liot_AudioSetCodecVolume(volume);

    liot_trace("[tone-1khz] volume=%d sw ret=%d codec ret=%d\n", volume,
               sw_ret, codec_ret);
}

int demo_audio_tone_set_volume(int volume)
{
    if (demo_audio_tone_core_volume_set(&g_tone_volume, volume) != 0) {
        return -1;
    }
    if (g_tone_audio_ready) {
        apply_volume(volume);
    }
    return 0;
}

int demo_audio_tone_get_volume(void)
{
    return demo_audio_tone_core_volume_get(&g_tone_volume);
}

/* Asset path is repo-relative; the Makefile adds -Wa,-I$(TOP) for it. */
extern const uint8_t g_tone_1khz_start[];
extern const uint8_t g_tone_1khz_end[];

__asm__(
    ".section .rodata\n"
    ".balign 16\n"
    ".global g_tone_1khz_start\n"
    ".global g_tone_1khz_end\n"
    "g_tone_1khz_start:\n"
    ".incbin \"examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/assets/sine_1khz_16k_mono_s16le.pcm\"\n"
    "g_tone_1khz_end:\n"
    ".balign 16\n"
);

#ifdef HWDEMO_AUDIO_MODE_SPEAKER
extern const uint8_t g_speaker_1khz_start[];
extern const uint8_t g_speaker_1khz_end[];

__asm__(
    ".section .rodata\n"
    ".balign 16\n"
    ".global g_speaker_1khz_start\n"
    ".global g_speaker_1khz_end\n"
    "g_speaker_1khz_start:\n"
    ".incbin \"examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/assets/speaker_1khz_16k_mono_s16le_30s.pcm\"\n"
    "g_speaker_1khz_end:\n"
    ".balign 16\n"
);
#endif

static const char *audio_event_name(Liot_AudEvent_e event)
{
    switch (event) {
    case L_AUD_EVT_START:  return "start";
    case L_AUD_EVT_PAUSE:  return "pause";
    case L_AUD_EVT_FINISH: return "finish";
    case L_AUD_EVT_CLOSE:  return "close";
    case L_AUD_EVT_RESUME: return "resume";
    default:               return "error";
    }
}

static void audio_callback(Liot_AudEvent_e event, void *context)
{
    (void)context;
    liot_trace("[tone-1khz] audio event=%d name=%s\n", (int)event,
               audio_event_name(event));
}

static void audio_power_on(void)
{
    Liot_AonPowerCtl(true);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);
    liot_rtos_task_sleep_ms(2000);
}

static int audio_init_once(int stream_len)
{
    Liot_AudHwConfig_t config = {
        .i2cNum = 0,
        .i2sNum = 0,
        .paGpioNum = -1,
        .codecType = L_AUD_ES8375,
        .channel = L_AUD_MONO_RIGHT,
        .role = L_AUD_ROLE_SLAVE,
        .mode = L_AUD_MODE_I2S,
        .frameSize = L_AUD_FRAMESIZE_16_16,
        .samples = L_AUD_16K_SAMPLES,
        .callback = audio_callback,
        .cbContext = NULL,
    };
    Liot_AudErr_e ret;

    ret = Liot_AudioInit(&config);
    liot_trace("[tone-1khz] AudioInit ret=%d len=%d\n", (int)ret, stream_len);
    if (ret != L_AUD_ERR_SUCCESS) {
        return 0;
    }
    g_tone_audio_ready = 1;
    return 1;
}

static void play_once(const uint8_t *data, int len)
{
    Liot_AudErr_e ret = Liot_AudioPlay((uint8_t *)data, len);

    liot_trace("[tone-1khz] loop=%lu play ret=%d\n",
               (unsigned long)g_play_seq++, (int)ret);
    if (ret == L_AUD_ERR_SUCCESS) {
        Liot_AudioWaitPlayFinish(LIOT_WAIT_FOREVER);
    } else {
        liot_rtos_task_sleep_ms(1000);
    }
}

#ifdef HWDEMO_AUDIO_MODE_RECORD
static int record_once(uint8_t *buf, int len)
{
    Liot_AudErr_e ret = Liot_AudioRecord(buf, len);

    liot_trace("[tone-1khz] record len=%d ret=%d\n", len, (int)ret);
    if (ret != L_AUD_ERR_SUCCESS) {
        liot_rtos_task_sleep_ms(1000);
        return 0;
    }
    return 1;
}
#endif

void liot_audio_es8375_demo_thread(void *argument)
{
#ifdef HWDEMO_AUDIO_MODE_SPEAKER
    const int asset_len = (int)(g_speaker_1khz_end - g_speaker_1khz_start);
#else
    const int asset_len = (int)(g_tone_1khz_end - g_tone_1khz_start);
#endif

    (void)argument;
    liot_trace("[tone-1khz] standalone demo start\n");
#ifdef HWDEMO_AUDIO_MODE_RECORD
    liot_trace("[tone-1khz] mode=record buf=%d\n", DEMO_SOUND_REC_BUF_BYTES);
#elif defined(HWDEMO_AUDIO_MODE_SPEAKER)
    liot_trace("[tone-1khz] mode=speaker asset=1khz_l_0db_30s len=%d duration_ms=%u\n",
               asset_len, (unsigned int)DEMO_AUDIO_SPEAKER_DURATION_MS);
    if (!demo_audio_speaker_pcm_len_valid(asset_len)) {
        liot_trace("[tone-1khz] speaker asset invalid len=%d expected=%u\n",
                   asset_len, (unsigned int)DEMO_AUDIO_SPEAKER_PCM_BYTES);
        goto keep_alive;
    }
#else
    liot_trace("[tone-1khz] mode=tone asset=1khz len=%d\n", asset_len);
#endif

    audio_power_on();
    if (!audio_init_once(asset_len)) {
        goto keep_alive;
    }
    apply_volume(demo_audio_tone_get_volume());

#ifdef HWDEMO_AUDIO_MODE_RECORD
    Liot_AudioSetMicVolume(8, 200);
    for (;;) {
        if (record_once(g_rec_buf, DEMO_SOUND_REC_BUF_BYTES)) {
            play_once(g_rec_buf, DEMO_SOUND_REC_BUF_BYTES);
        }
    }
#elif defined(HWDEMO_AUDIO_MODE_SPEAKER)
    for (;;) {
        uint32_t started = liot_rtos_get_system_tick();

        play_once(g_speaker_1khz_start, asset_len);
        liot_trace("[tone-1khz] speaker cycle=%lu elapsed_ms=%lu\n",
                   (unsigned long)g_play_seq,
                   (unsigned long)demo_audio_speaker_elapsed_ms(
                       started, liot_rtos_get_system_tick()));
    }
#else
    for (;;) {
        play_once(g_tone_1khz_start, asset_len);
    }
#endif

keep_alive:
    for (;;) {
        liot_rtos_task_sleep_ms(1000);
    }
}
