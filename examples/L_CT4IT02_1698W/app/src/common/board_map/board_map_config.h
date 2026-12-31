#ifndef BOARD_MAP_CONFIG_H
#define BOARD_MAP_CONFIG_H

/* The home surface switch is a build-time decision, never a runtime one: when it
   is 0 the whole app/src/app_board_map directory stays out of the image. The
   Makefile passes the real value; the default keeps host builds and stale IDE
   indexes compiling. */
#ifndef APP_MENU_HOME_MAP
#define APP_MENU_HOME_MAP 0
#endif

/* Motion defaults on, but the build can force a completely static outline. The
   page checks the numeric value before creating its blink timer. */
#ifndef BOARD_MAP_MOTION
#define BOARD_MAP_MOTION 1
#endif

/* The extra Settings gear button is opt-in; the map's PWRKEY hotspot is the
   default Settings entry. Host builds default it off as well. */
#ifndef APP_BOARD_MAP_SETTINGS_ICON_EN
#define APP_BOARD_MAP_SETTINGS_ICON_EN 0
#endif

#endif
