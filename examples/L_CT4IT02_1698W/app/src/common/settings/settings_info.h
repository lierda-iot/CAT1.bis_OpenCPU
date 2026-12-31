/**
 * @file settings_info.h
 * @brief Read-only device information shown on the Settings About page.
 */
#ifndef SETTINGS_INFO_H
#define SETTINGS_INFO_H

#define SETTINGS_INFO_FIELD_COUNT 7

typedef struct {
    char project[32];
    char version[160];
    char module[40];
    char product_id[40];
    char build[40];
    char serial[40];
    char imei[24];
} settings_info_t;

/** Collect project, firmware, module and identity strings. */
void settings_info_load(settings_info_t *out);

#endif /* SETTINGS_INFO_H */
