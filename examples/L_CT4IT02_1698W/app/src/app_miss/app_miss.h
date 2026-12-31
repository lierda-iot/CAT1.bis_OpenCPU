#ifndef APP_MISS_H
#define APP_MISS_H

#include "app_menu.h"

/* Miss is a normal target app. The target LVGL task owns the screen, input and
 * swipe-up exit; the page and its business logic come from the component SDK. */
const app_desc_t *app_miss_desc(void);

#endif
