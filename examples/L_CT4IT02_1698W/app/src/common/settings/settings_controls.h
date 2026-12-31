/**
 * @file settings_controls.h
 * @brief Hardware adapters used by the Settings page (backlight, volume, battery).
 */
#ifndef SETTINGS_CONTROLS_H
#define SETTINGS_CONTROLS_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool available;
    int percent;
    const char *state;
} settings_battery_status_t;

int settings_controls_brightness_get(uint8_t *percent);
int settings_controls_brightness_set(uint8_t percent);

bool settings_controls_volume_available(void);
int settings_controls_volume_get(void);
int settings_controls_volume_set(int user_volume);

void settings_controls_battery_get(settings_battery_status_t *out);

#endif /* SETTINGS_CONTROLS_H */
