/*
 * pomodoro_core.c - see pomodoro_core.h.
 *
 * No SDK headers on purpose: the phase arithmetic, the deadline accounting, the
 * record format and the formatter are the parts a host test can prove, and they
 * are also the parts that decide whether the fourth pomodoro earns a long
 * break. The page owns pixels and the clock; this file owns the answer.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-15
 * @version 3.0
 */
#include "pomodoro_core.h"

#define POMODORO_PHASE_COUNT       (3u)
#define POMODORO_RECORD_CRC_BYTES  (POMODORO_RECORD_BYTES - 2u)

static unsigned sanitise_minutes(unsigned minutes, unsigned fallback)
{
    if ((minutes < POMODORO_MIN_MINUTES)
        || (minutes > POMODORO_MAX_MINUTES)) {
        return fallback;
    }
    return minutes;
}

static unsigned sanitise_cycles(unsigned cycles, unsigned fallback)
{
    if ((cycles < POMODORO_MIN_CYCLES)
        || (cycles > POMODORO_MAX_CYCLES)) {
        return fallback;
    }
    return cycles;
}

static unsigned sanitise_brightness(unsigned brightness, unsigned fallback)
{
    if ((brightness < POMODORO_MIN_BRIGHTNESS)
        || (brightness > POMODORO_MAX_BRIGHTNESS)) {
        return fallback;
    }
    return brightness;
}

/* Cycles the arithmetic can divide by. A zeroed struct is not an initialised
 * timer, so a caller that forgot init() still gets a sane long-break rule
 * instead of a division by zero. */
static unsigned safe_cycles(const pomodoro_state_t *state)
{
    unsigned cycles = state->config.cycles;

    if ((cycles < POMODORO_MIN_CYCLES)
        || (cycles > POMODORO_MAX_CYCLES)) {
        cycles = POMODORO_CYCLES_DEFAULT;
    }
    return cycles;
}

/* Install `phase` at full length, stopped. Every transition goes through here,
 * which is why a phase can never start half-consumed. */
static void enter_phase(pomodoro_state_t *state,
                        pomodoro_phase_t phase)
{
    state->phase = phase;
    state->total_ms = pomodoro_phase_total_ms(state, phase);
    state->remain_ms = state->total_ms;
    state->deadline_ms = 0u;
    state->run = POMODORO_READY;
}

/* Signed distance between two 32-bit ticks. The phase lengths we allow
 * (at most 60 minutes) are far below 2^31 ms, so one wrap of the RTOS tick
 * reads as a small positive or negative number instead of a huge one. */
static int32_t tick_delta(uint32_t from_ms, uint32_t to_ms)
{
    return (int32_t)(to_ms - from_ms);
}

uint32_t pomodoro_phase_total_ms(const pomodoro_state_t *state,
                                      pomodoro_phase_t phase)
{
    unsigned minutes;
    unsigned fallback;

    if (state == 0) {
        return 0u;
    }

    switch (phase) {
    case POMODORO_PHASE_SHORT_BREAK:
        minutes = state->config.short_break_min;
        fallback = POMODORO_SHORT_BREAK_MIN_DEFAULT;
        break;
    case POMODORO_PHASE_LONG_BREAK:
        minutes = state->config.long_break_min;
        fallback = POMODORO_LONG_BREAK_MIN_DEFAULT;
        break;
    case POMODORO_PHASE_FOCUS:
    default:
        minutes = state->config.focus_min;
        fallback = POMODORO_FOCUS_MIN_DEFAULT;
        break;
    }
    if ((minutes < POMODORO_MIN_MINUTES)
        || (minutes > POMODORO_MAX_MINUTES)) {
        minutes = fallback;
    }
    return (uint32_t)minutes * POMODORO_MINUTES_TO_MS;
}

void pomodoro_config_defaults(pomodoro_config_t *config)
{
    if (config == 0) {
        return;
    }
    config->focus_min = POMODORO_FOCUS_MIN_DEFAULT;
    config->short_break_min = POMODORO_SHORT_BREAK_MIN_DEFAULT;
    config->long_break_min = POMODORO_LONG_BREAK_MIN_DEFAULT;
    config->cycles = POMODORO_CYCLES_DEFAULT;
    config->brightness = POMODORO_BRIGHTNESS_DEFAULT;
}

void pomodoro_init(pomodoro_state_t *state)
{
    pomodoro_config_t config;

    pomodoro_config_defaults(&config);
    pomodoro_init_with_config(state, &config);
}

void pomodoro_init_with_config(pomodoro_state_t *state,
                                    const pomodoro_config_t *config)
{
    if (state == 0) {
        return;
    }

    pomodoro_config_defaults(&state->config);
    if (config != 0) {
        state->config.focus_min = sanitise_minutes(
            config->focus_min, POMODORO_FOCUS_MIN_DEFAULT);
        state->config.short_break_min = sanitise_minutes(
            config->short_break_min, POMODORO_SHORT_BREAK_MIN_DEFAULT);
        state->config.long_break_min = sanitise_minutes(
            config->long_break_min, POMODORO_LONG_BREAK_MIN_DEFAULT);
        state->config.cycles = sanitise_cycles(
            config->cycles, POMODORO_CYCLES_DEFAULT);
        state->config.brightness = sanitise_brightness(
            config->brightness, POMODORO_BRIGHTNESS_DEFAULT);
    }

    state->completed = 0u;
    enter_phase(state, POMODORO_PHASE_FOCUS);
}

uint32_t pomodoro_remaining_ms(const pomodoro_state_t *state,
                                    uint32_t now_ms)
{
    int32_t left;

    if (state == 0) {
        return 0u;
    }
    if (state->run != POMODORO_RUNNING) {
        return state->remain_ms;
    }

    left = tick_delta(now_ms, state->deadline_ms);
    if (left <= 0) {
        return 0u;
    }
    /* A deadline further away than one full phase can only come from a caller
     * that handed us a garbage `now`; reporting the phase length keeps the ring
     * and the digits plausible instead of showing 49 days. */
    if ((uint32_t)left > state->total_ms) {
        return state->total_ms;
    }
    return (uint32_t)left;
}

unsigned pomodoro_remaining_sec(const pomodoro_state_t *state,
                                     uint32_t now_ms)
{
    uint32_t ms = pomodoro_remaining_ms(state, now_ms);

    /* Round up: 25:00 must not become 24:59 immediately after pressing start. */
    return (unsigned)((ms + (POMODORO_MS_TO_SEC - 1u)) / POMODORO_MS_TO_SEC);
}

unsigned pomodoro_elapsed_permille(const pomodoro_state_t *state,
                                        uint32_t now_ms)
{
    uint32_t left;
    uint32_t elapsed;
    uint64_t scaled;
    uint64_t permille;

    if ((state == 0) || (state->total_ms == 0u)) {
        return 0u;
    }
    left = pomodoro_remaining_ms(state, now_ms);
    if (left > state->total_ms) {
        left = state->total_ms;
    }
    elapsed = state->total_ms - left;

    /* 64-bit here and only here: elapsed (up to 5.94e6) times 1000 overflows a
     * 32-bit intermediate, and this runs once per displayed second. No 64-bit
     * formatting is involved, which is what the project actually forbids. */
    scaled = (uint64_t)elapsed * 1000u;
    permille = (scaled + (state->total_ms / 2u)) / state->total_ms;
    if (permille > 1000u) {
        permille = 1000u;
    }
    return (unsigned)permille;
}

bool pomodoro_is_running(const pomodoro_state_t *state)
{
    return (state != 0) && (state->run == POMODORO_RUNNING);
}

pomodoro_phase_t pomodoro_next_phase(const pomodoro_state_t *state)
{
    unsigned cycles;

    if (state == 0) {
        return POMODORO_PHASE_FOCUS;
    }
    if (state->phase != POMODORO_PHASE_FOCUS) {
        return POMODORO_PHASE_FOCUS;
    }

    cycles = safe_cycles(state);
    if ((state->completed > 0u) && ((state->completed % cycles) == 0u)) {
        return POMODORO_PHASE_LONG_BREAK;
    }
    return POMODORO_PHASE_SHORT_BREAK;
}

bool pomodoro_set_config(pomodoro_state_t *state,
                         const pomodoro_config_t *config)
{
    pomodoro_config_t next;
    bool changed;

    if ((state == 0) || (config == 0)) {
        return false;
    }
    next.focus_min = sanitise_minutes(config->focus_min,
                                      POMODORO_FOCUS_MIN_DEFAULT);
    next.short_break_min = sanitise_minutes(config->short_break_min,
                                            POMODORO_SHORT_BREAK_MIN_DEFAULT);
    next.long_break_min = sanitise_minutes(config->long_break_min,
                                           POMODORO_LONG_BREAK_MIN_DEFAULT);
    next.cycles = sanitise_cycles(config->cycles, POMODORO_CYCLES_DEFAULT);
    next.brightness = sanitise_brightness(config->brightness,
                                          POMODORO_BRIGHTNESS_DEFAULT);

    changed = (next.focus_min != state->config.focus_min)
              || (next.short_break_min != state->config.short_break_min)
              || (next.long_break_min != state->config.long_break_min)
              || (next.cycles != state->config.cycles)
              || (next.brightness != state->config.brightness);
    state->config = next;

    /* A READY interval has not started yet, so it can take its new length now.
     * Anything else is already running, paused or finished: the interval on
     * screen keeps its length and only the phases after it change. */
    if ((state->run == POMODORO_READY) && changed) {
        enter_phase(state, state->phase);
    }
    return changed;
}

bool pomodoro_config_step(pomodoro_config_t *config,
                          pomodoro_field_t field, int direction)
{
    unsigned value;
    unsigned low;
    unsigned high;
    int32_t candidate;

    if ((config == 0) || (direction == 0)) {
        return false;
    }

    switch (field) {
    case POMODORO_FIELD_FOCUS:
        value = config->focus_min;
        low = POMODORO_MIN_MINUTES;
        high = POMODORO_MAX_MINUTES;
        break;
    case POMODORO_FIELD_SHORT_BREAK:
        value = config->short_break_min;
        low = POMODORO_MIN_MINUTES;
        high = POMODORO_MAX_MINUTES;
        break;
    case POMODORO_FIELD_LONG_BREAK:
        value = config->long_break_min;
        low = POMODORO_MIN_MINUTES;
        high = POMODORO_MAX_MINUTES;
        break;
    case POMODORO_FIELD_CYCLES:
        value = config->cycles;
        low = POMODORO_MIN_CYCLES;
        high = POMODORO_MAX_CYCLES;
        break;
    case POMODORO_FIELD_BRIGHTNESS:
        value = config->brightness;
        low = POMODORO_MIN_BRIGHTNESS;
        high = POMODORO_MAX_BRIGHTNESS;
        break;
    default:
        return false;
    }

    /* Step and clamp: a bad stored value moves to the nearest end instead of
     * stepping past it (0 with +1 becomes 1, 61 with -1 becomes 60). */
    candidate = (int32_t)value + direction;
    if (candidate < (int32_t)low) {
        value = low;
    } else if (candidate > (int32_t)high) {
        value = high;
    } else {
        value = (unsigned)candidate;
    }

    switch (field) {
    case POMODORO_FIELD_FOCUS:
        if (value == config->focus_min) {
            return false;
        }
        config->focus_min = value;
        return true;
    case POMODORO_FIELD_SHORT_BREAK:
        if (value == config->short_break_min) {
            return false;
        }
        config->short_break_min = value;
        return true;
    case POMODORO_FIELD_LONG_BREAK:
        if (value == config->long_break_min) {
            return false;
        }
        config->long_break_min = value;
        return true;
    case POMODORO_FIELD_CYCLES:
        if (value == config->cycles) {
            return false;
        }
        config->cycles = value;
        return true;
    case POMODORO_FIELD_BRIGHTNESS:
    default:
        if (value == config->brightness) {
            return false;
        }
        config->brightness = value;
        return true;
    }
}

unsigned pomodoro_brightness_percent(unsigned level)
{
    if (level < POMODORO_MIN_BRIGHTNESS) {
        level = POMODORO_MIN_BRIGHTNESS;
    } else if (level > POMODORO_MAX_BRIGHTNESS) {
        level = POMODORO_MAX_BRIGHTNESS;
    }
    return 35u + ((level - POMODORO_MIN_BRIGHTNESS) * 10u);
}

unsigned pomodoro_dim_percent(unsigned level)
{
    unsigned full = pomodoro_brightness_percent(level);
    unsigned dim = (full * 30u) / 85u;

    return (dim < 10u) ? 10u : dim;
}

unsigned pomodoro_set_progress(const pomodoro_state_t *state)
{
    unsigned cycles;
    unsigned done;

    if (state == 0) {
        return 0u;
    }
    cycles = safe_cycles(state);
    done = (unsigned)(state->completed % cycles);
    if (done != 0u) {
        return done;
    }
    if (state->completed == 0u) {
        return 0u;
    }
    /* A full set is shown filled while it is just finished or a break earned by
     * it is on screen. Once the next set's focus is opened the dots restart. */
    if ((state->phase == POMODORO_PHASE_FOCUS)
        && (state->run != POMODORO_FINISHED)) {
        return 0u;
    }
    return cycles;
}

bool pomodoro_start(pomodoro_state_t *state, uint32_t now_ms)
{
    if ((state == 0) || (state->run == POMODORO_RUNNING)) {
        return false;
    }

    if (state->run == POMODORO_FINISHED) {
        /* The user asked for the next interval; the phase it belongs to is the
         * one the completed count predicts, not a second stored choice. */
        enter_phase(state, pomodoro_next_phase(state));
    } else if (state->remain_ms == 0u) {
        state->remain_ms = state->total_ms;
    }

    state->deadline_ms = now_ms + state->remain_ms;
    state->run = POMODORO_RUNNING;
    return true;
}

bool pomodoro_pause(pomodoro_state_t *state, uint32_t now_ms)
{
    if ((state == 0) || (state->run != POMODORO_RUNNING)) {
        return false;
    }
    state->remain_ms = pomodoro_remaining_ms(state, now_ms);
    state->deadline_ms = 0u;
    state->run = POMODORO_PAUSED;
    return true;
}

bool pomodoro_toggle(pomodoro_state_t *state, uint32_t now_ms)
{
    if (state == 0) {
        return false;
    }
    if (state->run == POMODORO_RUNNING) {
        return pomodoro_pause(state, now_ms);
    }
    return pomodoro_start(state, now_ms);
}

bool pomodoro_select(pomodoro_state_t *state, int direction)
{
    unsigned phase;

    if ((state == 0) || (direction == 0)) {
        return false;
    }
    if ((state->run != POMODORO_READY)
        && (state->run != POMODORO_FINISHED)) {
        return false;
    }

    phase = (unsigned)state->phase;
    if (direction > 0) {
        phase = (phase + 1u) % POMODORO_PHASE_COUNT;
    } else {
        phase = (phase + (POMODORO_PHASE_COUNT - 1u)) % POMODORO_PHASE_COUNT;
    }
    enter_phase(state, (pomodoro_phase_t)phase);
    return true;
}

void pomodoro_reset(pomodoro_state_t *state)
{
    if (state == 0) {
        return;
    }
    state->remain_ms = state->total_ms;
    state->deadline_ms = 0u;
    state->run = POMODORO_READY;
}

bool pomodoro_poll(pomodoro_state_t *state, uint32_t now_ms)
{
    if ((state == 0) || (state->run != POMODORO_RUNNING)) {
        return false;
    }
    if (pomodoro_remaining_ms(state, now_ms) != 0u) {
        return false;
    }

    state->remain_ms = 0u;
    state->deadline_ms = 0u;
    state->run = POMODORO_FINISHED;

    /* Only a finished focus session counts towards the long break. A break that
     * runs out is not an achievement, and counting it would shorten the set. */
    if (state->phase == POMODORO_PHASE_FOCUS) {
        if (state->completed < UINT32_MAX) {
            state->completed++;
        }
    }
    return true;
}

const char *pomodoro_phase_label(pomodoro_phase_t phase)
{
    switch (phase) {
    case POMODORO_PHASE_SHORT_BREAK:
        return "SHORT BREAK";
    case POMODORO_PHASE_LONG_BREAK:
        return "LONG BREAK";
    case POMODORO_PHASE_FOCUS:
    default:
        return "FOCUS";
    }
}

const char *pomodoro_run_label(pomodoro_run_t run)
{
    switch (run) {
    case POMODORO_RUNNING:
        return "RUNNING";
    case POMODORO_PAUSED:
        return "PAUSED";
    case POMODORO_FINISHED:
        return "FINISHED";
    case POMODORO_READY:
    default:
        return "READY";
    }
}

unsigned pomodoro_format_mmss(char *buf, unsigned int size,
                                   uint32_t seconds)
{
    unsigned minutes;
    unsigned secs;

    if ((buf == 0) || (size < POMODORO_MMSS_BUF)) {
        if ((buf != 0) && (size > 0u)) {
            buf[0] = '\0';
        }
        return 0u;
    }

    /* The panel prints two digits of minutes; a caller that passes more than
     * 99:59 gets the largest value the display can draw, not a wrapped one. */
    if (seconds > 5999u) {
        seconds = 5999u;
    }
    minutes = (unsigned)(seconds / 60u);
    secs = (unsigned)(seconds % 60u);

    buf[0] = (char)('0' + (minutes / 10u));
    buf[1] = (char)('0' + (minutes % 10u));
    buf[2] = ':';
    buf[3] = (char)('0' + (secs / 10u));
    buf[4] = (char)('0' + (secs % 10u));
    buf[5] = '\0';
    return POMODORO_MMSS_CHARS;
}

/* CRC-16/CCITT-FALSE: init 0xFFFF, polynomial 0x1021, no reflection, no final
 * xor. Chosen because it is short enough to read in one sitting - the record is
 * 16 bytes and the point is to notice a torn write, not to defend against an
 * attacker with write access to NVM. */
static uint16_t record_crc16(const uint8_t *buf, unsigned int len)
{
    uint16_t crc = 0xFFFFu;
    unsigned int i;
    unsigned int bit;

    for (i = 0; i < len; i++) {
        crc = (uint16_t)(crc ^ (uint16_t)((uint16_t)buf[i] << 8));
        for (bit = 0u; bit < 8u; bit++) {
            if ((crc & 0x8000u) != 0u) {
                crc = (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

unsigned pomodoro_record_pack(const pomodoro_state_t *state,
                                   uint32_t now_ms,
                                   uint8_t *buf, unsigned int size)
{
    uint32_t completed;
    unsigned seconds;
    unsigned hint;
    uint16_t crc;

    if ((state == 0) || (buf == 0) || (size < POMODORO_RECORD_BYTES)) {
        return 0u;
    }

    /* FINISHED survives a reboot (so the user still sees "done"); RUNNING does
     * not, because nothing may start counting without a human. */
    if (state->run == POMODORO_FINISHED) {
        hint = 2u;
    } else if (state->run == POMODORO_PAUSED) {
        hint = 1u;
    } else if (state->run == POMODORO_RUNNING) {
        hint = 1u;
    } else {
        hint = 0u;
    }

    completed = state->completed;
    if (completed > 0xFFFFu) {
        completed = 0xFFFFu;
    }
    seconds = pomodoro_remaining_sec(state, now_ms);
    if (seconds > 0xFFFFu) {
        seconds = 0xFFFFu;
    }

    buf[0] = (uint8_t)POMODORO_RECORD_MAGIC0;
    buf[1] = (uint8_t)POMODORO_RECORD_MAGIC1;
    buf[2] = (uint8_t)POMODORO_RECORD_VERSION;
    buf[3] = (uint8_t)state->phase;
    buf[4] = (uint8_t)hint;
    buf[5] = (uint8_t)state->config.cycles;
    buf[6] = (uint8_t)state->config.focus_min;
    buf[7] = (uint8_t)state->config.short_break_min;
    buf[8] = (uint8_t)state->config.long_break_min;
    buf[9] = (uint8_t)state->config.brightness;
    buf[10] = (uint8_t)(completed & 0xFFu);
    buf[11] = (uint8_t)((completed >> 8) & 0xFFu);
    buf[12] = (uint8_t)(seconds & 0xFFu);
    buf[13] = (uint8_t)((seconds >> 8) & 0xFFu);

    crc = record_crc16(buf, POMODORO_RECORD_CRC_BYTES);
    buf[14] = (uint8_t)(crc & 0xFFu);
    buf[15] = (uint8_t)((crc >> 8) & 0xFFu);
    return POMODORO_RECORD_BYTES;
}

bool pomodoro_record_unpack(pomodoro_state_t *state,
                                 const uint8_t *buf, unsigned int size)
{
    pomodoro_config_t config;
    uint16_t want;
    uint16_t crc;
    unsigned hint;
    unsigned seconds;
    uint32_t total_ms;

    if ((state == 0) || (buf == 0) || (size < POMODORO_RECORD_BYTES)) {
        return false;
    }
    if ((buf[0] != (uint8_t)POMODORO_RECORD_MAGIC0)
        || (buf[1] != (uint8_t)POMODORO_RECORD_MAGIC1)
        || (buf[2] != (uint8_t)POMODORO_RECORD_VERSION)) {
        return false;
    }
    if (buf[3] > (uint8_t)POMODORO_PHASE_LONG_BREAK) {
        return false;
    }

    want = (uint16_t)((uint16_t)buf[14] | ((uint16_t)buf[15] << 8));
    crc = record_crc16(buf, POMODORO_RECORD_CRC_BYTES);
    if (crc != want) {
        return false;
    }

    config.focus_min = buf[6];
    config.short_break_min = buf[7];
    config.long_break_min = buf[8];
    config.cycles = buf[5];
    config.brightness = buf[9];
    pomodoro_init_with_config(state, &config);

    state->phase = (pomodoro_phase_t)buf[3];
    total_ms = pomodoro_phase_total_ms(state, state->phase);
    state->total_ms = total_ms;

    seconds = (unsigned)buf[12] | ((unsigned)buf[13] << 8);
    if ((uint32_t)seconds * POMODORO_MS_TO_SEC > total_ms) {
        seconds = (unsigned)(total_ms / POMODORO_MS_TO_SEC);
    }
    state->remain_ms = (uint32_t)seconds * POMODORO_MS_TO_SEC;
    state->deadline_ms = 0u;

    hint = buf[4];
    if ((hint == 2u) && (state->remain_ms != 0u)) {
        /* A "finished" record with time left is a contradiction; the safer
         * reading is "paused". */
        hint = 1u;
    }
    if (hint == 2u) {
        state->run = POMODORO_FINISHED;
    } else if (hint == 1u) {
        state->run = POMODORO_PAUSED;
    } else {
        state->run = POMODORO_READY;
    }

    state->completed = (uint32_t)buf[10] | ((uint32_t)buf[11] << 8);
    return true;
}
