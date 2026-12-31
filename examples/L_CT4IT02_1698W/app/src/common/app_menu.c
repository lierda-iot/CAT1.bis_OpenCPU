/**
 * @file app_menu.c
 * @brief The app table, the icon drawer entry point and the screen gestures.
 *
 * Every enabled application contributes exactly one row to g_app_descs[]; the
 * row is produced by the app's own app_<slug>_desc().  The table decides the
 * drawer order, the poster the build starts on and the "go home" target, so
 * adding an app is one header include plus one row here.
 *
 * The drawer itself (one cell on screen, swipe to change cell, dots below) is
 * app_menu_icons.c.  A swipe up from any poster opens it, a tap on a cell runs
 * that app's entry point, and a long press reaches the app that declares one.
 */
#include "app_menu.h"

#include <stddef.h>
#include <string.h>

#include "app_features.h"
#include "app_owner.h"
#include "app_menu_gesture.h"
#include "app_menu_icons.h"
#include "app_menu_mode.h"
#include "liot_log.h"
#include "liot_os.h"
#include "lvgl.h"

#if APP_MENU_MAP_COMPILED
#include "board_map.h"
#endif
#if APP_MENU_ICON_BITMAP_EN
#include "menu_icons.h"
#endif

/* One public header per app; the menu knows the app, never its internals. */
#if APP_BAJI_EN
#include "app_baji/app_baji.h"
#endif
#if APP_ATTITUDE_EN
#include "app_attitude/app_attitude.h"
#endif
#if APP_SALARY_EN
#include "app_salary/app_salary.h"
#endif
#if APP_LOCATION_EN
#include "app_location/app_location.h"
#endif
#if APP_MP3_EN
#include "app_mp3/app_mp3.h"
#endif
#if APP_POMODORO_EN
#include "app_pomodoro/app_pomodoro.h"
#endif
#if APP_QUIZ_EN
#include "app_quiz/app_quiz.h"
#endif
#if APP_TETRIS_EN
#include "app_tetris/app_tetris.h"
#endif
#if APP_RECORD_CARD_EN
#include "app_record_card/app_record_card.h"
#endif
#if APP_XIAOZHI_EN
#include "app_xiaozhi/app_xiaozhi.h"
#endif
#if APP_SETTINGS_EN
#include "settings/settings_page.h"
#endif
#if APP_EXPLORE_EN
#include "app_explore/app_explore.h"
#endif
#if APP_AI_AGENT_MONITOR_EN
#include "app_ai_agent_monitor/app_ai_agent_monitor.h"
#endif
#if APP_MISS_EN
#include "app_miss/app_miss.h"
#endif
#if APP_WATCHFACE_EN
#include "app_time.h"
#endif

#define APP_MENU_LONG_PRESS_GUARD_MS 600u

/* Each row is a getter, not a pointer: the descriptor storage lives in the
   app's own directory, so the table cannot hold its address at compile time.
   Reading through the getter keeps the one-app-one-directory rule while the
   array below stays the single source of truth for order and membership. */
typedef const app_desc_t *(*app_desc_getter_t)(void);

/* The same set as the rows below, spelled once so an empty build still defines
   the array (a zero-length initializer is a compiler extension). */
#define APP_MENU_HAS_ANY                                                       \
  (APP_WATCHFACE_EN || APP_BAJI_EN || APP_ATTITUDE_EN || APP_SALARY_EN ||      \
   APP_LOCATION_EN || APP_MP3_EN || APP_POMODORO_EN || APP_QUIZ_EN || APP_TETRIS_EN || APP_RECORD_CARD_EN || APP_XIAOZHI_EN || APP_EXPLORE_EN || APP_MISS_EN || APP_AI_AGENT_MONITOR_EN)

/* Product order: media, sensors, assistant/help; Settings is appended as the
 * system row by the drawer builder. */
static const app_desc_getter_t g_app_descs[] = {
#if APP_WATCHFACE_EN
    app_time_desc,
#endif
#if APP_BAJI_EN
    app_baji_desc,
#endif
#if APP_RECORD_CARD_EN
    app_record_card_desc,
#endif
#if APP_ATTITUDE_EN
    app_attitude_desc,
#endif
#if APP_SALARY_EN
    app_salary_desc,
#endif
#if APP_LOCATION_EN
    app_location_desc,
#endif
#if APP_MP3_EN
    app_mp3_desc,
#endif
#if APP_POMODORO_EN
    app_pomodoro_desc,
#endif
#if APP_QUIZ_EN
    app_quiz_desc,
#endif
#if APP_TETRIS_EN
    app_tetris_desc,
#endif
#if APP_XIAOZHI_EN
    app_xiaozhi_desc,
#endif
#if APP_EXPLORE_EN
    app_explore_desc,
#endif
#if APP_AI_AGENT_MONITOR_EN
    app_ai_agent_monitor_desc,
#endif
#if APP_MISS_EN
    app_miss_desc,
#endif
#if !APP_MENU_HAS_ANY
    NULL, /* placeholder row: APP_MENU_ENTRY_COUNT below pins the count to 0 */
#endif
};

#if APP_MENU_HAS_ANY
#define APP_MENU_ENTRY_COUNT                                                   \
  ((unsigned int)(sizeof(g_app_descs) / sizeof(g_app_descs[0])))

/* The table and the switch set have to agree: a switch with no row is an app
   the firmware pays for and nobody can reach, and a row with no switch is a
   cell that points at code the build left out. Both are silent at run time. */
typedef char app_menu_rows_match_enabled_count
    [(APP_MENU_ENTRY_COUNT == (unsigned int)APP_ENABLED_COUNT) ? 1 : -1];
#else
#define APP_MENU_ENTRY_COUNT 0u
#endif

#if APP_SETTINGS_EN
static const app_desc_t g_settings_system_desc = {
    "settings", "Settings", LV_SYMBOL_SETTINGS, 0x4A5568,
    NULL, settings_page_enter_async, NULL, false, settings_page_leave,
};
static const app_desc_t *const g_system_descs[] = {&g_settings_system_desc};
#define APP_MENU_SYSTEM_COUNT 1u
#else
#define APP_MENU_SYSTEM_COUNT 0u
#endif

static uint32_t g_app_menu_long_press_tick;
static lv_point_t g_app_menu_press_point;
static bool g_app_menu_touch_moved;
/* Last action taken by a swipe, so a gesture delivered twice is not acted on
   twice. The flag only lives for one touch: it is set when a gesture is handled
   and cleared when the finger lifts or the next press starts, because touches on
   the drawer overlay do not always report a press to the screen. */
static lv_point_t g_app_menu_last_action_point;
static uint32_t g_app_menu_last_action_tick;
static bool g_app_menu_gesture_handled;
static bool g_app_menu_long_press_consumed;
static app_menu_state_t g_app_menu_state = APP_MENU_STATE_IDLE;
static const app_desc_t *g_app_menu_current;
static uint32_t g_app_menu_enter_tick;

static const app_desc_t *app_menu_desc_at(unsigned int index);
static void app_menu_cell_activate(const void *user_data);
#if APP_MENU_DRAWER_COMPILED
static int app_menu_index_of(const app_desc_t *desc);
#endif
static void app_menu_show(const app_desc_t *desc);
static void app_menu_consume_gesture(lv_event_t *event);

/* ------------------------------------------------------------- table lookup */

static const app_desc_t *app_menu_desc_at(unsigned int index) {
  if (index >= APP_MENU_ENTRY_COUNT) return NULL;
  return g_app_descs[index]();
}

#if APP_MENU_DRAWER_COMPILED
static int app_menu_index_of(const app_desc_t *desc) {
  unsigned int i;

  if (desc == NULL) return -1;
  for (i = 0; i < APP_MENU_ENTRY_COUNT; ++i) {
    if (g_app_descs[i]() == desc) return (int)i;
  }
#if APP_MENU_SYSTEM_COUNT
  for (i = 0; i < APP_MENU_SYSTEM_COUNT; ++i) {
    if (g_system_descs[i] == desc) return (int)(APP_MENU_ENTRY_COUNT + i);
  }
#endif
  return -1;
}
#endif

/* --------------------------------------------------------------- paging */

static void app_menu_screen_loaded_event(lv_event_t *event) {
  if (lv_event_get_code(event) == LV_EVENT_SCREEN_LOADED) {
    g_app_menu_state = APP_MENU_STATE_IDLE;
  }
}

/* Put an app that offers screen() on show.  Apps that drive their own
 * transition (enter()) never come through here: they load their own screen. */
static void app_menu_show(const app_desc_t *desc) {
  lv_obj_t *screen;
  lv_indev_t *indev;
  bool may_destroy_old;

  if (desc == NULL || desc->screen == NULL) return;
  if (g_app_menu_state != APP_MENU_STATE_IDLE) return;
  if (desc == g_app_menu_current) return;

  screen = desc->screen();
  if (screen == NULL) return;

  indev = lv_indev_get_act();
  if (indev != NULL) {
    /* A gesture fires while the finger is still down; swallow the release so it
       does not turn into a click on the screen that is coming in. */
    lv_indev_wait_release(indev);
  }

  g_app_menu_state = APP_MENU_STATE_TRANSITIONING;
  /* Load the page without sliding it. A slide composites both 360x360 pages on
   * every frame, and that measures 77-84 ms per frame here, so the nominal
   * 200 ms transition really took 335-538 ms and read as input lag. A cut costs
   * one frame. */
  if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP) {
    may_destroy_old = (g_app_menu_current == NULL) || g_app_menu_current->owns_screen;
  } else {
    /* One-cell home keeps its plain screen behind every page: the drawer overlay
       is its child and its deferred delete must never race a freed parent. */
    may_destroy_old = false;
  }
  lv_scr_load_anim(screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, may_destroy_old);
  g_app_menu_current = desc;
  if (g_app_menu_enter_tick != 0u) {
    liot_trace("[menu] shown %s ms=%u", desc->label,
               (unsigned int)lv_tick_elaps(g_app_menu_enter_tick));
    g_app_menu_enter_tick = 0u;
  }

  if (lv_obj_is_valid(screen)) {
    lv_obj_add_event_cb(screen, app_menu_screen_loaded_event,
                        LV_EVENT_SCREEN_LOADED, NULL);
  }

  /* A zero time and delay make lv_scr_load_anim load inline, so the new screen
   * has already reported SCREEN_LOADED before the callback above exists. Settle
   * the state here instead of waiting for an event that will not come again. */
  g_app_menu_state = APP_MENU_STATE_IDLE;
}

/* --------------------------------------------------------------- drawer */

#if APP_MENU_DRAWER_COMPILED
#if APP_MENU_ICON_BITMAP_EN
/* The drawer icons are product-shell assets, not app-owned ones: keep the
   mapping by stable id here so app descriptors and their initializers stay
   untouched.  Each app switch keeps the matching icon object out of images
   that do not enable that app. */
static const lv_img_dsc_t *app_menu_icon_image_for(const app_desc_t *desc) {
  const char *id;

  if (desc == NULL || desc->id == NULL) return NULL;
  id = desc->id;
#if APP_WATCHFACE_EN
  if (strcmp(id, "time") == 0) return &menu_icon_watch;
#endif
#if APP_BAJI_EN
  if (strcmp(id, "baji") == 0) return &menu_icon_album;
#endif
#if APP_RECORD_CARD_EN
  if (strcmp(id, "record_card") == 0) return &menu_icon_recorder;
#endif
#if APP_ATTITUDE_EN
  if (strcmp(id, "attitude") == 0) return &menu_icon_gsensor;
#endif
#if APP_LOCATION_EN
  if (strcmp(id, "location") == 0) return &menu_icon_gnss;
#endif
#if APP_SETTINGS_EN
  if (strcmp(id, "settings") == 0) return &menu_icon_settings;
#endif
#if APP_XIAOZHI_EN
  if (strcmp(id, "xiaozhi") == 0) return &menu_icon_ai_robot;
#endif
#if APP_EXPLORE_EN
  if (strcmp(id, "explore") == 0) return &menu_icon_explore;
#endif
  return NULL;
}
#endif

static const char *app_menu_item_label(const app_desc_t *desc) {
  if (desc == NULL) return NULL;
#if APP_MENU_AI_ROBOT_LABEL_EN && APP_XIAOZHI_EN
  if (desc->id != NULL && strcmp(desc->id, "xiaozhi") == 0) return "Ai-Robot";
#endif
  return desc->label;
}

static bool app_menu_open_drawer_ex(bool fade, const app_desc_t *current) {
  /* 16 cells: the drawer copies this small table, so a stack copy is fine. */
  app_menu_icon_item_t items[APP_MENU_ICONS_MAX_ITEMS];
  unsigned int i;
  int index;
  uint8_t page;

  if (APP_MENU_ENTRY_COUNT + APP_MENU_SYSTEM_COUNT == 0u) return false;
  if (app_menu_icons_is_open()) return true;

  for (i = 0; i < APP_MENU_ENTRY_COUNT && i < APP_MENU_ICONS_MAX_ITEMS; ++i) {
    const app_desc_t *desc = app_menu_desc_at(i);

    if (desc == NULL) continue;
    items[i].label = app_menu_item_label(desc);
    items[i].symbol = desc->symbol;
    items[i].color = desc->color;
#if APP_MENU_ICON_BITMAP_EN
    items[i].image = app_menu_icon_image_for(desc);
#else
    items[i].image = NULL;
#endif
    items[i].activate = app_menu_cell_activate;
    items[i].user_data = desc;
  }
#if APP_MENU_SYSTEM_COUNT
  {
    unsigned int s;
    for (s = 0; s < APP_MENU_SYSTEM_COUNT && i < APP_MENU_ICONS_MAX_ITEMS;
         ++s, ++i) {
      const app_desc_t *desc = g_system_descs[s];
      if (desc == NULL) continue;
      items[i].label = app_menu_item_label(desc);
      items[i].symbol = desc->symbol;
      items[i].color = desc->color;
#if APP_MENU_ICON_BITMAP_EN
      items[i].image = app_menu_icon_image_for(desc);
#else
      items[i].image = NULL;
#endif
      items[i].activate = app_menu_cell_activate;
      items[i].user_data = desc;
    }
  }
#endif

  /* Open on the cell of the screen that is on show. Swiping up from an app then
     reads as "this is where I am, these are my neighbours", and tapping the cell
     under the finger returns to the same app. The caller names the screen: the
     event that asks for the menu knows which page it came from, which stays true
     even when the page was loaded from outside the menu. */
  index = app_menu_index_of(current);
  page = (index >= 0 && (unsigned int)index < i) ? (uint8_t)index : 0u;
  return app_menu_icons_open(items, (uint8_t)i, page, fade);
}

#if APP_MENU_DRAWER_COMPILED
static void app_menu_drawer_home_show(void);
#endif

static bool app_menu_open_drawer(const app_desc_t *current) {
  /* No open fade: the next painted frame is the menu itself (responsive).
     Drawer builds always open it on the plain home screen: opening the overlay
     on top of a watchface/poster screen made its gestures land on the page
     underneath instead of the drawer. */
#if APP_MENU_DRAWER_COMPILED
  if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL) app_menu_drawer_home_show();
#endif
  return app_menu_open_drawer_ex(false, current);
}
#endif /* APP_MENU_DRAWER_COMPILED */

#if APP_MENU_DRAWER_COMPILED
/* One-cell builds keep one plain home screen behind the drawer. It is created at
   boot and recreated if an app's screen load destroyed it; the drawer itself is
   the product's home, no poster or watchface is required. */
static lv_obj_t *s_drawer_home;

static void app_menu_drawer_home_delete(lv_event_t *event) {
  if (lv_event_get_target(event) == s_drawer_home) s_drawer_home = NULL;
}

static void app_menu_drawer_home_show(void) {
  if (s_drawer_home == NULL) {
    s_drawer_home = lv_obj_create(NULL);
    if (s_drawer_home == NULL) return;
    lv_obj_set_style_bg_color(s_drawer_home, lv_color_hex(0x0B1218), 0);
    lv_obj_set_style_bg_opa(s_drawer_home, LV_OPA_COVER, 0);
    lv_obj_clear_flag(s_drawer_home, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_event_cb(s_drawer_home, app_menu_drawer_home_delete,
                        LV_EVENT_DELETE, NULL);
  }
  lv_scr_load_anim(s_drawer_home, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);
}
#endif

/* ------------------------------------------------------------ app actions */

/* One drawer cell was tapped: run the app's own entry point, or - for an app
   that only offers a screen - load that screen through the pager. */
static void app_menu_cell_activate(const void *user_data) {
  const app_desc_t *desc = (const app_desc_t *)user_data;

  if (desc == NULL) return;
  g_app_menu_enter_tick = lv_tick_get();
  liot_trace("[menu] enter %s", desc->label);
  if (desc->enter != NULL) {
    /* The app owns the transition, so the menu records it here: only then can
       the back gesture find the leave hook that undoes enter(). */
    g_app_menu_current = desc;
    desc->enter();
    return;
  }
  /* The one-cell drawer sits on the home screen, so a screen-based app left
     earlier is still "current"; clear it so tapping its cell loads the page
     again instead of being treated as a no-op. Map mode keeps the old rule. */
  if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL &&
      desc == g_app_menu_current) {
    g_app_menu_current = NULL;
  }
  app_menu_show(desc);
}

#if APP_MENU_MAP_COMPILED
/* Shared menu entry point. Both map hotspots and the map Settings button go
   through app_menu_cell_activate() so a hotspot and a drawer cell cannot drift
   apart. System descriptors (Settings) are searched as well as g_app_descs. */
const app_desc_t *app_menu_find(const char *id) {
  unsigned int i;

  if (id == NULL) return NULL;
  for (i = 0; i < APP_MENU_ENTRY_COUNT; ++i) {
    const app_desc_t *desc = app_menu_desc_at(i);

    if (desc != NULL && desc->id != NULL && strcmp(desc->id, id) == 0) {
      return desc;
    }
  }
#if APP_MENU_SYSTEM_COUNT
  for (i = 0; i < APP_MENU_SYSTEM_COUNT; ++i) {
    const app_desc_t *desc = g_system_descs[i];

    if (desc != NULL && desc->id != NULL && strcmp(desc->id, id) == 0) {
      return desc;
    }
  }
#endif
  return NULL;
}

bool app_menu_launch(const char *id) {
  const app_desc_t *desc = app_menu_find(id);

  if (desc == NULL) return false;
  app_menu_cell_activate(desc);
  return true;
}
#endif

/* Leave the current page (if any) and show the home selected at runtime. */
void app_menu_go_home(void) {
  const app_desc_t *desc = g_app_menu_current;
  uint32_t t0 = lv_tick_get();
  bool shown = false;

  if (desc != NULL) {
    if (desc->leave != NULL) {
      liot_trace("[menu] leave %s", desc->label);
      desc->leave();
    }
    app_owner_release_all(desc->id);
  }
  g_app_menu_current = NULL;
#if APP_MENU_MAP_COMPILED
  if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP) {
    shown = board_map_show();
    if (!shown) liot_trace("[menu] board map show failed");
  }
#endif
#if APP_MENU_DRAWER_COMPILED
  if (!shown) {
    app_menu_drawer_home_show();
    app_menu_open_drawer_ex(false, desc);
    shown = true;
  }
#endif
  if (!shown) liot_trace("[menu] no home available");
  liot_trace("[menu] exit %s menu_ms=%u",
             desc != NULL ? desc->label : "?",
             (unsigned int)lv_tick_elaps(t0));
}

static void app_menu_back_exit(void) {
  app_menu_go_home();
}

/* --------------------------------------------------------- app back bind */

/* A swipe up on an app-owned page leaves the app: map mode shows the map, the
 * drawer returns to the one-cell drawer on that app's cell. The app's leave hook
 * does the stopping - the menu only navigates. The page's own handler is
 * registered first and keeps whatever it does; this one only acts on a top
 * swipe found either by LVGL's gesture detector or by the travel fallback. */
static lv_point_t s_back_press;
static bool s_back_moved;
static bool s_back_handled;


static void app_menu_back_event(lv_event_t *event) {
  lv_event_code_t code = lv_event_get_code(event);
  lv_indev_t *indev = lv_indev_get_act();
  lv_point_t point;

  if (code == LV_EVENT_PRESSED) {
    if (indev != NULL) lv_indev_get_point(indev, &s_back_press);
    s_back_moved = false;
    s_back_handled = false;
    return;
  }
  if (code == LV_EVENT_PRESSING) {
    if (indev == NULL) return;
    lv_indev_get_point(indev, &point);
    if (LV_ABS(point.x - s_back_press.x) >= APP_MENU_SWIPE_LIMIT ||
        LV_ABS(point.y - s_back_press.y) >= APP_MENU_SWIPE_LIMIT) {
      s_back_moved = true;
    }
    return;
  }
  if (code == LV_EVENT_GESTURE) {
    if (indev == NULL) return;
    if (!s_back_handled && lv_indev_get_gesture_dir(indev) == LV_DIR_TOP) {
      s_back_handled = true;
      lv_event_stop_bubbling(event);
      /* The finger is still down: swallow its release, or it becomes a click on
       * the screen that is coming in and launches something under the thumb. */
      lv_indev_wait_release(indev);
      app_menu_back_exit();
    }
    return;
  }
  if (code == LV_EVENT_RELEASED || code == LV_EVENT_PRESS_LOST) {
    if (s_back_moved && !s_back_handled && indev != NULL) {
      lv_indev_get_point(indev, &point);
      if (app_menu_gesture_dir_from_travel(s_back_press, point) == LV_DIR_TOP) {
        s_back_handled = true;
        app_menu_back_exit();
      }
    }
    s_back_moved = false;
    s_back_handled = false;
  }
}

/* A swipe that starts on a button belongs to the page, not to the button: the
 * back handler lives on the root, so the children have to bubble their events up
 * to it. Without this a drag from the play control clicked it (pausing the
 * player) instead of leaving the app. */
static void app_menu_back_bubble(lv_obj_t *obj) {
  uint32_t i;
  uint32_t count = lv_obj_get_child_cnt(obj);

  for (i = 0; i < count; ++i) {
    lv_obj_t *child = lv_obj_get_child(obj, i);

    if (child == NULL) continue;
    lv_obj_add_flag(child, LV_OBJ_FLAG_EVENT_BUBBLE);
    app_menu_back_bubble(child);
  }
}

void app_menu_page_shown(lv_obj_t *screen) {
  if (screen == NULL) return;
  /* A page whose root is not clickable would never be the gesture target: the
   * press would land on nothing. Marking it clickable makes the root the
   * fallback target for taps and swipes on its empty areas. */
  lv_obj_add_flag(screen, LV_OBJ_FLAG_CLICKABLE);
  app_menu_back_bubble(screen);
  lv_obj_remove_event_cb(screen, app_menu_back_event);
  lv_obj_add_event_cb(screen, app_menu_back_event, LV_EVENT_ALL, NULL);
  if (g_app_menu_current != NULL) {
    liot_trace("[menu] page_shown %s ms=%u", g_app_menu_current->label,
               g_app_menu_enter_tick != 0u
                   ? (unsigned int)lv_tick_elaps(g_app_menu_enter_tick)
                   : 0u);
    g_app_menu_enter_tick = 0u;
  } else {
    liot_trace("[menu] page_shown %p", screen);
  }
}

#if APP_MENU_DRAWER_COMPILED
bool app_menu_exit_to_drawer(void) {
  if (app_menu_icons_is_open()) return true;
  /* Legacy explicit drawer helper: only meaningful while one-cell is the
     selected home. Dual-home callers use app_menu_go_home(). */
  if (app_menu_home_mode_get() != APP_MENU_HOME_MODE_ONECELL) return false;
  app_menu_go_home();
  return true;
}
#endif

/* ---------------------------------------------------------- touch tracking */

static void app_menu_track_touch(lv_event_t *event) {
  lv_event_code_t code = lv_event_get_code(event);
  lv_indev_t *indev = lv_indev_get_act();
  lv_point_t point;
  if (code == LV_EVENT_PRESSED) {
    g_app_menu_long_press_tick = 0u;
    g_app_menu_long_press_consumed = false;
    g_app_menu_touch_moved = false;
    g_app_menu_gesture_handled = false;
    if (indev == NULL) return;
    lv_indev_get_point(indev, &g_app_menu_press_point);
  } else if (code == LV_EVENT_PRESSING && !g_app_menu_touch_moved &&
             indev != NULL) {
    lv_indev_get_point(indev, &point);
    if (LV_ABS(point.x - g_app_menu_press_point.x) >= APP_MENU_SWIPE_LIMIT ||
        LV_ABS(point.y - g_app_menu_press_point.y) >= APP_MENU_SWIPE_LIMIT) {
      g_app_menu_touch_moved = true;
      g_app_menu_long_press_tick = 0u;
    }
  }
}

static bool app_menu_click_suppressed(lv_event_t *event) {
  if (lv_event_get_code(event) == LV_EVENT_CLICKED && g_app_menu_touch_moved) {
    g_app_menu_touch_moved = false;
    return true;
  }
  if (lv_event_get_code(event) == LV_EVENT_CLICKED &&
      g_app_menu_long_press_consumed) {
    g_app_menu_long_press_consumed = false;
    return true;
  }
  return false;
}

static void app_menu_consume_gesture(lv_event_t *event) {
  lv_event_stop_bubbling(event);
  lv_event_stop_processing(event);
}

/* ---------------------------------------------------------- screen events */

/* One action per swipe, whatever detected it. */
static void app_menu_dispatch_dir(lv_dir_t dir, const app_desc_t *desc) {
#if APP_MENU_DRAWER_COMPILED
  /* The overlay owns the screen while it is up: steer the drawer, never the
     pager underneath it. */
  if (app_menu_icons_is_open()) {
    app_menu_icons_handle_gesture(dir);
    return;
  }
#endif

  switch (dir) {
  case LV_DIR_RIGHT:
  case LV_DIR_LEFT:
    /* Apps are picked in the menu, never swiped past: the horizontal axis only
       means something while the drawer is up. A sideways swipe on a page is not
       a command, and deliberately so - see
       docs/internal/plans/gesture_ux_plan.md. */
    break;
  case LV_DIR_TOP:
    /* Only from a settled screen: during a swap the old screen is on its way
       out and another load would be refused. */
    if (g_app_menu_state != APP_MENU_STATE_IDLE) break;
    /* Map home: the page_shown handler owns this gesture (leave hook + map).
       One-cell home: open the drawer without leaving the app. */
    if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP) break;
#if APP_MENU_DRAWER_COMPILED
    app_menu_open_drawer(desc);
#endif
    break;
  case LV_DIR_BOTTOM:
    /* Neither surface has a down gesture any more: map mode never did, and the
       drawer build is home itself, no posters to fall back to. */
    break;
  default:
    break;
  }
}

/* One swipe is one action. LVGL may deliver the same gesture twice, and the
   release fallback runs immediately after a gesture was handled, so drop an
   action that repeats the previous one at the same point. A genuinely new
   swipe lifts somewhere else, or later than this window. */
static bool app_menu_action_repeated(lv_point_t point) {
  if (g_app_menu_last_action_tick != 0u &&
      lv_tick_elaps(g_app_menu_last_action_tick) < APP_MENU_SWIPE_REPEAT_MS &&
      LV_ABS(point.x - g_app_menu_last_action_point.x) <=
          APP_MENU_SWIPE_REPEAT_PX &&
      LV_ABS(point.y - g_app_menu_last_action_point.y) <=
          APP_MENU_SWIPE_REPEAT_PX) {
    return true;
  }

  g_app_menu_last_action_point = point;
  g_app_menu_last_action_tick = lv_tick_get();
  return false;
}

/* LVGL only reports a gesture when its own limit and velocity are met; a slower
   or shorter swipe then produced nothing at all, because the click was already
   suppressed for having moved. Decide from the travel on release instead, so a
   deliberate swipe always has an outcome. */
static void app_menu_release_fallback(const app_desc_t *desc) {
  lv_indev_t *indev = lv_indev_get_act();
  lv_point_t point;
  lv_dir_t dir;

  if (indev == NULL) return;

  /* A gesture already handled this touch. */
  if (!g_app_menu_touch_moved || g_app_menu_gesture_handled) {
    g_app_menu_gesture_handled = false;
    return;
  }

  lv_indev_get_point(indev, &point);
  dir = app_menu_gesture_dir_from_travel(g_app_menu_press_point, point);
  if (app_menu_action_repeated(point)) return;

  g_app_menu_gesture_handled = false;
  if (dir != LV_DIR_NONE) app_menu_dispatch_dir(dir, desc);
}

static void app_menu_handle_gesture(lv_event_t *event,
                                    const app_desc_t *desc) {
  lv_indev_t *indev = lv_indev_get_act();
  lv_point_t point;
  lv_dir_t dir;

  if (indev == NULL) return;
  dir = lv_indev_get_gesture_dir(indev);
  liot_trace("[menu] screen gesture %s dir=%d",
             desc != NULL && desc->label != NULL ? desc->label : "?",
             (int)dir);
  lv_indev_get_point(indev, &point);

  /* LVGL reports the dominant direction, so a slightly slanted up or down swipe
     arrives as LEFT/RIGHT and pages instead of opening or closing the drawer.
     Let the larger axis win when it is clearly larger. */
  if (dir == LV_DIR_LEFT || dir == LV_DIR_RIGHT) {
    if (LV_ABS(point.y - g_app_menu_press_point.y) * 2 >
        LV_ABS(point.x - g_app_menu_press_point.x) * 3) {
      dir = (point.y < g_app_menu_press_point.y) ? LV_DIR_TOP : LV_DIR_BOTTOM;
    }
  }
  if (dir == LV_DIR_NONE) return;
  if (app_menu_action_repeated(point)) return;

  g_app_menu_gesture_handled = true;
  app_menu_dispatch_dir(dir, desc);
  app_menu_consume_gesture(event);
}

/* The menu-level guards for a long press, then the app's own action.  One app
   at a time declares long_press, so the guards live here and no app has to know
   about the swipe bookkeeping. */
static void app_menu_long_press(lv_event_t *event, const app_desc_t *desc) {
  lv_indev_t *indev = lv_indev_get_act();
  lv_obj_t *target = lv_event_get_target(event);

  if (g_app_menu_touch_moved || target != lv_event_get_current_target(event)) {
    return;
  }
  g_app_menu_long_press_consumed = true;
  g_app_menu_long_press_tick = lv_tick_get();
  if (indev != NULL) {
    lv_indev_reset(indev, target);
  } else {
    lv_indev_reset(NULL, target);
  }
  lv_event_stop_bubbling(event);
  lv_event_stop_processing(event);
  if (desc->long_press != NULL) desc->long_press(event);
}

static void app_menu_screen_event(lv_event_t *event) {
  const app_desc_t *desc = (const app_desc_t *)lv_event_get_user_data(event);
  lv_event_code_t code = lv_event_get_code(event);

  if (desc == NULL) return;

  app_menu_track_touch(event);
  if (app_menu_click_suppressed(event)) return;

  switch (code) {
  case LV_EVENT_CLICKED:
#if APP_MENU_DRAWER_COMPILED
    /* A tap that lands while the drawer is up belongs to the drawer. */
    if (app_menu_icons_is_open()) break;
#endif
    if (desc->long_press != NULL) {
      g_app_menu_long_press_tick = 0u;
      if (g_app_menu_long_press_consumed) {
        g_app_menu_long_press_consumed = false;
        liot_trace("[menu] %s click ignored after long press", desc->label);
        break;
      }
    }
    liot_trace("[menu] %s click", desc->label);
    if (desc->enter != NULL) {
      desc->enter();
    } else if (desc->screen != NULL) {
      app_menu_show(desc);
    }
    break;
  case LV_EVENT_LONG_PRESSED:
    /* Long-press actions belong to the map home; the one-cell home keeps its
       existing no-long-press behaviour. */
    if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP &&
        desc->long_press != NULL) {
      app_menu_long_press(event, desc);
    }
    break;
  case LV_EVENT_GESTURE:
    if (desc->long_press != NULL) {
      g_app_menu_long_press_tick = 0u;
      g_app_menu_long_press_consumed = false;
    }
    app_menu_handle_gesture(event, desc);
    break;
  case LV_EVENT_RELEASED:
  case LV_EVENT_PRESS_LOST:
    /* LVGL did not call the swipe a gesture; the finger has left the panel, so
       the travel is final and can still be acted on. */
    app_menu_release_fallback(desc);
    if (g_app_menu_long_press_tick != 0u &&
        lv_tick_elaps(g_app_menu_long_press_tick) >=
            APP_MENU_LONG_PRESS_GUARD_MS) {
      g_app_menu_long_press_tick = 0u;
    }
    break;
  default:
    break;
  }
}

/* ------------------------------------------------------ public entry points */

void app_menu_init(void) {
  liot_trace("[app_menu] init");
#if APP_LOCATION_EN
  liot_trace("[app_menu] location services lazy (start on page enter)");
#endif
#if defined(APP_MP3_HEADLESS_EN)
  /* Bench build: the player's engine is mounted (MP3_ENGINE_EN) and its audio
   * path is brought up by lvgl_port_after_first_frame(), but there is no page
   * and no menu cell. Nothing else is started here: the engine owns its tasks. */
  liot_trace("[app_menu] mp3 headless engine mounted, no page");
#endif
}

void app_menu_boot(void) {
  const app_desc_t *first;

  init_scr_del_flag(&guider_ui);
  init_keyboard(&guider_ui);

#if APP_MENU_HOME_PERSIST_EFFECTIVE
  app_menu_home_mode_load();
#endif

  if (APP_MENU_ENTRY_COUNT + APP_MENU_SYSTEM_COUNT == 0u) return;

  if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP) {
#if APP_MENU_MAP_COMPILED
    /* A map that cannot be built must not leave the panel blank. If the drawer
       is compiled (dual home) fall through to it; map-only keeps the legacy
       first-app fallback below. */
    if (board_map_show()) return;
    liot_trace("[menu] board map build failed\n");
#endif
  }

#if APP_MENU_DRAWER_COMPILED
  if (APP_MENU_ENTRY_COUNT > 0u) {
    first = app_menu_desc_at(0);
    if (first == NULL) return;
  }

  /* The one-cell home opens on the drawer immediately; no poster or watchface
     screen is created behind it, only a plain background. Opening without the
     fade makes the first painted frame the menu itself. */
  app_menu_drawer_home_show();
  g_app_menu_current = NULL;
  app_menu_open_drawer_ex(false, NULL);
#else
  /* Map-only fallback when the map surface could not be built. */
  first = app_menu_desc_at(0);
  if (first == NULL) return;
  app_menu_show(first);
  liot_trace("[menu] board map build failed; first app shown\n");
#endif
}

void app_menu_setup(lv_ui *ui) {
  (void)ui;
  app_menu_boot();
}

static void app_menu_bind_screen(lv_obj_t *screen, const app_desc_t *desc) {
  if (screen == NULL || desc == NULL) return;
  lv_obj_add_event_cb(screen, app_menu_screen_event, LV_EVENT_ALL,
                      (void *)desc);
}

void app_menu_bind_time(lv_ui *ui) {
#if APP_WATCHFACE_EN
  if (ui == NULL) return;
  app_menu_bind_screen(ui->time, app_time_desc());
#else
  (void)ui;
#endif
}

void app_menu_bind_baji(lv_ui *ui) {
#if APP_BAJI_EN
  if (ui == NULL) return;
  app_menu_bind_screen(ui->baji, app_baji_desc());
  /* The poster's unbind button moved to the Settings app; no poster is opened
     in the drawer product any more. */
#else
  (void)ui;
#endif
}

void app_menu_bind_attuition(lv_ui *ui) {
#if APP_ATTITUDE_EN
  if (ui == NULL) return;
  app_menu_bind_screen(ui->attuition, app_attitude_desc());
#else
  (void)ui;
#endif
}

void app_menu_bind_salary(lv_ui *ui) {
#if APP_SALARY_EN
  if (ui == NULL) return;
  app_menu_bind_screen(ui->salary, app_salary_desc());
#else
  (void)ui;
#endif
}

void app_menu_bind_positioning(lv_ui *ui) {
#if APP_LOCATION_EN
  if (ui == NULL) return;
  app_menu_bind_screen(ui->positioning, app_location_desc());
#else
  (void)ui;
#endif
}

void app_menu_bind_mp3(lv_ui *ui) {
#if APP_MP3_EN
  if (ui == NULL) return;
  app_menu_bind_screen(ui->mp3, app_mp3_desc());
#else
  (void)ui;
#endif
}
