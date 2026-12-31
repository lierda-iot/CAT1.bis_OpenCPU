#ifndef APP_FEATURES_H
#define APP_FEATURES_H

/**
 * How many applications this firmware enables.
 *
 * Every menu app has exactly one APP_<SLUG>_EN switch; the build passes each one
 * as a -D of 0/1, and this is their sum. Adding an app means adding one term here
 * and one row in app/src/common/app_menu.c - the two lists are the only places
 * that know the whole set. The boot splash is a boot asset rather than a menu
 * app, so it is deliberately not counted here.
 */
#ifndef APP_WATCHFACE_EN
#define APP_WATCHFACE_EN 0
#endif
#ifndef APP_BAJI_EN
#define APP_BAJI_EN 0
#endif
#ifndef APP_ATTITUDE_EN
#define APP_ATTITUDE_EN 0
#endif
#ifndef APP_SALARY_EN
#define APP_SALARY_EN 0
#endif
#ifndef APP_LOCATION_EN
#define APP_LOCATION_EN 0
#endif
#ifndef APP_MP3_EN
#define APP_MP3_EN 0
#endif
#ifndef APP_POMODORO_EN
#define APP_POMODORO_EN 0
#endif
#ifndef APP_QUIZ_EN
#define APP_QUIZ_EN 0
#endif
#ifndef APP_TETRIS_EN
#define APP_TETRIS_EN 0
#endif
#ifndef APP_BOOT_SPLASH_EN
#define APP_BOOT_SPLASH_EN 0
#endif
#ifndef APP_AI_AGENT_MONITOR_EN
#define APP_AI_AGENT_MONITOR_EN 0
#endif
#ifndef APP_XIAOZHI_EN
#define APP_XIAOZHI_EN 0
#endif
#ifndef APP_SETTINGS_EN
#define APP_SETTINGS_EN 0
#endif
#ifndef APP_RECORD_CARD_EN
#define APP_RECORD_CARD_EN 0
#endif
#ifndef APP_EXPLORE_EN
#define APP_EXPLORE_EN 0
#endif
#ifndef APP_MISS_EN
#define APP_MISS_EN 0
#endif

#define APP_ENABLED_COUNT                                                     \
  (APP_WATCHFACE_EN + APP_BAJI_EN + APP_ATTITUDE_EN + APP_SALARY_EN +          \
   APP_LOCATION_EN + APP_MP3_EN + APP_POMODORO_EN + APP_QUIZ_EN + APP_TETRIS_EN + APP_XIAOZHI_EN + APP_RECORD_CARD_EN + APP_EXPLORE_EN + APP_MISS_EN + APP_AI_AGENT_MONITOR_EN)

/*
 * A standalone splash is the only compiled app: there is no menu or settings
 * surface to hand off to, so it keeps the panel on the boot asset. As soon as
 * anything else can take the panel, the splash becomes a one-shot boot phase.
 */
#ifndef APP_BOOT_SPLASH_STANDALONE
#define APP_BOOT_SPLASH_STANDALONE \
  (APP_BOOT_SPLASH_EN && ((APP_ENABLED_COUNT + APP_SETTINGS_EN) == 0))
#endif

#endif
