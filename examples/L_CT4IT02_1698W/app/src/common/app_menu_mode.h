/**
 * @file app_menu_mode.h
 * @brief Runtime choice between the board-map and one-cell home surfaces.
 *
 * The choice is RAM-only in this phase. A reset returns to the build default
 * (APP_MENU_HOME_MAP), and no persistent storage is read or written here.
 */
#ifndef APP_MENU_MODE_H
#define APP_MENU_MODE_H

#include <stdbool.h>

#ifndef APP_MENU_HOME_MAP
#define APP_MENU_HOME_MAP 0
#endif

#ifndef APP_MENU_MAP_COMPILED
#define APP_MENU_MAP_COMPILED APP_MENU_HOME_MAP
#endif

#ifndef APP_MENU_DRAWER_COMPILED
#ifdef APP_MENU_ICONS_EN
#define APP_MENU_DRAWER_COMPILED APP_MENU_ICONS_EN
#else
#define APP_MENU_DRAWER_COMPILED (!APP_MENU_HOME_MAP)
#endif
#endif

#ifndef APP_MENU_HOME_DUAL_EFFECTIVE
#define APP_MENU_HOME_DUAL_EFFECTIVE 0
#endif

#ifndef APP_MENU_HOME_PERSIST_EFFECTIVE
#define APP_MENU_HOME_PERSIST_EFFECTIVE 0
#endif

typedef enum {
    APP_MENU_HOME_MODE_ONECELL = 0,
    APP_MENU_HOME_MODE_MAP = 1,
} app_menu_home_mode_t;

/** Currently selected runtime home mode. */
app_menu_home_mode_t app_menu_home_mode_get(void);

/** True when the given home surface is compiled into this image. */
bool app_menu_home_mode_available(app_menu_home_mode_t mode);

/**
 * Load and validate the optional NVM preference once before the boot home is
 * selected. A no-op when persistence is compiled out; never writes storage.
 */
void app_menu_home_mode_load(void);

/**
 * Update the runtime choice without navigating. When persistence is compiled
 * in and the value changes, one small NVM record is saved; a failed save keeps
 * the RAM choice for this session. Returns false for an unavailable mode.
 */
bool app_menu_home_mode_set(app_menu_home_mode_t mode);

#endif /* APP_MENU_MODE_H */
