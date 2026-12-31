/**
 * @file app_xiaozhi.h
 * @brief Public interface of the Xiaozhi voice assistant app.
 */
#ifndef APP_XIAOZHI_H
#define APP_XIAOZHI_H

#include "app_menu.h"

/** @brief Xiaozhi's row in the app table. */
const app_desc_t *app_xiaozhi_desc(void);

/**
 * @brief App entry: show the page and start the protocol task once.
 *
 * Starts the same 32 KB "xiaozhi_main" task the demo image created, through
 * xiaozhi_main_start() - the demo's liot_audio_es8375_demo_thread() is a thread
 * body that deletes its caller, and this entry runs on the LVGL task.
 */
void xiaozhi_page_enter_async(void);

/** @brief Demo image entry (kept for the audio demo's dispatch). */
void liot_audio_es8375_demo_thread(void *argument);

#endif /* APP_XIAOZHI_H */
