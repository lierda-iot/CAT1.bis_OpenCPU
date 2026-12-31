#ifndef MP3_CORE_H
#define MP3_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/*
 * Pure MP3 frame/state logic shared with demo_mp3.c.
 * No liot/lvgl dependency: host-testable as-is.
 */

typedef struct {
    const char *title;
    const uint8_t *mp3_start;
    const uint8_t *mp3_end;
    const uint8_t *cover_start;
    const uint8_t *cover_end;
} mp3_track_t;

typedef enum {
    MP3_STATE_STOPPED = 0,
    MP3_STATE_PLAYING,
    MP3_STATE_PAUSED,
    MP3_STATE_LOADING,
    MP3_STATE_ERROR,
} mp3_state_t;

#include "audio_volume.h"

#define MP3_USER_VOLUME_MAX APP_AUDIO_VOLUME_MAX
#define MP3_HW_VOLUME_MAX APP_AUDIO_VOLUME_HW_MAX
/* Shared system default (70/100 -> 49/70 hardware); see audio_volume.h. */
#define MP3_USER_VOLUME_DEFAULT APP_AUDIO_VOLUME_DEFAULT

/* Map a user volume (0..100) onto the safe hardware range; -1 if invalid. */
int mp3_hw_volume_from_user(int user_volume);

uint32_t mp3_seed_size(const uint8_t *start, const uint8_t *end);
uint32_t mp3_frame_offset(const mp3_track_t *track);
uint32_t mp3_sample_rate(uint32_t version, uint32_t idx);
uint32_t mp3_bitrate(uint32_t version, uint32_t layer, uint32_t idx);
uint32_t mp3_estimate_duration_ms(const mp3_track_t *track, uint32_t base);
uint32_t mp3_core_current_ms(mp3_state_t state, bool play_finished,
                             uint32_t duration_ms, uint32_t pause_started_ms,
                             uint32_t started_tick, uint32_t paused_total_ms,
                             uint32_t now_ms);
void mp3_format_time(char *buf, size_t len, uint32_t ms);
const char *mp3_state_name(mp3_state_t s);

#endif /* MP3_CORE_H */
