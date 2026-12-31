/*
 * pomodoro_core.h - pure logic seam for the Pomodoro page.
 *
 * The screen can only answer "is the number drawn", so everything that can be
 * decided without a panel lives here: which phase follows which, what a poll
 * does to the remaining time, when the fourth focus session earns the long
 * break, and how seconds become "25:00". No LVGL, no SDK, no clock: the caller
 * supplies the monotonic millisecond tick, which is what makes every boundary
 * reproducible in a host test.
 *
 * Time model: a running phase stores the ABSOLUTE deadline, and the remaining
 * time is always derived from it. A phase that is not running stores a
 * snapshot. Nothing is counted down tick by tick, so a late caller, a slow
 * panel flush or a missed poll cannot stretch a 25-minute phase: the deadline
 * was fixed when the user pressed start.
 *
 * The product decision encoded here: a finished phase stops at FINISHED and
 * waits for a start. It does not auto-run the next one, because a device that
 * starts counting down while nobody asked is a surprise, not a feature.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-15
 * @version 3.0
 */
#ifndef POMODORO_CORE_H
#define POMODORO_CORE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define POMODORO_FOCUS_MIN_DEFAULT         (25u)
#define POMODORO_SHORT_BREAK_MIN_DEFAULT   (5u)
#define POMODORO_LONG_BREAK_MIN_DEFAULT    (15u)
#define POMODORO_CYCLES_DEFAULT            (4u)
#define POMODORO_BRIGHTNESS_DEFAULT        (6u)

/* Bounds, not preferences: the formatter prints two digits of minutes and the
 * cycle dots are sold as "four pomodoros". A value outside these falls back to
 * the default instead of being silently clamped, so a malformed build switch
 * produces a visible, testable default rather than a 1-minute pomodoro. The
 * settings page steps values inside the same bounds. */
#define POMODORO_MIN_MINUTES               (1u)
#define POMODORO_MAX_MINUTES               (60u)
#define POMODORO_MIN_CYCLES                (1u)
#define POMODORO_MAX_CYCLES                (10u)
#define POMODORO_MIN_BRIGHTNESS            (1u)
#define POMODORO_MAX_BRIGHTNESS            (6u)

#define POMODORO_MINUTES_TO_MS             (60000u)
#define POMODORO_MS_TO_SEC                 (1000u)

/* One phase is at most 99 minutes, so the distance between the current tick and
 * a deadline never exceeds 2^31 ms. That is what makes the signed-difference
 * comparison below safe across a 32-bit tick rollover. */
#define POMODORO_MAX_PHASE_MS \
    (POMODORO_MAX_MINUTES * POMODORO_MINUTES_TO_MS)

#define POMODORO_MMSS_CHARS                (5u)   /* "99:59" */
#define POMODORO_MMSS_BUF                  (POMODORO_MMSS_CHARS + 1u)

/* On-flash record: see pomodoro_record_pack() for the field layout. */
#define POMODORO_RECORD_BYTES              (16u)
#define POMODORO_RECORD_VERSION            (1u)
#define POMODORO_RECORD_MAGIC0             ('P')
#define POMODORO_RECORD_MAGIC1             ('M')

typedef enum {
    POMODORO_PHASE_FOCUS = 0,
    POMODORO_PHASE_SHORT_BREAK = 1,
    POMODORO_PHASE_LONG_BREAK = 2
} pomodoro_phase_t;

typedef enum {
    POMODORO_READY = 0,     /* full phase time, waiting for start */
    POMODORO_RUNNING = 1,
    POMODORO_PAUSED = 2,
    POMODORO_FINISHED = 3   /* reached 00:00, waiting for the next start */
} pomodoro_run_t;

/* One field of the config, for the settings page stepper. */
typedef enum {
    POMODORO_FIELD_FOCUS = 0,
    POMODORO_FIELD_SHORT_BREAK = 1,
    POMODORO_FIELD_LONG_BREAK = 2,
    POMODORO_FIELD_CYCLES = 3,
    POMODORO_FIELD_BRIGHTNESS = 4
} pomodoro_field_t;

typedef struct {
    unsigned focus_min;
    unsigned short_break_min;
    unsigned long_break_min;
    unsigned cycles;    /* focus sessions before the long break, 1..10 */
    unsigned brightness; /* backlight step, 1..6 (6 = 85 %) */
} pomodoro_config_t;

typedef struct {
    pomodoro_config_t config;
    pomodoro_phase_t phase;
    pomodoro_run_t run;
    uint32_t total_ms;          /* full length of the current phase */
    uint32_t deadline_ms;       /* absolute, meaningful only while RUNNING */
    uint32_t remain_ms;         /* snapshot for READY / PAUSED / FINISHED */
    uint32_t completed;         /* focus sessions finished since init */
} pomodoro_state_t;

/* Fill config with 25 / 5 / 15 / 4 and brightness 6. Safe on NULL. */
void pomodoro_config_defaults(pomodoro_config_t *config);

/* Init the state to focus round 1, READY, full 25:00. Safe on NULL. */
void pomodoro_init(pomodoro_state_t *state);

/* Init with an explicit config. Each out-of-range field falls back to its
 * default independently, so one bad field cannot poison the others. */
void pomodoro_init_with_config(pomodoro_state_t *state,
                                    const pomodoro_config_t *config);

/* Replace the config after it has been clamped field by field. READY re-lays
 * the current phase at the new length; RUNNING/PAUSED/FINISHED keep the
 * interval that is already on screen and only the phases after it change.
 * Returns true when at least one field changed. */
bool pomodoro_set_config(pomodoro_state_t *state,
                         const pomodoro_config_t *config);

/* Step one field by `direction` and clamp it into its range. This is the
 * settings page's arithmetic, kept here so the host can prove the bounds and
 * the page cannot grow a second copy of them. Returns true when the value
 * changed. */
bool pomodoro_config_step(pomodoro_config_t *config,
                          pomodoro_field_t field, int direction);

/* Backlight percentage for a brightness step, 35..85. Out-of-range steps clamp
 * to the nearest end. */
unsigned pomodoro_brightness_percent(unsigned level);

/* Idle-dim percentage derived from a brightness step, at least 10. */
unsigned pomodoro_dim_percent(unsigned level);

/* READY/PAUSED/FINISHED -> RUNNING. The deadline is `now_ms + remaining`, so the
 * phase always runs its full remaining length no matter when this is called.
 * FINISHED first installs the phase that follows. Returns true when it changed. */
bool pomodoro_start(pomodoro_state_t *state, uint32_t now_ms);

/* RUNNING -> PAUSED, remaining time kept as a snapshot. Returns true when it
 * changed. A paused phase is immune to how long the caller waits before the
 * next poll: the snapshot simply is not derived from the wall clock. */
bool pomodoro_pause(pomodoro_state_t *state, uint32_t now_ms);

/* One-shot key/tap: RUNNING -> PAUSED, FINISHED -> next phase RUNNING,
 * READY/PAUSED -> RUNNING. Returns true when the state changed. */
bool pomodoro_toggle(pomodoro_state_t *state, uint32_t now_ms);

/* Move the phase by `direction` (negative = previous), wrapping over the three
 * phases, and install it at full length in READY. Only allowed while READY or
 * FINISHED, so a running interval can never be discarded by a stray swipe.
 * `completed` is kept: choosing a phase is not a mistake to be punished by
 * losing the session count. Returns true when the phase moved. */
bool pomodoro_select(pomodoro_state_t *state, int direction);

/* Put the current phase back to full and stop it (READY). The session count is
 * kept: resetting the clock does not un-complete the pomodoros already done. */
void pomodoro_reset(pomodoro_state_t *state);

/* Settle the clock against `now_ms`. Returns true exactly once per real
 * completion: entering FINISHED makes every later call a no-op, so a caller
 * that polls late, twice, or a thousand times still records a single session. */
bool pomodoro_poll(pomodoro_state_t *state, uint32_t now_ms);

/* Remaining time in milliseconds: derived from the deadline while RUNNING, the
 * stored snapshot otherwise. Wrap-safe: the subtraction is evaluated as a
 * signed distance, which stays correct for any phase length we allow. */
uint32_t pomodoro_remaining_ms(const pomodoro_state_t *state,
                                    uint32_t now_ms);

/* Remaining time in whole seconds, rounded UP. Rounding down would show 24:59
 * in the first millisecond after start, which reads as a bug. */
unsigned pomodoro_remaining_sec(const pomodoro_state_t *state,
                                     uint32_t now_ms);

/* Elapsed part of the current phase in permille (0..1000), for the ring. */
unsigned pomodoro_elapsed_permille(const pomodoro_state_t *state,
                                        uint32_t now_ms);

/* True while RUNNING. */
bool pomodoro_is_running(const pomodoro_state_t *state);

/* The phase a FINISHED interval hands over to: FOCUS after either break, and
 * after a focus the break that the completed count has earned. Pure query: it
 * changes nothing, which is how the page can preview "what comes next". */
pomodoro_phase_t pomodoro_next_phase(const pomodoro_state_t *state);

/* Full length of `phase` under the state's config, in milliseconds. */
uint32_t pomodoro_phase_total_ms(const pomodoro_state_t *state,
                                      pomodoro_phase_t phase);

/* Filled dots in the current set, 0..cycles. Derived from the completed count
 * so that skipping a phase cannot inflate it and no second counter can drift.
 * The dots of the set that just closed (FINISHED or its break) stay filled; a
 * new set starts empty. */
unsigned pomodoro_set_progress(const pomodoro_state_t *state);

/* "FOCUS" / "SHORT BREAK" / "LONG BREAK"; never NULL. */
const char *pomodoro_phase_label(pomodoro_phase_t phase);

/* "READY" / "RUNNING" / "PAUSED" / "FINISHED"; never NULL. */
const char *pomodoro_run_label(pomodoro_run_t run);

/* "mm:ss" into buf. Returns the character count (5) on success. A NULL buffer,
 * a buffer smaller than 6 bytes, or an impossible value returns 0 and leaves
 * an empty string rather than a partial number. Values above 99:59 clamp. */
unsigned pomodoro_format_mmss(char *buf, unsigned int size,
                                   uint32_t seconds);

/* Serialise the state into POMODORO_RECORD_BYTES bytes: config, phase,
 * status hint, completed count, remaining seconds and a CRC16. `now_ms` is
 * needed because a running phase keeps its remaining time in the deadline, not
 * in the snapshot. A running phase is stored as PAUSED, because a device must
 * never resume counting on its own after a reboot. Returns the byte count, or 0
 * on bad arguments (too small a buffer, NULL state or buffer). */
unsigned pomodoro_record_pack(const pomodoro_state_t *state,
                                   uint32_t now_ms,
                                   uint8_t *buf, unsigned int size);

/* Restore a record written by record_pack. Returns false - and leaves `state`
 * untouched - when the buffer is too small, the magic/version is foreign, or
 * the CRC does not match. Out-of-range fields fall back per field, exactly as
 * init_with_config() does, so one corrupt byte cannot produce a 1-minute
 * pomodoro. FINISHED is only restored when the stored remaining time is zero. */
bool pomodoro_record_unpack(pomodoro_state_t *state,
                                 const uint8_t *buf, unsigned int size);

#ifdef __cplusplus
}
#endif

#endif /* POMODORO_CORE_H */
