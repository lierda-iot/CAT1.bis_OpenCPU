/*
 * pomodoro_settings.h - the timer's second screen: five values and Back.
 *
 * The page owns layout and the edit gesture; the core owns the ranges, the
 * clamped step and the rule that a running interval keeps its length. Every
 * value is confirmed explicitly: cancel throws the pending value away, and a
 * confirm calls the host so the page can write the 16-byte record and repaint.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-15
 * @version 1.0
 */
#ifndef POMODORO_SETTINGS_H
#define POMODORO_SETTINGS_H

#include <stdbool.h>
#include <stdint.h>

#include "lvgl.h"
#include "pomodoro_core.h"
#include "app_ui_input.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    pomodoro_state_t *state;
    void *ctx;
    /* Confirm: save the record and refresh the main page/backlight. */
    void (*commit)(void *ctx);
    /* Live backlight preview while the brightness value is being edited. */
    void (*preview)(unsigned percent, void *ctx);
    /* Close: load the main screen again and hand it back to the shell. */
    void (*show_main)(void *ctx);
} pomodoro_settings_host_t;

/* Build the settings screen on first use and show it. `bridge_cb` is non-NULL
 * in the app build, where the screen needs its own input bridge; the demo build
 * already routes touches to the page callback and passes NULL. Returns false
 * and leaves the main page untouched when the screen cannot be built. */
bool pomodoro_settings_open(const pomodoro_settings_host_t *host,
                            app_ui_input_cb_t bridge_cb);

/* True while the settings screen is the page that owns the input. */
bool pomodoro_settings_active(void);

/* Feed one POMODORO_KEY_* code from the page queue. */
void pomodoro_settings_key(uint8_t code);

/* Drop pending edits without navigating. Called from the app's leave hook. */
void pomodoro_settings_abort(void);

#ifdef __cplusplus
}
#endif

#endif /* POMODORO_SETTINGS_H */
