#ifndef APP_MENU_H
#define APP_MENU_H

#include <stdbool.h>
#include <stdint.h>

#include "gui_guider.h"
#include "app_menu_mode.h"

/* The board map is a selectable home surface. Keep the default here so host
   builds and headers that are compiled without the Makefile flag still agree
   with the app_menu.c branch. */
#ifndef APP_MENU_HOME_MAP
#define APP_MENU_HOME_MAP 0
#endif

/* Show "Ai-Robot" instead of "Xiaozhi" under the drawer cell.  Only the menu
   label changes; the stable id, APP_XIAOZHI_EN and the [xiaozhi] logs stay. */
#ifndef APP_MENU_AI_ROBOT_LABEL_EN
#define APP_MENU_AI_ROBOT_LABEL_EN 1
#endif

typedef enum {
  APP_MENU_STATE_IDLE = 0,
  APP_MENU_STATE_TRANSITIONING,
} app_menu_state_t;

/**
 * One row per application.
 *
 * This table is the single source of truth: the drawer order, the screen the
 * build boots into and the "go home" target all read it.  A row names an app by
 * its stable id and offers two optional ways to put it on screen:
 *
 *   screen()  build (or return) the app's screen object and hand it to the
 *             menu, which loads it.  Use this for a screen that lives in the
 *             generated guider, e.g. the watch face.
 *   enter()   run the app's own entry point, which may load any screen it
 *             likes and may be asynchronous.  Use this for a page that owns its
 *             own transition (the photo frame, the player, the games).
 *
 * A row must offer at least one of them; when both are set, a tap runs enter()
 * and screen() stays available to the pager.
 *
 * The menu copies nothing from a row except its pointers: the storage stays in
 * the app's own directory, behind app_<slug>_desc().
 */
typedef struct app_desc {
  const char *id;                     /**< stable identifier, e.g. "quiz" */
  const char *label;                  /**< name drawn under the drawer tile */
  const char *symbol;                 /**< LV_SYMBOL_* drawn in the tile */
  uint32_t color;                     /**< 0xRRGGBB tile background */
  lv_obj_t *(*screen)(void);          /**< build/return the screen; NULL = none */
  void (*enter)(void);                /**< activate (may be async); NULL = show screen */
  void (*long_press)(lv_event_t *event); /**< NULL when the app has none */
  bool owns_screen;                   /**< true: the menu may destroy it on leave */
  /**
   * Stop what enter() started, without navigating anywhere: stop audio, delete
   * timers, release the page and drop its pointers. Called by the menu before
   * it shows the home surface, so it must return quickly (at most one frame)
   * and be safe to call when the page is already gone. NULL = nothing to do.
   */
  void (*leave)(void);
} app_desc_t;

/** @brief Start the services an enabled app needs before the first frame. */
void app_menu_init(void);

/**
 * @brief Build the first screen and open the icon drawer on it.
 *
 * The product always lands on the menu, whatever the number of enabled apps:
 * the first row of the table is the poster behind the drawer, and the cells are
 * the first thing the user can act on.
 */
void app_menu_boot(void);

/**
 * @brief The generated setup_ui() entry point.
 *
 * Kept because driver/src/lvgl/generated/gui_guider.c calls it; it is exactly
 * app_menu_boot().
 */
void app_menu_setup(lv_ui *ui);

/* Every generated setup_scr_<screen>() ends by calling its events_init_<screen>(),
 * which lands in one of these.  They attach the menu's swipe/click/long-press
 * handler to the screen the generated code just built. */
void app_menu_bind_time(lv_ui *ui);
void app_menu_bind_baji(lv_ui *ui);
void app_menu_bind_attuition(lv_ui *ui);
void app_menu_bind_salary(lv_ui *ui);
void app_menu_bind_positioning(lv_ui *ui);
void app_menu_bind_mp3(lv_ui *ui);

#if APP_MENU_MAP_COMPILED
/** @brief Find a row by its stable id; NULL when this build has no such row. */
const app_desc_t *app_menu_find(const char *id);

/** @brief Activate a row exactly like a drawer tap; false = not in this build. */
bool app_menu_launch(const char *id);
#endif

/**
 * @brief Register an app-owned page as "the screen a swipe up leaves from".
 *
 * Both homes use this: map mode leaves to the board map, the drawer returns to
 * the one-cell drawer on the current app's cell. Call it once after the page
 * loads its screen. The page's own gesture handler stays in charge of what it
 * already handles; this one only acts on a top swipe and runs the current app's
 * leave hook first.
 *
 * @param screen the page's root object; flagged clickable so the root is the
 *               fallback gesture target for its empty areas.
 */
void app_menu_page_shown(lv_obj_t *screen);

/** @brief Leave the current page and show the currently selected home. */
void app_menu_go_home(void);

#if APP_MENU_DRAWER_COMPILED
/**
 * @brief Legacy explicit-drawer exit.
 *
 * Kept for single-home drawer builds and old callers. Dual-home code should
 * call app_menu_go_home() so the selected runtime mode is respected; this
 * helper returns false when the drawer is not the current home.
 */
bool app_menu_exit_to_drawer(void);
#endif

#endif
