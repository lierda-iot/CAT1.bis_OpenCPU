/*
 * demo_audio_meter_core.h - the meter's arithmetic, with no display and no SDK.
 *
 * Product source: docs/internal/reference/meter-ui-and-binary-screenshot-y2lin.md (the
 * "volume sentry" meter page). Four of its lessons are arithmetic rather than
 * drawing, so they live here where a host test can pin them down:
 *
 *   1. Asymmetric EMA. A reading sampled every ~80 ms jitters; the number, the
 *      bar and the zone colour all follow it and become unreadable. Fast attack
 *      (~130 ms) makes a real rise visible at once, slow release (~0.5 s) lets
 *      a falling reading settle instead of twitching down. Q8 fixed point, and
 *      the first sample passes straight through so the page is not blank while
 *      the filter warms up.
 *   2. Raw values stay raw. Peak, mean and the alarm zone are decisions, and a
 *      decision must never lag reality: they read the raw sample, not the
 *      smoothed one. Resetting a session keeps the smoother (otherwise every
 *      reset flashes a zero).
 *   3. A number whose digit count can change needs a fixed-width box. This file
 *      formats it, so the page only has to right-align the result.
 *   4. An animation is anchored where its object was created, never where it is
 *      now. bob_y() takes the creation-time base every call, so repeating it
 *      cannot walk the object up the screen.
 *
 * Units: deci-decibel ("dd"), 0.1 dB. Range 0..1200, i.e. 0.0..120.0 dB.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */
#ifndef DEMO_AUDIO_METER_CORE_H
#define DEMO_AUDIO_METER_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Scale of the reading, in tenths of a decibel. */
#define DEMO_AUDIO_METER_MIN_DD         (0)
#define DEMO_AUDIO_METER_MAX_DD         (1200)

/* Sampling and filter constants, measured on the reference page. The values are
 * defaults; a page may override them in its config struct but not per sample,
 * because a filter that changes its own time constant is not a filter. */
#define DEMO_AUDIO_METER_SAMPLE_MS      (80u)
#define DEMO_AUDIO_METER_ATTACK_MS      (130u)
#define DEMO_AUDIO_METER_RELEASE_MS     (500u)

/* Zone boundaries in dd. Quiet below 45.0 dB, loud from 75.0 dB. */
#define DEMO_AUDIO_METER_ZONE_QUIET_DD  (450)
#define DEMO_AUDIO_METER_ZONE_LOUD_DD   (750)

/* Fixed width of the formatted reading: "  42.7" .. " 120.0". */
#define DEMO_AUDIO_METER_TEXT_W         (6u)

/* The display scale is "dB SPL-ish": full-scale digital silence sits at
 * DEMO_AUDIO_METER_DBFS_FLOOR_Q8, and the page adds an offset so a quiet room
 * reads about 30 and a shout about 90. It is a relative number, not a
 * calibrated SPL reading - the board has no calibrated microphone. */
/* Full scale maps to 100.0 dB and the -60 dBFS floor to 40.0 dB, so the scale a
 * user sees runs 40..100 - a quiet room at the bottom, a shout near the top. */
#define DEMO_AUDIO_METER_DBFS_FLOOR_Q8  (-60 * 256)
#define DEMO_AUDIO_METER_DB_OFFSET_DD   (1000)
#define DEMO_AUDIO_METER_PCM_FULL_SCALE (32767)

/* Root mean square of a signed 16-bit PCM block, 0..32767. The measurement
 * itself: everything above is presentation. A block of zeros is silence. */
uint32_t demo_audio_meter_rms(const int16_t *pcm, size_t samples);

/* dBFS of an RMS value, in Q8 (256 = 1 dB), 0 dBFS == full scale. A zero RMS is
 * silence, so it reports the floor, not 0 dBFS: getting that backwards makes a
 * quiet room the loudest thing on the scale. */
int32_t demo_audio_meter_dbfs_q8(uint32_t rms);

/* One block of PCM to one display reading in dd: RMS, dBFS, then the offset
 * that puts a quiet room in the thirties. Clamped to the scale. */
int32_t demo_audio_meter_db_from_pcm(const int16_t *pcm, size_t samples);

/* Zone of a reading, as the badge colour selector. */
typedef enum {
    DEMO_AUDIO_METER_ZONE_QUIET = 0,
    DEMO_AUDIO_METER_ZONE_NORMAL = 1,
    DEMO_AUDIO_METER_ZONE_LOUD = 2
} demo_audio_meter_zone_t;

typedef struct {
    uint32_t attack_ms;
    uint32_t release_ms;
} demo_audio_meter_cfg_t;

typedef struct {
    demo_audio_meter_cfg_t cfg;
    /* Q8 weights derived from cfg and the sample period; 0..256. */
    int32_t attack_q8;
    int32_t release_q8;
    int32_t smooth_dd;
    /* Statistics always come from the raw samples. */
    int32_t raw_dd;
    int32_t peak_dd;
    int64_t sum_dd;
    uint32_t count;
    bool primed;
} demo_audio_meter_model_t;

/* The filter weight for a sample period: alpha = dt / (dt + tau), in Q8.
 * Exported because the page's log line and the tests both quote it. */
int32_t demo_audio_meter_alpha_q8(uint32_t dt_ms, uint32_t tau_ms);

/* Install the cfg (NULL restores the defaults) and reset everything. */
void demo_audio_meter_init(demo_audio_meter_model_t *model,
                           const demo_audio_meter_cfg_t *cfg);

/* Feed one raw sample; returns the smoothed value the page should draw.
 * The sample is clamped to the range first, so a misbehaving sensor cannot
 * drag the needle or poison the statistics. */
int32_t demo_audio_meter_feed(demo_audio_meter_model_t *model, int32_t raw_dd);

/* Start a new session: peak and mean restart, the smoother does not. */
void demo_audio_meter_reset_stats(demo_audio_meter_model_t *model);

/* Mean of the raw samples in this session, 0 when there are none. */
int32_t demo_audio_meter_average_dd(const demo_audio_meter_model_t *model);

/* Zone of the *smoothed* reading: this one is for the eye, so it follows the
 * needle. (The alarm state machine is a different decision and reads raw.) */
demo_audio_meter_zone_t demo_audio_meter_zone(int32_t dd);

/* Fixed-width rendering of a reading, right-aligned with leading spaces:
 * "  42.7", " 100.3". Returns the number of characters written (always
 * DEMO_AUDIO_METER_TEXT_W) or 0 when the arguments cannot work; on 0 the
 * buffer is left empty. */
size_t demo_audio_meter_format(int32_t dd, char *buf, size_t cap);

/* Vertical offset of a bobbing object at elapsed_ms, in pixels, within
 * [-amplitude, +amplitude]. Pure: same arguments, same answer, whatever
 * happened before. period_ms 0 is treated as 1 ms. */
int32_t demo_audio_meter_bob_offset(uint32_t elapsed_ms, int32_t amplitude_px,
                                    uint32_t period_ms);

/* Where to put the object: base_y (recorded when it was created) plus the
 * offset. Deliberately takes base_y as an argument rather than reading the
 * current position - that read-then-write loop is what walks a mascot off the
 * top of the screen. */
int32_t demo_audio_meter_bob_y(uint32_t elapsed_ms, int32_t base_y,
                               int32_t amplitude_px, uint32_t period_ms);

/* Layers of a modal popup. The shadow and the body are two sibling objects, so
 * hiding "the popup" by hiding the body leaves the shadow on screen as a stray
 * coloured block; this pair of helpers exists so a page cannot do that. */
#define DEMO_AUDIO_METER_LAYER_SHADOW   (1u << 0)
#define DEMO_AUDIO_METER_LAYER_BODY     (1u << 1)
#define DEMO_AUDIO_METER_LAYER_BADGE    (1u << 2)
#define DEMO_AUDIO_METER_LAYER_POPUP \
    (DEMO_AUDIO_METER_LAYER_SHADOW | DEMO_AUDIO_METER_LAYER_BODY)

/* The visibility mask to apply for "popup shown" / "popup hidden". */
uint32_t demo_audio_meter_popup_layers(bool visible);

/* True when the mask shows both popup layers or neither. A page calls this
 * before trusting its own state, and a host test calls it on every mask. */
bool demo_audio_meter_popup_consistent(uint32_t layers);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_AUDIO_METER_CORE_H */
