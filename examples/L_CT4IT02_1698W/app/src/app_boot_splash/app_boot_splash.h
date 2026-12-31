/**
 * @file app_boot_splash.h
 * @brief Boot splash: the pre-first-frame asset.
 *
 * boot_splash_play_asset() is called by user_main before LVGL takes the panel.
 * When another app can take over, it plays one bounded boot phase and returns;
 * when it is the only compiled app, it keeps the panel on the asset.
 */
#ifndef APP_BOOT_SPLASH_H
#define APP_BOOT_SPLASH_H

#include <stdbool.h>
#include <stdint.h>

/** @brief Play the boot material on the raw panel. Blocking. */
void boot_splash_play_asset(void);

/** @brief Demo image entry: play, then idle. */
void boot_splash_service_thread(void *argv);

/** @brief The embedded asset bytes and their size (the GIF or the RGB565 frame). */
const uint8_t *boot_splash_asset_bytes(uint32_t *size);

/** @brief The evidence tag passed at build time (default "default"). */
const char *boot_splash_asset_tag(void);

/** @brief True once the material was shown in this boot. */
bool boot_splash_played(void);

/** @brief "<mode> boot=.. lcd=.. paint=.. fade=.. ms" diagnostics summary. */
void boot_splash_last_summary(char *out, unsigned int cap);

#endif /* APP_BOOT_SPLASH_H */
