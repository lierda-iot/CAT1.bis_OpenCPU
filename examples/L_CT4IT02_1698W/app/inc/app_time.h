#ifndef APP_TIME_H
#define APP_TIME_H

#include <stdbool.h>
#include <stdint.h>
#include "liot_rtc.h"

struct app_desc;

bool app_time_get_rtc_display(liot_rtc_time_s *tm);

/**
 * @brief The watch face's row in the app table.
 *
 * Declared with an incomplete struct type so this header stays independent of
 * gui_guider.h for the generated widgets that only want the RTC helper.
 */
const struct app_desc *app_time_desc(void);

#endif
