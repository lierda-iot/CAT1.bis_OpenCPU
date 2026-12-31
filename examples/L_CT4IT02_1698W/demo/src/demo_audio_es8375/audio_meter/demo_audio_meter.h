/*
 * demo_audio_meter.h - the reading the meter page draws.
 *
 * The page never measures anything itself: a sampler task measures, smooths and
 * publishes one snapshot, and the page reads that snapshot at its own refresh
 * rate (the same split demo_battery uses). Two reasons: the measurement must run
 * whether or not a frame is being drawn, and everything on the measuring side
 * has to be host-testable without a display.
 *
 * Where the number comes from - and why it is not just "the volume":
 *
 *   audio   the ES8375 microphone, through Liot_AudioRecord(). This is a real
 *           measurement: 16 kHz signed PCM, reduced to RMS, converted to dBFS
 *           and offset onto the page's 0..120 dB scale.
 *   sweep   a deterministic sweep, used when the codec cannot be opened or the
 *           recorder keeps failing. It exists so the page can still be judged
 *           on the glass - and so a failure to measure is visible as a log line
 *           (`source=sweep`) instead of a plausible-looking number.
 *
 * The board has no calibrated SPL sensor, so the reading is relative: a quiet
 * room lands in the thirties, a shout in the nineties. It is not a sound level
 * meter you could take to a calibration lab, and the page says so.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */
#ifndef DEMO_AUDIO_METER_H
#define DEMO_AUDIO_METER_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DEMO_AUDIO_METER_LOG_PREFIX     "[meter]"

/* Where the reading came from, for the log line and the page's hint. */
typedef enum {
    DEMO_AUDIO_METER_SRC_NONE = 0,
    DEMO_AUDIO_METER_SRC_AUDIO = 1,
    DEMO_AUDIO_METER_SRC_SWEEP = 2
} demo_audio_meter_source_t;

typedef struct {
    int32_t smooth_dd;      /* the needle */
    int32_t raw_dd;         /* last raw sample */
    int32_t peak_dd;        /* peak of this session, from raw samples */
    int32_t average_dd;     /* mean of this session, from raw samples */
    uint8_t zone;           /* demo_audio_meter_zone_t of the needle */
    uint8_t source;         /* demo_audio_meter_source_t */
    uint32_t samples;       /* readings taken since start */
    bool running;
} demo_audio_meter_status_t;

/* Start the sampler task. Safe to call twice; the second call is a no-op and
 * returns true. False only when the task cannot be created. */
bool demo_audio_meter_start(void);

/* Copy the latest snapshot. False when nothing has been measured yet. */
bool demo_audio_meter_get(demo_audio_meter_status_t *out);

/* Restart peak and mean but keep the needle where it is: a reset must not flash
 * a zero on the glass. Consumed by the sampler task, so it is safe to call from
 * the page thread. */
void demo_audio_meter_session_reset(void);

/* Human-readable source name for the log line ("audio" / "sweep" / "none"). */
const char *demo_audio_meter_source_name(uint8_t source);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_AUDIO_METER_H */
