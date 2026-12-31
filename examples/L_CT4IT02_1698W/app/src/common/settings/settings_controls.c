/**
 * @file settings_controls.c
 * @brief Hardware adapters for the Settings page.
 *
 * Backlight goes through the LVGL port panel seam, volume through the shared
 * system volume and battery through the existing battery-service snapshot.
 */
#include "settings_controls.h"

#include <string.h>

#include "audio_volume.h"
#include "battery_core.h"
#include "board_battery_service.h"
#include "lvgl_port.h"

#if APP_MP3_EN || APP_XIAOZHI_EN || APP_SALARY_EN
#define SETTINGS_VOLUME_UI_EN 1
#else
#define SETTINGS_VOLUME_UI_EN 0
#endif

int settings_controls_brightness_get(uint8_t *percent)
{
    return lvgl_port_backlight_get(percent);
}

int settings_controls_brightness_set(uint8_t percent)
{
    return lvgl_port_backlight_set(percent);
}

bool settings_controls_volume_available(void)
{
    return SETTINGS_VOLUME_UI_EN != 0;
}

int settings_controls_volume_get(void)
{
    return app_audio_volume_get_user();
}

int settings_controls_volume_set(int user_volume)
{
    if (!SETTINGS_VOLUME_UI_EN) {
        return -1;
    }
    return app_audio_volume_set_user(user_volume);
}

static const char *settings_battery_state_name(int state)
{
    switch (state) {
    case BOARD_BAT_CHG_CHARGING:
        return "Charging";
    case BOARD_BAT_CHG_FULL:
        return "Full";
    case BOARD_BAT_CHG_FAULT:
        return "Fault";
    case BOARD_BAT_CHG_IDLE:
    default:
        return "Idle";
    }
}

void settings_controls_battery_get(settings_battery_status_t *out)
{
    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    out->percent = 0;
    out->state = "Unavailable";

#if defined(APP_SETTINGS_BATTERY_EN) && APP_SETTINGS_BATTERY_EN
    {
        board_battery_status_t status;

        memset(&status, 0, sizeof(status));
        board_battery_get_status(&status);
        if (status.seq == 0u || status.mv < 0 ||
            status.percent < 0 || status.percent > 100) {
            out->state = "Reading...";
            return;
        }
        out->available = true;
        out->percent = status.percent;
        out->state = settings_battery_state_name(status.chg);
    }
#endif
}
