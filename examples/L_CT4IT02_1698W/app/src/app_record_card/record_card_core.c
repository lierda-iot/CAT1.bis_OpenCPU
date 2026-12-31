/**
 * @file record_card_core.c
 * @brief Pure logic for the record card app (state machine, format, capacity).
 */
#include "record_card_core.h"

#include <stdio.h>
#include <string.h>

#define RC_MAGIC_HEADER 'R', 'C', 'D', '1'
#define RC_MAGIC_FOOTER 'R', 'C', 'E', '1'

static const uint8_t s_header_magic[4] = { RC_MAGIC_HEADER };
static const uint8_t s_footer_magic[4] = { RC_MAGIC_FOOTER };

static void put_u16(uint8_t *out, uint16_t value)
{
    out[0] = (uint8_t)(value & 0xFFu);
    out[1] = (uint8_t)((value >> 8) & 0xFFu);
}

static void put_u32(uint8_t *out, uint32_t value)
{
    out[0] = (uint8_t)(value & 0xFFu);
    out[1] = (uint8_t)((value >> 8) & 0xFFu);
    out[2] = (uint8_t)((value >> 16) & 0xFFu);
    out[3] = (uint8_t)((value >> 24) & 0xFFu);
}

static uint16_t get_u16(const uint8_t *in)
{
    return (uint16_t)((uint16_t)in[0] | ((uint16_t)in[1] << 8));
}

static uint32_t get_u32(const uint8_t *in)
{
    return (uint32_t)in[0] | ((uint32_t)in[1] << 8) |
           ((uint32_t)in[2] << 16) | ((uint32_t)in[3] << 24);
}

void record_card_core_init(record_card_core_t *core)
{
    if (core == NULL) return;
    core->state = RC_STATE_INIT;
    core->has_data = false;
    core->fail_code = 0u;
}

bool record_card_core_apply(record_card_core_t *core, record_card_event_t event)
{
    record_card_state_t next;

    if (core == NULL) return false;
    next = core->state;

    switch (core->state) {
    case RC_STATE_INIT:
        if (event == RC_EV_INIT_OK) next = RC_STATE_IDLE;
        else if (event == RC_EV_INIT_FAIL) next = RC_STATE_ERROR;
        break;
    case RC_STATE_IDLE:
        if (event == RC_EV_START) next = RC_STATE_RECORDING;
        else if (event == RC_EV_REPLAY && core->has_data) next = RC_STATE_PLAYING;
        else if (event == RC_EV_DELETE) core->has_data = false;
        else if (event == RC_EV_INIT_OK) next = RC_STATE_IDLE;
        break;
    case RC_STATE_RECORDING:
        if (event == RC_EV_STOP) next = RC_STATE_FINALIZING;
        else if (event == RC_EV_FAIL) next = RC_STATE_ERROR;
        break;
    case RC_STATE_FINALIZING:
        if (event == RC_EV_RECORD_DONE) next = core->has_data ? RC_STATE_PLAYING : RC_STATE_IDLE;
        else if (event == RC_EV_FAIL) next = RC_STATE_ERROR;
        break;
    case RC_STATE_PLAYING:
        if (event == RC_EV_PLAY_DONE || event == RC_EV_STOP) next = RC_STATE_IDLE;
        else if (event == RC_EV_FAIL) next = RC_STATE_ERROR;
        break;
    case RC_STATE_ERROR:
        if (event == RC_EV_RESET) next = RC_STATE_IDLE;
        break;
    default:
        break;
    }

    if (next != core->state) {
        core->state = next;
        return true;
    }
    return false;
}

const char *record_card_state_name(record_card_state_t state)
{
    switch (state) {
    case RC_STATE_INIT:       return "INIT";
    case RC_STATE_IDLE:       return "IDLE";
    case RC_STATE_RECORDING:  return "RECORDING";
    case RC_STATE_FINALIZING: return "FINALIZING";
    case RC_STATE_PLAYING:    return "PLAYING";
    case RC_STATE_ERROR:      return "ERROR";
    default:                  return "?";
    }
}

uint32_t record_card_pcm_target_bytes(uint32_t seconds)
{
    if (seconds < 1u) seconds = 1u;
    if (seconds > RC_PCM_MAX_SECONDS) seconds = RC_PCM_MAX_SECONDS;
    return seconds * RC_PCM_BYTES_PER_SECOND;
}

uint32_t record_card_opus_seconds_from_free(int32_t free_bytes, uint32_t reserve_bytes,
                                            uint32_t max_seconds)
{
    uint32_t usable;
    uint32_t seconds;

    if (max_seconds > RC_OPUS_MAX_SECONDS_HARD) max_seconds = RC_OPUS_MAX_SECONDS_HARD;
    if (free_bytes <= 0) return 0u;
    if ((uint32_t)free_bytes <= reserve_bytes) return 0u;
    usable = (uint32_t)free_bytes - reserve_bytes;
    seconds = usable / RC_OPUS_BYTES_PER_SECOND;
    if (seconds > max_seconds) seconds = max_seconds;
    return seconds;
}

void record_card_format_ms(char *buf, size_t buf_len, uint32_t ms)
{
    uint32_t total_seconds;
    uint32_t minutes;
    uint32_t seconds;

    if (buf == NULL || buf_len == 0u) return;
    total_seconds = ms / 1000u;
    minutes = total_seconds / 60u;
    seconds = total_seconds % 60u;
    if (minutes > 99u) minutes = 99u;
    (void)snprintf(buf, buf_len, "%02lu:%02lu",
                   (unsigned long)minutes, (unsigned long)seconds);
}

uint32_t record_card_clamp_elapsed_ms(uint32_t started_tick,
                                      uint32_t now_tick,
                                      uint32_t total_ms)
{
    uint32_t elapsed;

    if (total_ms == 0u) return 0u;
    elapsed = now_tick - started_tick;
    return (elapsed > total_ms) ? total_ms : elapsed;
}

void record_card_header_encode(uint8_t out[RC_FILE_HEADER_BYTES],
                               const record_card_file_header_t *header)
{
    if (out == NULL || header == NULL) return;
    memset(out, 0, RC_FILE_HEADER_BYTES);
    memcpy(out, s_header_magic, 4u);
    out[4] = header->version;
    out[5] = header->codec;
    put_u16(out + 6, header->frame_ms);
    put_u32(out + 8, header->sample_rate);
    out[12] = header->channels;
    put_u16(out + 16, header->bitrate);
    put_u16(out + 18, header->max_seconds);
}

bool record_card_header_decode(const uint8_t in[RC_FILE_HEADER_BYTES],
                               record_card_file_header_t *header)
{
    if (in == NULL || header == NULL) return false;
    if (memcmp(in, s_header_magic, 4u) != 0) return false;
    if (in[4] != RC_FILE_VERSION) return false;
    if (in[5] != RC_FILE_CODEC_OPUS) return false;
    if (get_u16(in + 6) != RC_OPUS_FRAME_MS) return false;
    if (get_u32(in + 8) != RC_SAMPLE_RATE_HZ) return false;
    if (in[12] != RC_CHANNELS) return false;
    header->version = in[4];
    header->codec = in[5];
    header->frame_ms = get_u16(in + 6);
    header->sample_rate = get_u32(in + 8);
    header->channels = in[12];
    header->bitrate = get_u16(in + 16);
    header->max_seconds = get_u16(in + 18);
    if (header->bitrate == 0u) return false;
    return true;
}

void record_card_footer_encode(uint8_t out[RC_FILE_FOOTER_BYTES],
                               const record_card_file_footer_t *footer)
{
    if (out == NULL || footer == NULL) return;
    memset(out, 0, RC_FILE_FOOTER_BYTES);
    memcpy(out, s_footer_magic, 4u);
    put_u32(out + 4, footer->frames);
    put_u32(out + 8, footer->samples);
    out[12] = footer->end_reason;
    put_u32(out + 16, footer->crc32);
}

bool record_card_footer_decode(const uint8_t in[RC_FILE_FOOTER_BYTES],
                               record_card_file_footer_t *footer)
{
    if (in == NULL || footer == NULL) return false;
    if (memcmp(in, s_footer_magic, 4u) != 0) return false;
    footer->frames = get_u32(in + 4);
    footer->samples = get_u32(in + 8);
    footer->end_reason = in[12];
    footer->crc32 = get_u32(in + 16);
    if (footer->frames > (UINT32_MAX / RC_OPUS_FRAME_SAMPLES)) return false;
    if (footer->samples != footer->frames * RC_OPUS_FRAME_SAMPLES) return false;
    if (footer->end_reason > (uint8_t)RC_END_FAIL) return false;
    return true;
}

uint32_t record_card_crc32_begin(void)
{
    return 0xFFFFFFFFu;
}

uint32_t record_card_crc32_update(uint32_t crc, const uint8_t *data, size_t len)
{
    size_t i;
    unsigned int bit;

    if (data == NULL) return crc;
    for (i = 0u; i < len; ++i) {
        crc ^= data[i];
        for (bit = 0u; bit < 8u; ++bit) {
            crc = (crc & 1u) ? ((crc >> 1) ^ 0xEDB88320u) : (crc >> 1);
        }
    }
    return crc;
}

uint32_t record_card_crc32_end(uint32_t crc)
{
    return crc ^ 0xFFFFFFFFu;
}
