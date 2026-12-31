/*
 * pomodoro_ui_model.h - the words the timer screen shows.
 *
 * The core's own labels stay upper case because they are also the log fields
 * (READY, FOCUS, ...). Everything a person reads on the glass is sentence case
 * and lives here, so the UI copy can be checked by a host test and the log
 * vocabulary cannot drift with it. No LVGL, no SDK, no clock.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-15
 * @version 1.0
 */
#ifndef POMODORO_UI_MODEL_H
#define POMODORO_UI_MODEL_H

#include <stdbool.h>
#include <stdint.h>

#include "pomodoro_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/* "Focus" / "Short break" / "Long break"; never NULL. */
const char *pomodoro_ui_phase(pomodoro_phase_t phase);

/* "Ready" / "Running" / "Paused" / "Finished"; never NULL. */
const char *pomodoro_ui_run(pomodoro_run_t run);

/* One line of primary action for the main screen. `armed` is the page's
 * reset-confirm window; the core does not know it. Never NULL. */
const char *pomodoro_ui_hint(const pomodoro_state_t *state, bool armed);

/* True while now is before due, using the same signed-tick rule as the page.
 * A zero due (no window) is never active. */
bool pomodoro_ui_info_window_active(uint32_t now_ms, uint32_t due_ms);

/* Running quiet mode: the Focus badge retires after the dwell window, while
 * break badges stay because they name a different kind of rest. ARMED always
 * shows the phase. */
bool pomodoro_ui_show_phase_badge(pomodoro_run_t run,
                                  pomodoro_phase_t phase,
                                  bool armed, bool dwell_elapsed);

/* The one-line hint retires after the dwell window in any RUNNING state; it
 * stays visible in READY/PAUSED/FINISHED and while armed. */
bool pomodoro_ui_show_hint(pomodoro_run_t run, bool armed,
                           bool dwell_elapsed);

#ifdef __cplusplus
}
#endif

#endif /* POMODORO_UI_MODEL_H */
