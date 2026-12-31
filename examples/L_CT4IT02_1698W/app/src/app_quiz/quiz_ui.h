/*
 * quiz_ui.h - the "one question a day" page.
 *
 * Two entry points, one page:
 *   quiz_service_thread()    demo image: the page owns the panel, the input
 *                            device and the PWRKEY, and runs the LVGL loop.
 *   quiz_page_enter_async()  app image: the shell owns all of that, so the page
 *                            only builds its own screen and shows it.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.1
 */
#ifndef QUIZ_UI_H
#define QUIZ_UI_H

#ifdef __cplusplus
extern "C" {
#endif

/* Demo build: own the panel, pump LVGL forever. Never returns. */
void quiz_service_thread(void *argv);

/* App build: build the page on first use and make it the active screen. Runs on
 * the LVGL task, so it must not block. */
void quiz_page_enter_async(void);

#ifdef __cplusplus
}
#endif

#endif /* QUIZ_UI_H */
