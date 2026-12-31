/*
 * pomodoro_ui.h - the Pomodoro page.
 *
 * Two entry points, one page:
 *   pomodoro_service_thread()   demo image: the page owns the panel, the input
 *                               device and the PWRKEY, and runs the LVGL loop.
 *   pomodoro_page_enter_async() app image: the shell owns all of that, so the
 *                               page only builds its own screen and shows it.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-30
 * @version 1.1
 */
#ifndef POMODORO_UI_H
#define POMODORO_UI_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Input codes posted by the page's touch/PWRKEY callbacks. The settings screen
 * reuses the same queue, so both pages share one vocabulary. */
#define POMODORO_KEY_TOGGLE                (1u)
#define POMODORO_KEY_RESET                 (2u)
#define POMODORO_KEY_NEXT                  (3u)
#define POMODORO_KEY_PREV                  (4u)
#define POMODORO_KEY_OPEN                  (5u)
#define POMODORO_KEY_DOWN                  (6u)

/* Demo build: start the page task. argv is unused (the demo dispatch passes
 * NULL). */
void pomodoro_service_thread(void *argv);

/* App build: build the page on first use and make it the active screen. Runs on
 * the LVGL task, so it must not block. */
void pomodoro_page_enter_async(void);

/* App build: release the key and restore the page's lighting/side effects when
 * the shell leaves the app (app_desc_t.leave). The timer keeps counting. */
void pomodoro_page_leave(void);

#ifdef __cplusplus
}
#endif

#endif /* POMODORO_UI_H */
