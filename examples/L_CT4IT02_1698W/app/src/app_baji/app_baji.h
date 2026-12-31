/**
 * @file app_baji.h
 * @brief Public interface of the photo-frame app (formerly pages/baji_photo).
 *
 * The menu talks to this app through this header only: it may ask for the app
 * descriptor and enter the page. Everything else in app_baji/ is private.
 */
#ifndef APP_BAJI_H
#define APP_BAJI_H

#include "app_menu.h"
#include "baji_photo_page.h"
#include "baji_photo_mqtt.h"

/** @brief The photo frame's row in the app table. */
const app_desc_t *app_baji_desc(void);

#endif /* APP_BAJI_H */
