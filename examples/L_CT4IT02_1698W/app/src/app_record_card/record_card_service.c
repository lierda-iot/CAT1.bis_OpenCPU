/**
 * @file record_card_service.c
 * @brief Record card worker: ES8375 capture, PCM short mode and optional Opus.
 *
 * One worker task owns the audio driver, the PSRAM PCM buffer and the optional
 * Opus file. The LVGL page only posts commands and reads a small status block,
 * so a slow encode, fsync or playback wait never runs on the UI task.
 */
#include "record_card_service.h"

#include <stdio.h>
#include <string.h>

#include "app_owner.h"
#include "liot_audio2.h"
#include "liot_gpio2.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"

#if defined(APP_RECORD_CARD_OPUS_EN)
#include "liot_fs_api.h"
#include "opus.h"
#define RC_OPUS_EN                  1
#else
#define RC_OPUS_EN                  0
#endif

#ifndef APP_RECORD_CARD_MAX_SECONDS
#define APP_RECORD_CARD_MAX_SECONDS 300
#endif

#define RC_TAG                      "[record-card]"
#define RC_OWNER_ID                 "record_card"
#define RC_CMD_QUEUE_DEPTH          (8u)
#define RC_TASK_STACK_BYTES         (24u * 1024u)
#define RC_CAPTURE_BLOCK_BYTES      (5120u)
#define RC_CAPTURE_GUARD_BYTES      (8u)
#define RC_CAPTURE_GUARD_BYTE       (0x5Au)
#define RC_RECORD_RETRY_MAX         (4u)
#define RC_PCM_PLAY_CHUNK_BYTES     (32000u)
#define RC_TASK_PRIORITY            (LIOT_APP_TASK_PRIORITY)

#if RC_OPUS_EN
#define RC_OPUS_FILE_TMP            "record_card.tmp"
#define RC_OPUS_FILE_FINAL          "record_card.rcd"
#define RC_OPUS_PKT_MAX             (1600u)
#define RC_OPUS_STORE_BUF_BYTES     (4096u)
#define RC_OPUS_PLAY_SLOT_BYTES     (16000u)
#endif

typedef enum {
    RC_CMD_INIT = 0,
    RC_CMD_START,
    RC_CMD_REPLAY,
    RC_CMD_DELETE,
    RC_CMD_LEAVE
} rc_cmd_id_t;

typedef struct {
    uint8_t id;
    uint32_t gen;
} rc_cmd_t;

static liot_task_t s_worker;
static liot_queue_t s_queue;
static bool s_queue_ready;
static bool s_worker_ready;
static volatile record_card_status_t s_status;
static volatile uint32_t s_claim_gen;
static volatile uint8_t s_stop_kind; /* 0 none, 1 user stop, 2 leave */
static volatile bool s_owned;
static record_card_core_t s_core;

static uint8_t s_capture[RC_CAPTURE_BLOCK_BYTES + RC_CAPTURE_GUARD_BYTES * 2u];
static uint8_t *s_pcm_buf;
static uint32_t s_pcm_bytes;
static volatile uint8_t s_pcm_play_clock_active;
static volatile uint32_t s_pcm_play_started_tick;

static void rc_worker(void *argument);

#if RC_OPUS_EN
static OpusEncoder *s_encoder;
static OpusDecoder *s_decoder;
static uint8_t *s_opus_play;
static uint8_t s_opus_pkt[RC_OPUS_PKT_MAX];
static uint8_t s_opus_store[RC_OPUS_STORE_BUF_BYTES];
static LFILE s_file = -1;
#endif

static void rc_set_state(record_card_state_t state)
{
    s_status.state = state;
}

static void rc_set_error(record_card_error_t error)
{
    s_status.last_error = (uint8_t)error;
}

static void rc_clear_stop(void)
{
    s_stop_kind = 0u;
}

static void rc_pcm_play_clock_start(void)
{
    s_pcm_play_started_tick = liot_rtos_get_system_tick();
    s_pcm_play_clock_active = 1u;
}

static void rc_pcm_play_clock_stop(void)
{
    s_pcm_play_clock_active = 0u;
}

static uint32_t rc_pcm_play_clock_elapsed(void)
{
    if (!s_pcm_play_clock_active) return s_status.elapsed_ms;
    return record_card_clamp_elapsed_ms(s_pcm_play_started_tick,
                                        liot_rtos_get_system_tick(),
                                        s_status.total_ms);
}

static bool rc_post_cmd(uint8_t id, uint32_t gen)
{
    rc_cmd_t cmd;

    if (!s_queue_ready) return false;
    cmd.id = id;
    cmd.gen = gen;
    if (liot_rtos_queue_release(s_queue, sizeof(cmd), (uint8_t *)&cmd,
                                LIOT_NO_WAIT) != LIOT_OSI_SUCCESS) {
        liot_trace(RC_TAG " cmd queue full id=%u\n", (unsigned)id);
        return false;
    }
    return true;
}

bool record_card_service_enter(void)
{
    if (!s_queue_ready) {
        if (liot_rtos_queue_create(&s_queue, sizeof(rc_cmd_t),
                                   RC_CMD_QUEUE_DEPTH) != LIOT_OSI_SUCCESS) {
            liot_trace(RC_TAG " cmd queue create failed\n");
            return false;
        }
        s_queue_ready = true;
    }
    if (!s_worker_ready) {
        if (liot_rtos_task_create(&s_worker, RC_TASK_STACK_BYTES, RC_TASK_PRIORITY,
                                  (char *)"record_card", rc_worker, NULL) != LIOT_OSI_SUCCESS) {
            liot_trace(RC_TAG " worker create failed\n");
            return false;
        }
        s_worker_ready = true;
    }
    if (!app_owner_claim(APP_OWNER_CODEC, RC_OWNER_ID)) {
        liot_trace(RC_TAG " codec busy, page declined\n");
        return false;
    }
    s_owned = true;
    s_claim_gen++;
    s_stop_kind = 0u;
    s_status.state = RC_STATE_INIT;
    s_status.last_error = RC_ERR_NONE;
    s_status.opus = RC_OPUS_EN ? 1u : 0u;
    s_status.max_ms = RC_OPUS_EN
        ? (uint32_t)APP_RECORD_CARD_MAX_SECONDS * 1000u
        : RC_PCM_MAX_SECONDS * 1000u;
    if (!rc_post_cmd(RC_CMD_INIT, s_claim_gen)) {
        app_owner_release(APP_OWNER_CODEC, RC_OWNER_ID);
        s_owned = false;
        return false;
    }
    return true;
}

void record_card_service_leave(void)
{
    if (!s_queue_ready) return;
    if (!s_owned) return;
    if (s_status.state == RC_STATE_PLAYING) {
        (void)Liot_AudioStop();
    }
    if (s_stop_kind == 0u) s_stop_kind = 2u;
    (void)rc_post_cmd(RC_CMD_LEAVE, s_claim_gen);
}

void record_card_service_start(void)
{
    (void)rc_post_cmd(RC_CMD_START, s_claim_gen);
}

void record_card_service_stop(void)
{
    if (s_status.state == RC_STATE_PLAYING) {
        (void)Liot_AudioStop();
    }
    if ((s_status.state == RC_STATE_RECORDING ||
         s_status.state == RC_STATE_PLAYING) && s_stop_kind == 0u) {
        s_stop_kind = 1u;
    }
}

void record_card_service_replay(void)
{
    (void)rc_post_cmd(RC_CMD_REPLAY, s_claim_gen);
}

void record_card_service_delete(void)
{
    (void)rc_post_cmd(RC_CMD_DELETE, s_claim_gen);
}

bool record_card_service_retry(void)
{
    if (!s_queue_ready || !s_worker_ready) return record_card_service_enter();
    if (!app_owner_claim(APP_OWNER_CODEC, RC_OWNER_ID)) {
        liot_trace(RC_TAG " retry codec busy\n");
        return false;
    }
    s_owned = true;
    s_claim_gen++;
    s_stop_kind = 0u;
    s_status.state = RC_STATE_INIT;
    s_status.last_error = RC_ERR_NONE;
    s_status.opus = RC_OPUS_EN ? 1u : 0u;
    s_status.max_ms = RC_OPUS_EN
        ? (uint32_t)APP_RECORD_CARD_MAX_SECONDS * 1000u
        : RC_PCM_MAX_SECONDS * 1000u;
    if (!rc_post_cmd(RC_CMD_INIT, s_claim_gen)) {
        app_owner_release(APP_OWNER_CODEC, RC_OWNER_ID);
        s_owned = false;
        return false;
    }
    return true;
}

void record_card_service_get_status(record_card_status_t *status)
{
    if (status == NULL) return;
    status->state = (record_card_state_t)s_status.state;
    status->elapsed_ms = s_status.elapsed_ms;
    status->total_ms = s_status.total_ms;
    status->max_ms = s_status.max_ms;
    status->frames = s_status.frames;
    status->free_bytes = s_status.free_bytes;
    status->has_data = s_status.has_data != 0u;
    status->opus = s_status.opus != 0u;
    status->last_error = s_status.last_error;
    status->peak = s_status.peak;
    status->level = s_status.level;
    if (s_status.state == RC_STATE_PLAYING && !s_status.opus &&
        s_pcm_play_clock_active && status->total_ms > 0u) {
        status->elapsed_ms = record_card_clamp_elapsed_ms(
            s_pcm_play_started_tick, liot_rtos_get_system_tick(),
            status->total_ms);
    }
}

static uint32_t rc_isqrt(uint32_t value)
{
    uint32_t root = 0u;
    uint32_t bit = 1u << 30;

    while (bit > value) bit >>= 2;
    while (bit != 0u) {
        if (value >= root + bit) {
            value -= root + bit;
            root = (root >> 1) + bit;
        } else {
            root >>= 1;
        }
        bit >>= 2;
    }
    return root;
}

static void rc_block_metrics(const uint8_t *data, uint32_t bytes,
                             uint8_t *peak_out, uint8_t *level_out)
{
    const int16_t *samples = (const int16_t *)data;
    uint32_t count = bytes / sizeof(int16_t);
    uint32_t i;
    int32_t peak = 0;

    for (i = 0u; i < count; ++i) {
        int32_t value = samples[i];
        if (value < 0) value = -value;
        if (value > peak) peak = value;
        if (peak >= 32767) break;
    }
    if (peak_out != NULL) {
        if (peak <= 0) {
            *peak_out = 0u;
        } else if (peak > 255) {
            *peak_out = 255u; /* only a small diagnostic scale is reported */
        } else {
            *peak_out = (uint8_t)peak;
        }
    }
    if (level_out != NULL) {
        uint32_t root = (peak > 0) ? rc_isqrt((uint32_t)peak) : 0u;
        uint32_t level = (root * 100u + 90u) / 181u;
        if (level > 100u) level = 100u;
        *level_out = (uint8_t)level;
    }
}

static bool rc_init_cancelled(uint32_t gen)
{
    return s_stop_kind == 2u || s_claim_gen != gen;
}

static bool rc_audio_power_and_init(uint32_t gen, bool *cancelled)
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
        .use3A = 0,
    };
    Liot_AudErr_e ret;
    uint32_t started = liot_rtos_get_system_tick();
    uint8_t wait_step;

    if (cancelled != NULL) *cancelled = false;
    (void)Liot_AonPowerCtl(true);
    (void)Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    (void)Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    (void)Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);
    for (wait_step = 0u; wait_step < 10u; ++wait_step) {
        liot_rtos_task_sleep_ms(200u);
        if (rc_init_cancelled(gen)) {
            if (cancelled != NULL) *cancelled = true;
            return false;
        }
    }
    ret = Liot_AudioInit(&config);
    liot_trace(RC_TAG " es8375 init ret=%d ms=%u\n", (int)ret,
               (unsigned)(liot_rtos_get_system_tick() - started));
    if (ret != L_AUD_ERR_SUCCESS) return false;
    (void)Liot_AudioSetVolume(60);
    (void)Liot_AudioSetCodecVolume(60);
    (void)Liot_AudioSetMicVolume(8, 200);
    return true;
}

static int rc_record_block(void)
{
    uint8_t *pcm = s_capture + RC_CAPTURE_GUARD_BYTES;
    uint32_t i;
    Liot_AudErr_e ret;

    memset(s_capture, RC_CAPTURE_GUARD_BYTE, sizeof(s_capture));
    ret = Liot_AudioRecord(pcm, RC_CAPTURE_BLOCK_BYTES);
    if (ret != L_AUD_ERR_SUCCESS) return -1;
    for (i = 0u; i < RC_CAPTURE_GUARD_BYTES; ++i) {
        if (s_capture[i] != RC_CAPTURE_GUARD_BYTE ||
            s_capture[sizeof(s_capture) - 1u - i] != RC_CAPTURE_GUARD_BYTE) {
            return -2;
        }
    }
    return 0;
}

static bool rc_pcm_alloc(void)
{
    if (s_pcm_buf != NULL) return true;
    s_pcm_buf = (uint8_t *)liot_rtos_malloc(RC_PCM_MAX_BYTES);
    if (s_pcm_buf == NULL) {
        rc_set_error(RC_ERR_ALLOC);
        liot_trace(RC_TAG " pcm alloc failed bytes=%u\n", (unsigned)RC_PCM_MAX_BYTES);
        return false;
    }
    return true;
}

static bool rc_pcm_record(void)
{
    uint32_t written = 0u;
    uint32_t failures = 0u;
    uint8_t peak = 0u;
    bool fatal = false;

    if (!rc_pcm_alloc()) return false;
    s_pcm_bytes = 0u;
    s_status.max_ms = RC_PCM_MAX_SECONDS * 1000u;
    s_status.elapsed_ms = 0u;
    s_status.frames = 0u;
    s_status.level = 0u;
    while (!fatal && s_stop_kind == 0u && written < RC_PCM_MAX_BYTES) {
        int ret = rc_record_block();
        uint8_t block_peak;
        uint8_t block_level;

        if (ret == -2) {
            rc_set_error(RC_ERR_RECORD);
            liot_trace(RC_TAG " capture guard fail\n");
            fatal = true;
            break;
        }
        if (ret != 0) {
            failures++;
            if (failures >= RC_RECORD_RETRY_MAX) {
                rc_set_error(RC_ERR_RECORD);
                liot_trace(RC_TAG " record fail retries=%u\n", (unsigned)failures);
                fatal = true;
                break;
            }
            liot_rtos_task_sleep_ms(20u);
            continue;
        }
        failures = 0u;
        rc_block_metrics(s_capture + RC_CAPTURE_GUARD_BYTES,
                         RC_CAPTURE_BLOCK_BYTES, &block_peak, &block_level);
        if (block_peak > peak) peak = block_peak;
        memcpy(s_pcm_buf + written, s_capture + RC_CAPTURE_GUARD_BYTES,
               RC_CAPTURE_BLOCK_BYTES);
        written += RC_CAPTURE_BLOCK_BYTES;
        s_status.elapsed_ms = written / (RC_PCM_BYTES_PER_SECOND / 1000u);
        s_status.peak = peak;
        s_status.level = block_level;
    }
    s_status.level = 0u;
    if (fatal) return false;
    s_pcm_bytes = written;
    s_core.has_data = (written > 0u);
    (void)record_card_core_apply(&s_core, RC_EV_STOP);
    rc_set_state(RC_STATE_FINALIZING);
    s_status.has_data = s_core.has_data != false;
    s_status.total_ms = written / (RC_PCM_BYTES_PER_SECOND / 1000u);
    s_status.frames = written / (RC_CAPTURE_BLOCK_BYTES / 8u);
    liot_trace(RC_TAG " rec end bytes=%u ms=%u peak=%u\n",
               (unsigned)written, (unsigned)s_status.elapsed_ms, (unsigned)peak);
    return true;
}

static bool rc_pcm_play(void)
{
    uint32_t offset = 0u;
    Liot_AudErr_e ret;

    if (s_pcm_buf == NULL || s_pcm_bytes == 0u) {
        rc_set_error(RC_ERR_EMPTY);
        return false;
    }
    s_status.total_ms = s_pcm_bytes / (RC_PCM_BYTES_PER_SECOND / 1000u);
    rc_pcm_play_clock_start();
    ret = Liot_AudioPlay(s_pcm_buf, (int)s_pcm_bytes);
    if (ret == L_AUD_ERR_SUCCESS) {
        Liot_AudErr_e wait_ret;

        wait_ret = Liot_AudioWaitPlayFinish(LIOT_WAIT_FOREVER);
        if (s_stop_kind != 0u) {
            s_status.elapsed_ms = rc_pcm_play_clock_elapsed();
            rc_pcm_play_clock_stop();
            return true;
        }
        if (wait_ret != L_AUD_ERR_SUCCESS) {
            s_status.elapsed_ms = rc_pcm_play_clock_elapsed();
            rc_pcm_play_clock_stop();
            rc_set_error(RC_ERR_PLAY);
            return false;
        }
        s_status.elapsed_ms = s_status.total_ms;
        rc_pcm_play_clock_stop();
        return true;
    }

    /* A long single call was refused; fall back to chunks the card already
     * proved playable. */
    while (offset < s_pcm_bytes) {
        uint32_t chunk = s_pcm_bytes - offset;
        if (chunk > RC_PCM_PLAY_CHUNK_BYTES) chunk = RC_PCM_PLAY_CHUNK_BYTES;
        if (s_stop_kind != 0u) break;
        ret = Liot_AudioPlay(s_pcm_buf + offset, (int)chunk);
        if (ret != L_AUD_ERR_SUCCESS) {
            s_status.elapsed_ms = rc_pcm_play_clock_elapsed();
            rc_pcm_play_clock_stop();
            rc_set_error(RC_ERR_PLAY);
            return false;
        }
        (void)Liot_AudioWaitPlayFinish(LIOT_WAIT_FOREVER);
        if (s_stop_kind != 0u) break;
        offset += chunk;
        s_status.elapsed_ms = offset / (RC_PCM_BYTES_PER_SECOND / 1000u);
    }
    if (s_stop_kind != 0u) {
        s_status.elapsed_ms = rc_pcm_play_clock_elapsed();
        rc_pcm_play_clock_stop();
        return true;
    }
    s_status.elapsed_ms = s_status.total_ms;
    rc_pcm_play_clock_stop();
    return true;
}

#if RC_OPUS_EN
static void rc_opus_free(void)
{
    if (s_encoder != NULL) {
        opus_encoder_destroy(s_encoder);
        s_encoder = NULL;
    }
    if (s_decoder != NULL) {
        opus_decoder_destroy(s_decoder);
        s_decoder = NULL;
    }
    if (s_opus_play != NULL) {
        liot_rtos_free(s_opus_play);
        s_opus_play = NULL;
    }
    if (s_file >= 0) {
        (void)liot_fclose(s_file);
        s_file = -1;
    }
}

static bool rc_opus_alloc(void)
{
    int error = OPUS_OK;

    if (s_encoder == NULL) {
        s_encoder = opus_encoder_create(RC_SAMPLE_RATE_HZ, 1, OPUS_APPLICATION_VOIP, &error);
        if (s_encoder == NULL || error != OPUS_OK) {
            s_encoder = NULL;
            rc_set_error(RC_ERR_ALLOC);
            return false;
        }
        (void)opus_encoder_ctl(s_encoder, OPUS_SET_BITRATE(16000));
        (void)opus_encoder_ctl(s_encoder, OPUS_SET_COMPLEXITY(0));
        (void)opus_encoder_ctl(s_encoder, OPUS_SET_VBR(1));
        (void)opus_encoder_ctl(s_encoder, OPUS_SET_DTX(0));
        (void)opus_encoder_ctl(s_encoder, OPUS_SET_SIGNAL(OPUS_SIGNAL_VOICE));
        (void)opus_encoder_ctl(s_encoder, OPUS_SET_MAX_BANDWIDTH(OPUS_BANDWIDTH_WIDEBAND));
    }
    if (s_decoder == NULL) {
        s_decoder = opus_decoder_create(RC_SAMPLE_RATE_HZ, 1, &error);
        if (s_decoder == NULL || error != OPUS_OK) {
            s_decoder = NULL;
            rc_set_error(RC_ERR_ALLOC);
            return false;
        }
    }
    if (s_opus_play == NULL) {
        s_opus_play = (uint8_t *)liot_rtos_malloc(RC_OPUS_PLAY_SLOT_BYTES * 2u);
        if (s_opus_play == NULL) {
            rc_set_error(RC_ERR_ALLOC);
            return false;
        }
    }
    return true;
}

static bool rc_fs_write(const uint8_t *data, uint32_t bytes)
{
    int written;

    if (bytes == 0u) return true;
    written = liot_fwrite((void *)data, 1u, bytes, s_file);
    if (written != (int)bytes) {
        rc_set_error(RC_ERR_STORE);
        return false;
    }
    return true;
}

static bool rc_fs_read(uint8_t *data, uint32_t bytes)
{
    int got;

    if (bytes == 0u) return true;
    got = liot_fread(data, 1u, bytes, s_file);
    if (got != (int)bytes) {
        rc_set_error(RC_ERR_FILE);
        return false;
    }
    return true;
}

static bool rc_opus_portable_seconds(uint32_t *seconds)
{
    int32_t free_bytes = liot_internal_fs_free_size_get();
    uint32_t max_seconds = (uint32_t)APP_RECORD_CARD_MAX_SECONDS;
    uint32_t allowed;

    if (free_bytes <= 0) {
        rc_set_error(RC_ERR_SPACE);
        return false;
    }
    if (max_seconds < 1u) max_seconds = 1u;
    if (max_seconds > RC_OPUS_MAX_SECONDS_HARD) max_seconds = RC_OPUS_MAX_SECONDS_HARD;
    allowed = record_card_opus_seconds_from_free(free_bytes, RC_OPUS_RESERVE_BYTES,
                                                 max_seconds);
    s_status.free_bytes = free_bytes;
    if (allowed < 1u) {
        rc_set_error(RC_ERR_SPACE);
        liot_trace(RC_TAG " fs space low free=%d\n", (int)free_bytes);
        return false;
    }
    liot_trace(RC_TAG " opus space seconds=%u free=%d\n",
               (unsigned)allowed, (int)free_bytes);
    *seconds = allowed;
    return true;
}

static bool rc_opus_record(void)
{
    record_card_file_header_t header;
    record_card_file_footer_t footer;
    uint8_t header_bytes[RC_FILE_HEADER_BYTES];
    uint8_t footer_bytes[RC_FILE_FOOTER_BYTES];
    uint8_t length_bytes[2];
    uint32_t seconds = 0u;
    uint32_t target_frames;
    uint32_t frames = 0u;
    uint32_t store_len = 0u;
    uint32_t crc = record_card_crc32_begin();
    uint8_t peak = 0u;
    uint32_t failures = 0u;
    uint8_t reason = (uint8_t)RC_END_USER;
    bool fatal = false;

    if (!rc_opus_alloc()) return false;
    if (!rc_opus_portable_seconds(&seconds)) return false;
    target_frames = seconds * (1000u / RC_OPUS_FRAME_MS);
    s_status.max_ms = seconds * 1000u;
    s_status.elapsed_ms = 0u;
    s_status.frames = 0u;
    s_status.level = 0u;
    (void)opus_encoder_ctl(s_encoder, OPUS_RESET_STATE);
    s_file = liot_fopen(RC_OPUS_FILE_TMP, "w+");
    if (s_file < 0) {
        rc_set_error(RC_ERR_STORE);
        return false;
    }
    memset(&header, 0, sizeof(header));
    header.version = RC_FILE_VERSION;
    header.codec = RC_FILE_CODEC_OPUS;
    header.frame_ms = RC_OPUS_FRAME_MS;
    header.sample_rate = RC_SAMPLE_RATE_HZ;
    header.channels = RC_CHANNELS;
    header.bitrate = 16000u;
    header.max_seconds = (uint16_t)seconds;
    record_card_header_encode(header_bytes, &header);
    if (!rc_fs_write(header_bytes, sizeof(header_bytes))) {
        fatal = true;
    }

    while (!fatal && frames < target_frames) {
        int block_ret;
        uint32_t frame_idx;
        uint8_t *pcm;

        if (s_stop_kind != 0u) {
            reason = (uint8_t)RC_END_USER;
            break;
        }
        block_ret = rc_record_block();
        if (block_ret == -2) {
            rc_set_error(RC_ERR_RECORD);
            fatal = true;
            break;
        }
        if (block_ret != 0) {
            failures++;
            if (failures >= RC_RECORD_RETRY_MAX) {
                rc_set_error(RC_ERR_RECORD);
                fatal = true;
                break;
            }
            liot_rtos_task_sleep_ms(20u);
            continue;
        }
        failures = 0u;
        pcm = s_capture + RC_CAPTURE_GUARD_BYTES;
        {
            uint8_t block_peak;
            uint8_t block_level;
            rc_block_metrics(pcm, RC_CAPTURE_BLOCK_BYTES,
                             &block_peak, &block_level);
            if (block_peak > peak) peak = block_peak;
            s_status.level = block_level;
        }
        for (frame_idx = 0u; frame_idx < (RC_CAPTURE_BLOCK_BYTES / 640u); ++frame_idx) {
            int encoded;
            uint32_t packet_bytes;

            if (frames >= target_frames) break;
            encoded = opus_encode(s_encoder,
                                  (const opus_int16 *)(pcm + frame_idx * 640u),
                                  (int)RC_OPUS_FRAME_SAMPLES,
                                  s_opus_pkt, (opus_int32)sizeof(s_opus_pkt));
            if (encoded <= 0) {
                rc_set_error(RC_ERR_ENCODE);
                liot_trace(RC_TAG " encode fail ret=%d\n", encoded);
                fatal = true;
                break;
            }
            packet_bytes = (uint32_t)encoded;
            if (store_len + 2u + packet_bytes > sizeof(s_opus_store)) {
                if (!rc_fs_write(s_opus_store, store_len)) {
                    fatal = true;
                    break;
                }
                store_len = 0u;
            }
            length_bytes[0] = (uint8_t)(packet_bytes & 0xFFu);
            length_bytes[1] = (uint8_t)((packet_bytes >> 8) & 0xFFu);
            memcpy(s_opus_store + store_len, length_bytes, 2u);
            store_len += 2u;
            memcpy(s_opus_store + store_len, s_opus_pkt, packet_bytes);
            store_len += packet_bytes;
            crc = record_card_crc32_update(crc, length_bytes, 2u);
            crc = record_card_crc32_update(crc, s_opus_pkt, packet_bytes);
            frames++;
            s_status.frames = frames;
            s_status.elapsed_ms = frames * RC_OPUS_FRAME_MS;
            s_status.peak = peak;
            if (frames >= target_frames) {
                reason = (uint8_t)RC_END_LIMIT;
                break;
            }
        }
        if (!fatal && (frames % (1000u / RC_OPUS_FRAME_MS)) == 0u) {
            if (store_len > 0u) {
                if (!rc_fs_write(s_opus_store, store_len)) fatal = true;
                store_len = 0u;
            }
            if (!fatal) {
                int free_bytes;
                (void)liot_fsync(s_file);
                free_bytes = liot_internal_fs_free_size_get();
                s_status.free_bytes = free_bytes;
                if (free_bytes >= 0 && free_bytes < (int)RC_OPUS_RESERVE_BYTES) {
                    reason = (uint8_t)RC_END_SPACE;
                    break;
                }
            }
        }
    }

    if (fatal) {
        (void)liot_fclose(s_file);
        s_file = -1;
        (void)liot_remove(RC_OPUS_FILE_TMP);
        return false;
    }
    (void)record_card_core_apply(&s_core, RC_EV_STOP);
    rc_set_state(RC_STATE_FINALIZING);
    if (store_len > 0u) {
        if (!rc_fs_write(s_opus_store, store_len)) fatal = true;
        store_len = 0u;
    }
    if (!fatal && frames == 0u) {
        (void)liot_fclose(s_file);
        s_file = -1;
        (void)liot_remove(RC_OPUS_FILE_TMP);
        s_core.has_data = false;
        s_status.has_data = 0u;
        s_status.total_ms = 0u;
        s_status.level = 0u;
        return true;
    }
    memset(&footer, 0, sizeof(footer));
    footer.frames = frames;
    footer.samples = frames * RC_OPUS_FRAME_SAMPLES;
    footer.end_reason = reason;
    footer.crc32 = record_card_crc32_end(crc);
    record_card_footer_encode(footer_bytes, &footer);
    if (!fatal) fatal = !rc_fs_write(footer_bytes, sizeof(footer_bytes));
    if (!fatal) (void)liot_fsync(s_file);
    if (s_file >= 0) {
        (void)liot_fclose(s_file);
        s_file = -1;
    }
    if (!fatal) {
        int renamed = liot_rename(RC_OPUS_FILE_TMP, RC_OPUS_FILE_FINAL);
        if (renamed != 0) {
            (void)liot_remove(RC_OPUS_FILE_FINAL);
            renamed = liot_rename(RC_OPUS_FILE_TMP, RC_OPUS_FILE_FINAL);
        }
        if (renamed != 0) {
            rc_set_error(RC_ERR_STORE);
            fatal = true;
        }
    }
    if (fatal) {
        (void)liot_remove(RC_OPUS_FILE_TMP);
        return false;
    }
    s_core.has_data = true;
    s_status.has_data = 1u;
    s_status.total_ms = frames * RC_OPUS_FRAME_MS;
    s_status.elapsed_ms = s_status.total_ms;
    s_status.frames = frames;
    s_status.peak = peak;
    s_status.level = 0u;
    s_status.free_bytes = liot_internal_fs_free_size_get();
    liot_trace(RC_TAG " rec end frames=%u ms=%u reason=%u\n",
               (unsigned)frames, (unsigned)s_status.total_ms, (unsigned)reason);
    liot_trace(RC_TAG " rec space free=%d peak=%u\n",
               (int)s_status.free_bytes, (unsigned)peak);
    return true;
}

static bool rc_opus_decode_slot(uint32_t *frames_left, uint8_t *out,
                                uint32_t cap, uint32_t *out_len,
                                uint32_t *crc, uint32_t *decoded, bool *eof)
{
    *out_len = 0u;
    *eof = false;
    if (frames_left == NULL || out == NULL) return false;
    while (*frames_left > 0u && (*out_len + 640u) <= cap) {
        uint8_t length_bytes[2];
        uint32_t packet_bytes;
        int samples;

        if (!rc_fs_read(length_bytes, 2u)) return false;
        packet_bytes = (uint32_t)length_bytes[0] | ((uint32_t)length_bytes[1] << 8);
        if (packet_bytes == 0u || packet_bytes > RC_OPUS_PKT_MAX) {
            rc_set_error(RC_ERR_FILE);
            return false;
        }
        if (!rc_fs_read(s_opus_pkt, packet_bytes)) return false;
        crc[0] = record_card_crc32_update(*crc, length_bytes, 2u);
        crc[0] = record_card_crc32_update(*crc, s_opus_pkt, packet_bytes);
        samples = opus_decode(s_decoder, s_opus_pkt, (opus_int32)packet_bytes,
                              (opus_int16 *)(out + *out_len),
                              RC_OPUS_FRAME_SAMPLES, 0);
        if (samples != (int)RC_OPUS_FRAME_SAMPLES) {
            rc_set_error(RC_ERR_PLAY);
            return false;
        }
        *out_len += (uint32_t)samples * 2u;
        (*frames_left)--;
        (*decoded)++;
    }
    *eof = (*frames_left == 0u);
    return true;
}

static bool rc_opus_play_fail(record_card_error_t error, unsigned stage)
{
    rc_set_error(error);
    liot_trace(RC_TAG " play fail stage=%u code=%u\n",
               (unsigned)stage, (unsigned)error);
    if (s_file >= 0) {
        (void)liot_fclose(s_file);
        s_file = -1;
    }
    return false;
}

static bool rc_opus_play(void)
{
    record_card_file_header_t header;
    record_card_file_footer_t footer;
    uint8_t bytes[RC_FILE_HEADER_BYTES];
    uint8_t *buf_a;
    uint8_t *buf_b;
    uint32_t frames_left;
    uint32_t frames_total;
    uint32_t decoded = 0u;
    uint32_t crc = record_card_crc32_begin();
    uint32_t len_a = 0u;
    uint32_t len_b = 0u;
    bool eof = false;
    bool playing = false;
    int size;

    if (!rc_opus_alloc()) return false;
    /* On this SDK liot_file_exist() returns 0 when the file IS present (the
     * opposite of the C convention); the asset-store implementation records it. */
    if (liot_file_exist(RC_OPUS_FILE_FINAL) != 0)
        return rc_opus_play_fail(RC_ERR_EMPTY, 1u);
    s_file = liot_fopen(RC_OPUS_FILE_FINAL, "r");
    if (s_file < 0) return rc_opus_play_fail(RC_ERR_FILE, 2u);
    size = liot_fsize(s_file);
    liot_trace(RC_TAG " play open size=%d\n", size);
    if (size < (int)(RC_FILE_HEADER_BYTES + RC_FILE_FOOTER_BYTES)) {
        return rc_opus_play_fail(RC_ERR_FILE, 3u);
    }
    if (!rc_fs_read(bytes, sizeof(bytes)) ||
        !record_card_header_decode(bytes, &header)) {
        return rc_opus_play_fail(RC_ERR_FILE, 4u);
    }
    if (liot_fseek(s_file, -(long)RC_FILE_FOOTER_BYTES, LIOT_SEEK_END) < 0 ||
        !rc_fs_read(bytes, sizeof(bytes)) ||
        !record_card_footer_decode(bytes, &footer)) {
        return rc_opus_play_fail(RC_ERR_FILE, 5u);
    }
    frames_left = footer.frames;
    frames_total = footer.frames;
    liot_trace(RC_TAG " play file frames=%u crc=%08x\n",
               (unsigned)footer.frames, (unsigned)footer.crc32);
    if (frames_left == 0u || (uint32_t)size <
        RC_FILE_HEADER_BYTES + RC_FILE_FOOTER_BYTES) {
        return rc_opus_play_fail(RC_ERR_EMPTY, 6u);
    }
    if (liot_fseek(s_file, (long)RC_FILE_HEADER_BYTES, LIOT_SEEK_SET) < 0) {
        return rc_opus_play_fail(RC_ERR_FILE, 7u);
    }
    buf_a = s_opus_play;
    buf_b = s_opus_play + RC_OPUS_PLAY_SLOT_BYTES;
    (void)opus_decoder_ctl(s_decoder, OPUS_RESET_STATE);
    s_status.total_ms = frames_total * RC_OPUS_FRAME_MS;
    s_status.elapsed_ms = 0u;
    if (!rc_opus_decode_slot(&frames_left, buf_a, RC_OPUS_PLAY_SLOT_BYTES,
                             &len_a, &crc, &decoded, &eof)) {
        return rc_opus_play_fail((record_card_error_t)s_status.last_error, 8u);
    }
    liot_trace(RC_TAG " play slot0=%u frames=%u\n",
               (unsigned)len_a, (unsigned)decoded);
    if (len_a > 0u && s_stop_kind == 0u) {
        if (Liot_AudioPlay(buf_a, (int)len_a) != L_AUD_ERR_SUCCESS) {
            return rc_opus_play_fail(RC_ERR_PLAY, 9u);
        }
        playing = true;
    }
    while (playing && s_stop_kind == 0u) {
        bool next_eof = eof;
        if (!eof) {
            if (!rc_opus_decode_slot(&frames_left, buf_b, RC_OPUS_PLAY_SLOT_BYTES,
                                     &len_b, &crc, &decoded, &next_eof)) {
                (void)Liot_AudioStop();
                (void)Liot_AudioWaitPlayFinish(LIOT_WAIT_FOREVER);
                return rc_opus_play_fail((record_card_error_t)s_status.last_error, 10u);
            }
        }
        (void)Liot_AudioWaitPlayFinish(LIOT_WAIT_FOREVER);
        playing = false;
        if (s_stop_kind != 0u) break;
        s_status.elapsed_ms = decoded * RC_OPUS_FRAME_MS;
        if (len_b == 0u) break;
        if (Liot_AudioPlay(buf_b, (int)len_b) != L_AUD_ERR_SUCCESS) {
            return rc_opus_play_fail(RC_ERR_PLAY, 11u);
        }
        playing = true;
        eof = next_eof;
        {
            uint8_t *tmp = buf_a;
            buf_a = buf_b;
            buf_b = tmp;
            len_a = len_b;
            len_b = 0u;
        }
    }
    if (playing) {
        (void)Liot_AudioWaitPlayFinish(LIOT_WAIT_FOREVER);
    }
    if (s_file >= 0) {
        (void)liot_fclose(s_file);
        s_file = -1;
    }
    if (s_stop_kind == 0u) {
        if (frames_left != 0u || decoded != frames_total ||
            record_card_crc32_end(crc) != footer.crc32) {
            liot_trace(RC_TAG " play crc left=%u decoded=%u\n",
                       (unsigned)frames_left, (unsigned)decoded);
            return rc_opus_play_fail(RC_ERR_CRC, 12u);
        }
        s_status.elapsed_ms = s_status.total_ms;
    }
    liot_trace(RC_TAG " play end frames=%u ms=%u underrun=0\n",
               (unsigned)decoded, (unsigned)(decoded * RC_OPUS_FRAME_MS));
    return true;
}
#endif /* RC_OPUS_EN */

static bool rc_play(void)
{
    rc_pcm_play_clock_stop();
    s_status.elapsed_ms = 0u;
    s_status.last_error = RC_ERR_NONE;
#if RC_OPUS_EN
    return rc_opus_play();
#else
    return rc_pcm_play();
#endif
}

static void rc_worker_init(uint32_t gen)
{
    bool cancelled = false;

    if (rc_init_cancelled(gen)) return;
    record_card_core_init(&s_core);
    rc_pcm_play_clock_stop();
    s_pcm_play_started_tick = 0u;
    s_status.elapsed_ms = 0u;
    s_status.total_ms = 0u;
    s_status.frames = 0u;
    s_status.peak = 0u;
    s_status.level = 0u;
    s_status.opus = RC_OPUS_EN ? 1u : 0u;
    s_status.max_ms = RC_OPUS_EN
        ? (uint32_t)APP_RECORD_CARD_MAX_SECONDS * 1000u
        : RC_PCM_MAX_SECONDS * 1000u;
    s_status.free_bytes = 0;
    s_status.has_data = 0u;
    s_status.last_error = RC_ERR_NONE;
    rc_set_state(RC_STATE_INIT);
#if RC_OPUS_EN
    rc_opus_free();
#endif
    if (!rc_audio_power_and_init(gen, &cancelled)) {
        if (cancelled) {
            liot_trace(RC_TAG " init cancelled gen_ok=%u\n",
                       (unsigned)(s_claim_gen == gen));
            return;
        }
        rc_set_error(RC_ERR_AUDIO_INIT);
        (void)Liot_AudioDeInit();
        (void)record_card_core_apply(&s_core, RC_EV_INIT_FAIL);
        rc_set_state(RC_STATE_ERROR);
        if (s_claim_gen == gen) {
            app_owner_release(APP_OWNER_CODEC, RC_OWNER_ID);
            s_owned = false;
        }
        return;
    }
    if (rc_init_cancelled(gen)) {
        liot_trace(RC_TAG " init cancelled after audio gen_ok=%u\n",
                   (unsigned)(s_claim_gen == gen));
        (void)Liot_AudioDeInit();
        return;
    }
#if RC_OPUS_EN
    if (!rc_opus_alloc()) {
        rc_set_error(RC_ERR_ALLOC);
        (void)record_card_core_apply(&s_core, RC_EV_INIT_FAIL);
        rc_set_state(RC_STATE_ERROR);
        if (s_claim_gen == gen) {
            app_owner_release(APP_OWNER_CODEC, RC_OWNER_ID);
            s_owned = false;
        }
        return;
    }
    if (rc_init_cancelled(gen)) {
        liot_trace(RC_TAG " init cancelled after alloc gen_ok=%u\n",
                   (unsigned)(s_claim_gen == gen));
        rc_opus_free();
        (void)Liot_AudioDeInit();
        return;
    }
    s_core.has_data = liot_file_exist(RC_OPUS_FILE_FINAL) == 0;
    s_status.free_bytes = liot_internal_fs_free_size_get();
    liot_trace(RC_TAG " init data=%u exist=%d\n",
               (unsigned)s_core.has_data,
               liot_file_exist(RC_OPUS_FILE_FINAL));
#else
    s_core.has_data = s_pcm_bytes > 0u;
#endif
    s_status.has_data = s_core.has_data ? 1u : 0u;
    (void)record_card_core_apply(&s_core, RC_EV_INIT_OK);
    rc_set_state(RC_STATE_IDLE);
    liot_trace(RC_TAG " init ok opus=%u max=%u\n",
               (unsigned)s_status.opus, (unsigned)(s_status.max_ms / 1000u));
}

static void rc_worker_start(void)
{
    bool ok;
    bool leave;

    if (s_core.state != RC_STATE_IDLE) return;
    rc_clear_stop();
    s_status.last_error = RC_ERR_NONE;
    s_status.elapsed_ms = 0u;
    s_status.frames = 0u;
    (void)record_card_core_apply(&s_core, RC_EV_START);
    rc_set_state(RC_STATE_RECORDING);
    liot_trace(RC_TAG " rec begin opus=%u\n", (unsigned)s_status.opus);
#if RC_OPUS_EN
    ok = rc_opus_record();
#else
    ok = rc_pcm_record();
#endif
    if (!ok) {
        (void)record_card_core_apply(&s_core, RC_EV_FAIL);
        rc_set_state(RC_STATE_ERROR);
        rc_clear_stop();
        liot_trace(RC_TAG " fail where=record code=%u\n",
                   (unsigned)s_status.last_error);
        return;
    }
    leave = (s_stop_kind == 2u);
    rc_clear_stop();
    if (!s_core.has_data) {
        (void)record_card_core_apply(&s_core, RC_EV_RECORD_DONE);
        rc_set_state(RC_STATE_IDLE);
        return;
    }
    (void)record_card_core_apply(&s_core, RC_EV_RECORD_DONE);
    rc_set_state(RC_STATE_PLAYING);
    if (leave) {
        (void)record_card_core_apply(&s_core, RC_EV_STOP);
        rc_set_state(RC_STATE_IDLE);
        return;
    }
    liot_trace(RC_TAG " play begin frames=%u ms=%u\n",
               (unsigned)s_status.frames, (unsigned)s_status.total_ms);
    if (!rc_play()) {
        liot_trace(RC_TAG " play fail worker=%u\n",
                   (unsigned)s_status.last_error);
        (void)record_card_core_apply(&s_core, RC_EV_FAIL);
        rc_set_state(RC_STATE_ERROR);
        rc_clear_stop();
        return;
    }
    rc_clear_stop();
    (void)record_card_core_apply(&s_core, RC_EV_PLAY_DONE);
    rc_set_state(RC_STATE_IDLE);
    liot_trace(RC_TAG " play done\n");
}

static void rc_worker_replay(void)
{
    if (s_core.state != RC_STATE_IDLE || !s_core.has_data) {
        liot_trace(RC_TAG " replay skip state=%u data=%u\n",
                   (unsigned)s_core.state, (unsigned)s_core.has_data);
        return;
    }
    rc_clear_stop();
    s_status.last_error = RC_ERR_NONE;
    s_status.elapsed_ms = 0u;
    (void)record_card_core_apply(&s_core, RC_EV_REPLAY);
    rc_set_state(RC_STATE_PLAYING);
    liot_trace(RC_TAG " replay begin\n");
    if (!rc_play()) {
        liot_trace(RC_TAG " play fail replay=%u\n",
                   (unsigned)s_status.last_error);
        (void)record_card_core_apply(&s_core, RC_EV_FAIL);
        rc_set_state(RC_STATE_ERROR);
        rc_clear_stop();
        return;
    }
    rc_clear_stop();
    (void)record_card_core_apply(&s_core, RC_EV_PLAY_DONE);
    rc_set_state(RC_STATE_IDLE);
    liot_trace(RC_TAG " replay done\n");
}

static void rc_worker_delete(void)
{
    if (s_core.state != RC_STATE_IDLE) return;
#if RC_OPUS_EN
    (void)liot_remove(RC_OPUS_FILE_FINAL);
    (void)liot_remove(RC_OPUS_FILE_TMP);
    s_core.has_data = false;
    s_status.free_bytes = liot_internal_fs_free_size_get();
#else
    if (s_pcm_buf != NULL) {
        liot_rtos_free(s_pcm_buf);
        s_pcm_buf = NULL;
    }
    s_pcm_bytes = 0u;
    s_core.has_data = false;
#endif
    (void)record_card_core_apply(&s_core, RC_EV_DELETE);
    s_status.has_data = 0u;
    s_status.total_ms = 0u;
    s_status.elapsed_ms = 0u;
    s_status.frames = 0u;
    liot_trace(RC_TAG " delete done\n");
}

static void rc_worker_leave(uint32_t gen)
{
    bool owned = (s_claim_gen == gen) && s_owned;

    if (s_claim_gen != gen) {
        liot_trace(RC_TAG " leave ignored stale\n");
        return;
    }
    if (!owned) {
        rc_clear_stop();
        s_status.state = RC_STATE_INIT;
        return;
    }
    if (s_status.state == RC_STATE_RECORDING ||
        s_status.state == RC_STATE_PLAYING) {
        (void)Liot_AudioStop();
    }
    /* The driver is opened per page visit; a second Liot_AudioInit without
     * a matching DeInit returned OPEN on hardware (2026-12-15, COM10). */
    (void)Liot_AudioDeInit();
#if RC_OPUS_EN
    rc_opus_free();
    (void)liot_remove(RC_OPUS_FILE_TMP);
    s_core.has_data = liot_file_exist(RC_OPUS_FILE_FINAL) == 0;
#else
    if (s_pcm_buf != NULL) {
        liot_rtos_free(s_pcm_buf);
        s_pcm_buf = NULL;
    }
    s_pcm_bytes = 0u;
    s_core.has_data = false;
#endif
    rc_clear_stop();
    app_owner_release(APP_OWNER_CODEC, RC_OWNER_ID);
    s_owned = false;
    s_status.state = RC_STATE_INIT;
    s_status.has_data = s_core.has_data ? 1u : 0u;
    s_status.elapsed_ms = 0u;
    s_status.frames = 0u;
    liot_trace(RC_TAG " leave done gen_ok=%u\n", (unsigned)(s_claim_gen == gen));
}

static void rc_worker(void *argument)
{
    rc_cmd_t cmd;

    (void)argument;
    for (;;) {
        if (liot_rtos_queue_wait(s_queue, (uint8_t *)&cmd, sizeof(cmd),
                                 LIOT_WAIT_FOREVER) != LIOT_OSI_SUCCESS) {
            continue;
        }
        switch ((rc_cmd_id_t)cmd.id) {
        case RC_CMD_INIT:
            rc_worker_init(cmd.gen);
            break;
        case RC_CMD_START:
            rc_worker_start();
            break;
        case RC_CMD_REPLAY:
            rc_worker_replay();
            break;
        case RC_CMD_DELETE:
            rc_worker_delete();
            break;
        case RC_CMD_LEAVE:
            rc_worker_leave(cmd.gen);
            break;
        default:
            break;
        }
    }
}
