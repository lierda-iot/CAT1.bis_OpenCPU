#include "app_menu.h"
#include "gui_guider.h"
#include "liot_log.h"
#include "liot_os.h"
#include "lvgl.h"
#include "lvgl_port.h"

#if defined(APP_SETTINGS_BATTERY_EN) && APP_SETTINGS_BATTERY_EN
#include "board_battery_service.h"
#endif

#if defined(MP3_ENGINE_EN)
#include "app_mp3/mp3_service.h"
#endif

#if defined(APP_SETTINGS_BATTERY_EN) && APP_SETTINGS_BATTERY_EN
/* The battery service owns the single ADC/OCV/charging state machine. The
 * demo build starts it from 0demo_main.c; the app build starts it here once. */
static bool s_battery_task_started;
static void app_battery_service_start_once(void)
{
    liot_task_t handle = NULL;
    int ret;

    if (s_battery_task_started) {
        return;
    }
    ret = liot_rtos_task_create(&handle, 8192, LIOT_APP_TASK_PRIORITY,
                                "app_battery", board_battery_service_thread,
                                NULL);
    liot_trace("[settings] battery task create ret=%d handle=%p\n", ret,
               handle);
    if (ret == LIOT_OSI_SUCCESS) {
        s_battery_task_started = true;
    }
}
#endif

/* The generated screens' state. It lives with the build that owns the screens,
 * because the display driver has no business holding a product struct. */
lv_ui guider_ui = {0};

void lvgl_port_boot_ui(void)
{
    /* The first screen is the menu's business: app_menu_boot() reads the app
     * table, builds the first row's screen, loads it and opens the icon drawer.
     * This used to fork on APP_SINGLE_MODE and enter the only app directly; the
     * product lands on the menu whatever the number of enabled apps, so the
     * fork is gone (2026-12-11 layer plan, section 2.3). */
    app_menu_boot();
}

void lvgl_port_after_first_frame(void)
{
    /* Moved here verbatim from lvgl.c. The ordering matters and is the reason
     * this runs through a seam instead of being folded into lvgl_port_boot_ui():
     * the screen must be painted before the codec bring-up, because the two
     * together otherwise hold the panel blank for ~3 s. */
#if defined(MP3_ENGINE_EN)
    liot_trace("[audio] MP3 preinit before touch begin");
    mp3_service_audio_preinit();
#endif
#if defined(APP_SETTINGS_BATTERY_EN) && APP_SETTINGS_BATTERY_EN
    app_battery_service_start_once();
#endif
}
