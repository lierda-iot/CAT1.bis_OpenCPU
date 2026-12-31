/**
 * @file app_attitude.h
 * @brief Public interface of the g-sensor attitude app (formerly pages/sc7a20h).
 */
#ifndef APP_ATTITUDE_H
#define APP_ATTITUDE_H

#include "app_menu.h"
#include "sc7a20h_page.h"

/** @brief The attitude app's row in the app table. */
const app_desc_t *app_attitude_desc(void);

#endif /* APP_ATTITUDE_H */
