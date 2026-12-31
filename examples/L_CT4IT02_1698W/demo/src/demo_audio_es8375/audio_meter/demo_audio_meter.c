/*
 * demo_audio_meter.c - measure, smooth, publish.
 *
 * The sampler runs on its own task at one reading per DEMO_AUDIO_METER_SAMPLE_MS
 * (80 ms). Everything that decides a number is in demo_audio_meter_core.c; this
 * file only owns the codec, the buffers and the publication of the snapshot.
 *
 * Two things here are worth knowing before changing them:
 *
 *   - The block buffer is static, not on the task stack. 320 samples of 16-bit
 *     PCM is 640 B, and the repo's rule is that a task stack holds no big array
 *     without a written budget.
 *   - If the codec cannot be opened, or the recorder fails four times in a row,
 *     the sampler switches to the sweep and never switches back. A meter that
 *     silently keeps its last value is worse than one that says it cannot
 *     measure, and a page that keeps a dead codec open blocks every other audio
 *     user.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */

#include "demo_audio_meter.h"

#include <stdint.h>

#include "liot_audio2.h"
#include "liot_gpio2.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"

#include "demo_audio_meter_core.h"

/* 20 ms of 16 kHz mono PCM; four of them make one reading. */
#define DEMO_AUDIO_METER_BLOCK_SAMPLES  (320u)
#define DEMO_AUDIO_METER_BLOCKS_PER_READING (4u)
#define DEMO_AUDIO_METER_MAX_RECORD_FAILS   (4u)

/* Sweep shape: a slow triangle from "quiet room" to "shout", plus a small
 * deterministic wobble so the smoothing has something to smooth. */
#define DEMO_AUDIO_METER_SWEEP_FLOOR_DD (300)
#define DEMO_AUDIO_METER_SWEEP_TOP_DD   (950)
#define DEMO_AUDIO_METER_SWEEP_PERIOD_MS (6000u)
#define DEMO_AUDIO_METER_SWEEP_JITTER_DD (30)

static int16_t g_block[DEMO_AUDIO_METER_BLOCK_SAMPLES];
static demo_audio_meter_model_t g_model;

/* Single writer (the sampler task), single reader (the page thread). */
static volatile int32_t g_smooth_dd;
static volatile int32_t g_raw_dd;
static volatile int32_t g_peak_dd;
static volatile int32_t g_average_dd;
static volatile uint32_t g_samples;
static volatile uint8_t g_zone;
static volatile uint8_t g_source;
static volatile bool g_reset_request;
static volatile bool g_published;
static bool g_started;

static void publish(void)
{
    g_smooth_dd = g_model.smooth_dd;
    g_raw_dd = g_model.raw_dd;
    g_peak_dd = g_model.peak_dd;
    g_average_dd = demo_audio_meter_average_dd(&g_model);
    g_samples = g_model.count;
    g_zone = (uint8_t)demo_audio_meter_zone(g_model.smooth_dd);
    g_published = true;
}

/* --- the audio source ---------------------------------------------------- */

static void audio_power_on(void)
{
    Liot_AonPowerCtl(true);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);
    liot_rtos_task_sleep_ms(2000);
}

static int audio_open(void)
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
        .callback = NULL,
        .cbContext = NULL,
    };
    Liot_AudErr_e ret = Liot_AudioInit(&config);

    liot_trace(DEMO_AUDIO_METER_LOG_PREFIX " audio init ret=%d\n", (int)ret);
    if (ret != L_AUD_ERR_SUCCESS) {
        return 0;
    }
    /* Microphone gain high enough that a normal voice is not silence; the value
     * is the one the record experiment in demo_audio_es8375 uses. */
    (void)Liot_AudioSetMicVolume(8, 200);
    return 1;
}

/* --- the synthetic source ------------------------------------------------ */

static int32_t sweep_reading(uint32_t elapsed_ms, uint32_t seed)
{
    uint32_t period = DEMO_AUDIO_METER_SWEEP_PERIOD_MS;
    uint32_t phase = elapsed_ms % period;
    uint32_t half = period / 2u;
    int32_t span = DEMO_AUDIO_METER_SWEEP_TOP_DD -
                   DEMO_AUDIO_METER_SWEEP_FLOOR_DD;
    int32_t value;
    /* A cheap deterministic wobble: (seed * 1103515245 + 12345) >> 16, mapped to
     * +-jitter. No rand(), so two runs of the demo look the same. */
    uint32_t noise = ((seed * 1103515245u) + 12345u) >> 16;
    int32_t jitter = (int32_t)(noise % (uint32_t)(2 * DEMO_AUDIO_METER_SWEEP_JITTER_DD + 1)) -
                     DEMO_AUDIO_METER_SWEEP_JITTER_DD;

    value = DEMO_AUDIO_METER_SWEEP_FLOOR_DD +
            (int32_t)(((int64_t)span * (int64_t)phase) / (int64_t)half);
    if (phase >= half) {
        value = DEMO_AUDIO_METER_SWEEP_FLOOR_DD +
                (int32_t)(((int64_t)span * (int64_t)(period - phase)) /
                          (int64_t)half);
    }
    return value + jitter;
}

/* --- the sampler --------------------------------------------------------- */

static void sampler_thread(void *argument)
{
    uint32_t tick = 0u;
    uint32_t record_fails = 0u;
    uint32_t seed = 12345u;

    (void)argument;
    liot_trace(DEMO_AUDIO_METER_LOG_PREFIX " sampler start sample_ms=%u\n",
               (unsigned)DEMO_AUDIO_METER_SAMPLE_MS);

    g_source = (uint8_t)DEMO_AUDIO_METER_SRC_AUDIO;
    audio_power_on();
    if (audio_open() == 0) {
        g_source = (uint8_t)DEMO_AUDIO_METER_SRC_SWEEP;
        liot_trace(DEMO_AUDIO_METER_LOG_PREFIX " source=sweep (codec failed)\n");
    } else {
        liot_trace(DEMO_AUDIO_METER_LOG_PREFIX " source=audio\n");
    }

    for (;;) {
        int32_t raw_dd;

        if (g_reset_request) {
            g_reset_request = false;
            demo_audio_meter_reset_stats(&g_model);
        }

        if (g_source == (uint8_t)DEMO_AUDIO_METER_SRC_AUDIO) {
            uint32_t i;
            bool ok = true;

            for (i = 0u; i < DEMO_AUDIO_METER_BLOCKS_PER_READING; i++) {
                if (Liot_AudioRecord((uint8_t *)g_block, (int)sizeof(g_block)) !=
                    L_AUD_ERR_SUCCESS) {
                    ok = false;
                    break;
                }
            }
            if (!ok) {
                record_fails++;
                if (record_fails >= DEMO_AUDIO_METER_MAX_RECORD_FAILS) {
                    g_source = (uint8_t)DEMO_AUDIO_METER_SRC_SWEEP;
                    liot_trace(DEMO_AUDIO_METER_LOG_PREFIX
                               " source=sweep (record failed %u times)\n",
                               (unsigned)record_fails);
                } else {
                    liot_rtos_task_sleep_ms(DEMO_AUDIO_METER_SAMPLE_MS);
                }
                continue;
            }
            record_fails = 0u;
            raw_dd = demo_audio_meter_db_from_pcm(g_block,
                                                  DEMO_AUDIO_METER_BLOCK_SAMPLES);
        } else {
            raw_dd = sweep_reading(tick * DEMO_AUDIO_METER_SAMPLE_MS, seed);
            seed = (seed * 1103515245u) + 12345u;
            liot_rtos_task_sleep_ms(DEMO_AUDIO_METER_SAMPLE_MS);
        }

        (void)demo_audio_meter_feed(&g_model, raw_dd);
        tick++;
        publish();
    }
}

/* --- public API ---------------------------------------------------------- */

bool demo_audio_meter_start(void)
{
    liot_task_t handle = NULL;

    if (g_started) {
        return true;
    }
    g_reset_request = false;
    g_source = (uint8_t)DEMO_AUDIO_METER_SRC_NONE;
    g_published = false;
    demo_audio_meter_init(&g_model, NULL);
    publish();
    g_published = false;

    if (liot_rtos_task_create(&handle, 8 * 1024, LIOT_APP_TASK_PRIORITY,
                              "liot_audio_meter", sampler_thread, NULL) != 0) {
        liot_trace(DEMO_AUDIO_METER_LOG_PREFIX " task create failed\n");
        return false;
    }
    g_started = true;
    return true;
}

bool demo_audio_meter_get(demo_audio_meter_status_t *out)
{
    if (out == NULL) {
        return false;
    }
    out->smooth_dd = g_smooth_dd;
    out->raw_dd = g_raw_dd;
    out->peak_dd = g_peak_dd;
    out->average_dd = g_average_dd;
    out->samples = g_samples;
    out->zone = g_zone;
    out->source = g_source;
    out->running = g_published;
    return g_published;
}

void demo_audio_meter_session_reset(void)
{
    g_reset_request = true;
}

const char *demo_audio_meter_source_name(uint8_t source)
{
    switch (source) {
    case DEMO_AUDIO_METER_SRC_AUDIO:
        return "audio";
    case DEMO_AUDIO_METER_SRC_SWEEP:
        return "sweep";
    default:
        return "none";
    }
}
