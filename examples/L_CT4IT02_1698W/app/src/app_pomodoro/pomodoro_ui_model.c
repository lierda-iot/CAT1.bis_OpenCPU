/*
 * pomodoro_ui_model.c - see pomodoro_ui_model.h.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-15
 * @version 1.0
 */
#include "pomodoro_ui_model.h"

const char *pomodoro_ui_phase(pomodoro_phase_t phase)
{
    switch (phase) {
    case POMODORO_PHASE_SHORT_BREAK:
        return "Short break";
    case POMODORO_PHASE_LONG_BREAK:
        return "Long break";
    case POMODORO_PHASE_FOCUS:
    default:
        return "Focus";
    }
}

const char *pomodoro_ui_run(pomodoro_run_t run)
{
    switch (run) {
    case POMODORO_RUNNING:
        return "Running";
    case POMODORO_PAUSED:
        return "Paused";
    case POMODORO_FINISHED:
        return "Finished";
    case POMODORO_READY:
    default:
        return "Ready";
    }
}

const char *pomodoro_ui_hint(const pomodoro_state_t *state, bool armed)
{
    if (armed) {
        return "Tap to confirm";
    }
    if (state == 0) {
        return "Tap to start";
    }
    switch (state->run) {
    case POMODORO_RUNNING:
        return "Tap to pause  Hold to reset";
    case POMODORO_PAUSED:
        return "Tap to resume  Hold to reset";
    case POMODORO_FINISHED:
        switch (pomodoro_next_phase(state)) {
        case POMODORO_PHASE_SHORT_BREAK:
            return "Tap to start short break";
        case POMODORO_PHASE_LONG_BREAK:
            return "Tap to start long break";
        case POMODORO_PHASE_FOCUS:
        default:
            return "Tap to start focus";
        }
    case POMODORO_READY:
    default:
        return "Tap to start";
    }
}

bool pomodoro_ui_info_window_active(uint32_t now_ms, uint32_t due_ms)
{
    if (due_ms == 0u) {
        return false;
    }
    return (int32_t)(now_ms - due_ms) < 0;
}

bool pomodoro_ui_show_phase_badge(pomodoro_run_t run,
                                  pomodoro_phase_t phase,
                                  bool armed, bool dwell_elapsed)
{
    if (armed || (run != POMODORO_RUNNING)) {
        return true;
    }
    if (phase != POMODORO_PHASE_FOCUS) {
        return true;
    }
    return !dwell_elapsed;
}

bool pomodoro_ui_show_hint(pomodoro_run_t run, bool armed,
                           bool dwell_elapsed)
{
    if (armed || (run != POMODORO_RUNNING)) {
        return true;
    }
    return !dwell_elapsed;
}
