/**
 * @file record_card_core.h
 * @brief Pure state machine and on-file format helpers for the record card app.
 *
 * Nothing here touches liot_* or LVGL, so every boundary can be checked on the
 * host. The hardware worker owns the real transitions; this module only decides
 * which transitions are legal and how the file header/footer are encoded.
 */
#ifndef RECORD_CARD_CORE_H
#define RECORD_CARD_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RC_SAMPLE_RATE_HZ           (16000u)
#define RC_CHANNELS                 (1u)
#define RC_BYTES_PER_SAMPLE         (2u)
#define RC_PCM_BYTES_PER_SECOND     (RC_SAMPLE_RATE_HZ * RC_CHANNELS * RC_BYTES_PER_SAMPLE)
#define RC_PCM_MAX_SECONDS          (10u)
#define RC_PCM_MAX_BYTES            (RC_PCM_BYTES_PER_SECOND * RC_PCM_MAX_SECONDS)

#define RC_OPUS_FRAME_MS            (20u)
#define RC_OPUS_FRAME_SAMPLES       (RC_SAMPLE_RATE_HZ * RC_OPUS_FRAME_MS / 1000u)
#define RC_OPUS_FRAME_BYTES_MAX     (1275u)
#define RC_OPUS_BYTES_PER_SECOND    (2100u) /* 16 kbps payload + 2 B length per 20 ms */
#define RC_OPUS_RESERVE_BYTES       (96u * 1024u)
#define RC_OPUS_MAX_SECONDS_HARD    (300u)

#define RC_FILE_HEADER_BYTES        (20u)
#define RC_FILE_FOOTER_BYTES        (20u)
#define RC_FILE_VERSION             (1u)
#define RC_FILE_CODEC_OPUS          (1u)

typedef enum {
    RC_STATE_INIT = 0,
    RC_STATE_IDLE,
    RC_STATE_RECORDING,
    RC_STATE_FINALIZING,
    RC_STATE_PLAYING,
    RC_STATE_ERROR
} record_card_state_t;

typedef enum {
    RC_EV_INIT_OK = 0,
    RC_EV_INIT_FAIL,
    RC_EV_START,
    RC_EV_STOP,
    RC_EV_RECORD_DONE,
    RC_EV_PLAY_DONE,
    RC_EV_REPLAY,
    RC_EV_DELETE,
    RC_EV_FAIL,
    RC_EV_RESET
} record_card_event_t;

typedef enum {
    RC_END_USER = 0,
    RC_END_LIMIT,
    RC_END_SPACE,
    RC_END_FAIL
} record_card_end_reason_t;

typedef struct {
    record_card_state_t state;
    bool has_data;
    uint32_t fail_code;
} record_card_core_t;

typedef struct {
    uint8_t version;
    uint8_t codec;
    uint16_t frame_ms;
    uint32_t sample_rate;
    uint8_t channels;
    uint16_t bitrate;
    uint16_t max_seconds;
} record_card_file_header_t;

typedef struct {
    uint32_t frames;
    uint32_t samples;
    uint8_t end_reason;
    uint32_t crc32;
} record_card_file_footer_t;

void record_card_core_init(record_card_core_t *core);

/** Apply one event. Returns true when the state changed. */
bool record_card_core_apply(record_card_core_t *core, record_card_event_t event);

const char *record_card_state_name(record_card_state_t state);

/** Bytes of 16 kHz mono 16-bit PCM for a clamped second count (1..10). */
uint32_t record_card_pcm_target_bytes(uint32_t seconds);

/**
 * Longest Opus recording that fits in the free filesystem space while keeping
 * the reserve. Returns 0 when not even one second fits; clamps to max_seconds
 * and the 300 s (5 minute) hard limit.
 */
uint32_t record_card_opus_seconds_from_free(int32_t free_bytes, uint32_t reserve_bytes,
                                            uint32_t max_seconds);

/** Format milliseconds as MM:SS into buf; safe for small buffers. */
void record_card_format_ms(char *buf, size_t buf_len, uint32_t ms);

/**
 * Clamp playback elapsed time computed from two monotonic 32-bit ticks.
 * Unsigned subtraction handles tick wrap; total_ms == 0 returns 0.
 */
uint32_t record_card_clamp_elapsed_ms(uint32_t started_tick,
                                      uint32_t now_tick,
                                      uint32_t total_ms);

void record_card_header_encode(uint8_t out[RC_FILE_HEADER_BYTES],
                               const record_card_file_header_t *header);
bool record_card_header_decode(const uint8_t in[RC_FILE_HEADER_BYTES],
                               record_card_file_header_t *header);
void record_card_footer_encode(uint8_t out[RC_FILE_FOOTER_BYTES],
                               const record_card_file_footer_t *footer);
bool record_card_footer_decode(const uint8_t in[RC_FILE_FOOTER_BYTES],
                               record_card_file_footer_t *footer);

uint32_t record_card_crc32_begin(void);
uint32_t record_card_crc32_update(uint32_t crc, const uint8_t *data, size_t len);
uint32_t record_card_crc32_end(uint32_t crc);

#ifdef __cplusplus
}
#endif

#endif /* RECORD_CARD_CORE_H */
