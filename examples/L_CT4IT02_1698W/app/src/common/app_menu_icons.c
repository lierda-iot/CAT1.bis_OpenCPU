/**
 * @file app_menu_icons.c
 * @brief One-cell icon drawer: overlay, tile, name, dots and cross-fade.
 *
 * Design notes:
 *  - The drawer is an overlay on lv_scr_act(), not a guider screen, so the
 *    poster pages, their swipe/click/long-press handlers and every app exit path
 *    stay untouched.
 *  - Only one cell is the focus.  A page change re-colours the tile and swaps two
 *    texts in the middle of a fade instead of sliding a 360 px strip: on this
 *    panel a full-screen frame costs ~89 ms, while a fade only dirties the
 *    tile (96x96), its two slivers and the name label (~300x30).
 *  - Two static slivers show the neighbours' colours and two chevrons page on a
 *    tap.  They cost no animation frame - they are redrawn in the same frame the
 *    cell already invalidates - and they answer the two complaints a one-cell
 *    menu earns: "I cannot tell there is more" and "I cannot swipe as well as
 *    I used to".
 *  - Paging wraps: the last cell is one step from the first, so with 14 apps the
 *    furthest one is 7 steps away instead of 13.
 *  - The cell follows the finger (LEFT = next cell).  There is no poster pager
 *    to match any more: a sideways swipe on a page is not a command, so the
 *    menu is the only place the horizontal axis means anything.
 *    APP_MENU_PAGER_FOLLOW_FINGER=0 restores the pre-2026-12-01 direction.
 *  - Open = swipe up on a page, close = swipe down inside the drawer.  Taps
 *    on the tile close the drawer and run the item's activate callback.
 */
#include "app_menu_icons.h"

#if !APP_MENU_ICONS_EN

bool app_menu_icons_open(const app_menu_icon_item_t *items, uint8_t count,
                         uint8_t page, bool fade) {
  (void)items;
  (void)count;
  (void)page;
  (void)fade;
  return false;
}

void app_menu_icons_close(void) {}

bool app_menu_icons_is_open(void) { return false; }

bool app_menu_icons_handle_gesture(lv_dir_t dir) {
  (void)dir;
  return false;
}

#else /* APP_MENU_ICONS_EN */

#include <stddef.h>
#include <string.h>

#include "app_menu_gesture.h"
#include "gui_guider.h"
#include "liot_log.h"
#include "lvgl.h"

#ifndef APP_MENU_DRAWER_CLOCK_EN
#define APP_MENU_DRAWER_CLOCK_EN 0
#endif

#if APP_MENU_DRAWER_CLOCK_EN
#include <stdio.h>
#include "app_time.h"
#endif

/* Panel geometry: the drawer is built for the 360x360 round panel. */
#define DRAWER_WIDTH 360
#define DRAWER_HEIGHT 360
#define DRAWER_BG_COLOR 0x0B1218
#define DRAWER_NAME_COLOR 0xF2F5F8
#define DRAWER_DOT_COLOR 0x53606E
/* The cell is 96 px and its neighbours peek in from both sides. One cell alone
 * on a 360 px disc gives no sense of what is left, and with up to 14 apps that
 * turns "switch app" into "swipe and hope". Two static
 * slivers cost no animation frame: they are drawn once per page change, in the
 * same frame the cell already invalidates. */
#define DRAWER_TILE_SIZE 128
#define DRAWER_TILE_TOP 80
#define DRAWER_PEEK_WIDTH 18
#define DRAWER_PEEK_HEIGHT 72
#define DRAWER_PEEK_GAP 10
#define DRAWER_PEEK_OPA_PCT 35
/* Tappable page arrows, outside the cell: a user who will not swipe can still move. */
#define DRAWER_ARROW_SIZE 34
#define DRAWER_ARROW_X 40
#define DRAWER_ARROW_BG 0x1B2836
#define DRAWER_NAME_WIDTH 300
#define DRAWER_NAME_TOP 224
#define DRAWER_DOTS_BOTTOM 16
#define DRAWER_DOT_SIZE 6
#define DRAWER_DOT_ACTIVE_WIDTH 14
#define DRAWER_DOT_GAP 6
/* Paging is an immediate swap: the cell follows the finger and the next cell is
   on screen in the same frame. A fade here read as lag on the 360x360 panel. */
#define DRAWER_FADE_OUT_MS 0
#define DRAWER_FADE_IN_MS 0
#define DRAWER_OPEN_FADE_MS 120
#if APP_MENU_DRAWER_CLOCK_EN
#define DRAWER_CLOCK_FONT (&lv_font_montserrat_16)
#define DRAWER_CLOCK_COLOR 0x9AA8B8
#define DRAWER_CLOCK_WIDTH 120
#define DRAWER_CLOCK_TOP 26
#define DRAWER_CLOCK_FALLBACK_MS 60000u
#define DRAWER_CLOCK_ALIGN_GUARD_MS 50u
#endif

typedef struct {
  lv_obj_t *overlay;
  lv_obj_t *tile;
  lv_obj_t *glyph;
#if APP_MENU_ICON_BITMAP_EN
  lv_obj_t *image;
#endif
  lv_obj_t *name;
#if APP_MENU_DRAWER_CLOCK_EN
  lv_obj_t *clock;
  lv_timer_t *clock_timer;
#endif
  lv_obj_t *peek[2]; /* 0 = left neighbour, 1 = right neighbour */
  lv_obj_t *arrow[2]; /* 0 = previous, 1 = next */
  lv_obj_t *dots_box;
  lv_obj_t *dots[APP_MENU_ICONS_MAX_ITEMS];
  app_menu_icon_item_t items[APP_MENU_ICONS_MAX_ITEMS];
  uint8_t count;
  uint8_t page;
  lv_point_t press;
  bool dragged;
  bool anim_busy;
  /* A gesture already acted on this touch, so the release travel must not. */
  bool gesture_seen;
} app_menu_drawer_t;

static app_menu_drawer_t g_drawer;

static void drawer_reset(void) { memset(&g_drawer, 0, sizeof(g_drawer)); }

/* ---------------------------------------------------------------- geometry */

/* Wrap a page index. The drawer never dead-ends: with 14 apps the furthest one
 * is 7 steps away instead of 13, and the arrows always do something. */
static uint8_t drawer_wrap(int page) {
  int count = (int)g_drawer.count;

  if (count <= 0) return 0u;
  page %= count;
  if (page < 0) page += count;
  return (uint8_t)page;
}

static lv_opa_t drawer_peek_opa(lv_opa_t cell_opa) {
  return (lv_opa_t)(((unsigned int)cell_opa * DRAWER_PEEK_OPA_PCT) / 100u);
}

static void drawer_apply_page(uint8_t page) {
  const app_menu_icon_item_t *item;
  uint8_t i;

  if (g_drawer.overlay == NULL || page >= g_drawer.count) return;
  item = &g_drawer.items[page];

  if (g_drawer.tile != NULL) {
    lv_obj_set_style_bg_color(g_drawer.tile, lv_color_hex(item->color), 0);
#if APP_MENU_ICON_BITMAP_EN
    lv_obj_set_style_bg_opa(g_drawer.tile,
                            item->image != NULL ? LV_OPA_TRANSP : LV_OPA_COVER, 0);
#endif
  }
  if (g_drawer.glyph != NULL) {
    lv_label_set_text(g_drawer.glyph, item->symbol);
    lv_obj_center(g_drawer.glyph);
#if APP_MENU_ICON_BITMAP_EN
    if (item->image != NULL) {
      lv_obj_add_flag(g_drawer.glyph, LV_OBJ_FLAG_HIDDEN);
    } else {
      lv_obj_clear_flag(g_drawer.glyph, LV_OBJ_FLAG_HIDDEN);
    }
#endif
  }
#if APP_MENU_ICON_BITMAP_EN
  if (g_drawer.image != NULL) {
    if (item->image != NULL) {
      lv_img_set_src(g_drawer.image, item->image);
      lv_obj_clear_flag(g_drawer.image, LV_OBJ_FLAG_HIDDEN);
    } else {
      lv_obj_add_flag(g_drawer.image, LV_OBJ_FLAG_HIDDEN);
    }
  }
#endif
  if (g_drawer.name != NULL) {
    lv_label_set_text(g_drawer.name, item->label);
  }

  /* The slivers carry the neighbours' colour only: a colour already tells
     "there is something that way", and a second icon would compete with the
     cell that is actually selected. */
  for (i = 0; i < 2u; ++i) {
    lv_obj_t *peek = g_drawer.peek[i];
    const app_menu_icon_item_t *neighbour;

    if (peek == NULL) continue;
    if (g_drawer.count < 2u) {
      lv_obj_add_flag(peek, LV_OBJ_FLAG_HIDDEN);
      continue;
    }
    lv_obj_clear_flag(peek, LV_OBJ_FLAG_HIDDEN);
    neighbour = &g_drawer.items[drawer_wrap((int)page + (i == 0u ? -1 : 1))];
    lv_obj_set_style_bg_color(peek, lv_color_hex(neighbour->color), 0);
  }

  for (i = 0; i < g_drawer.count; ++i) {
    lv_obj_t *dot = g_drawer.dots[i];
    bool active = (i == page);
    if (dot == NULL) continue;
    lv_obj_set_size(dot, active ? DRAWER_DOT_ACTIVE_WIDTH : DRAWER_DOT_SIZE,
                    DRAWER_DOT_SIZE);
    lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(
        dot, active ? lv_color_white() : lv_color_hex(DRAWER_DOT_COLOR), 0);
    lv_obj_set_style_bg_opa(dot, active ? LV_OPA_COVER : LV_OPA_70, 0);
  }
}

#if APP_MENU_DRAWER_CLOCK_EN
static void drawer_clock_stop(void)
{
  if (g_drawer.clock_timer != NULL) {
    lv_timer_del(g_drawer.clock_timer);
    g_drawer.clock_timer = NULL;
  }
  g_drawer.clock = NULL;
}

static void drawer_clock_read(char *buf, size_t len, uint32_t *wait_ms)
{
  liot_rtc_time_s tm;
  uint32_t seconds_to_next;

  if (buf == NULL || len < 6u || wait_ms == NULL) return;
  memset(&tm, 0, sizeof(tm));
  *wait_ms = DRAWER_CLOCK_FALLBACK_MS;
  if (!app_time_get_rtc_display(&tm) || tm.tm_hour > 23 || tm.tm_min > 59) {
    snprintf(buf, len, "--:--");
    return;
  }
  snprintf(buf, len, "%02u:%02u", (unsigned)tm.tm_hour, (unsigned)tm.tm_min);
  if (tm.tm_sec >= 0 && tm.tm_sec < 60) {
    seconds_to_next = (tm.tm_sec == 0u) ? 60u : (60u - (uint32_t)tm.tm_sec);
  } else {
    seconds_to_next = 60u;
  }
  *wait_ms = seconds_to_next * 1000u + DRAWER_CLOCK_ALIGN_GUARD_MS;
  if (*wait_ms > DRAWER_CLOCK_FALLBACK_MS) {
    *wait_ms = DRAWER_CLOCK_FALLBACK_MS;
  }
}

static void drawer_clock_timer_cb(lv_timer_t *timer)
{
  char buf[8];
  uint32_t wait_ms = DRAWER_CLOCK_FALLBACK_MS;
  const char *old_text;

  if (g_drawer.overlay == NULL || g_drawer.clock == NULL) return;
  drawer_clock_read(buf, sizeof(buf), &wait_ms);
  old_text = lv_label_get_text(g_drawer.clock);
  if (old_text == NULL || strcmp(old_text, buf) != 0) {
    lv_label_set_text(g_drawer.clock, buf);
  }
  lv_timer_set_period(timer, wait_ms);
  lv_timer_reset(timer);
}

static void drawer_clock_build(lv_obj_t *overlay)
{
  char buf[8];
  uint32_t wait_ms = DRAWER_CLOCK_FALLBACK_MS;
  lv_obj_t *clock;

  if (overlay == NULL) return;
  clock = lv_label_create(overlay);
  if (clock == NULL) return;
  g_drawer.clock = clock;
  lv_obj_set_width(clock, DRAWER_CLOCK_WIDTH);
  lv_obj_set_style_text_align(clock, LV_TEXT_ALIGN_CENTER, 0);
  lv_obj_set_style_text_font(clock, DRAWER_CLOCK_FONT, 0);
  lv_obj_set_style_text_color(clock, lv_color_hex(DRAWER_CLOCK_COLOR), 0);
  lv_obj_clear_flag(clock, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_align(clock, LV_ALIGN_TOP_MID, 0, DRAWER_CLOCK_TOP);
  drawer_clock_read(buf, sizeof(buf), &wait_ms);
  lv_label_set_text(clock, buf);
  g_drawer.clock_timer =
      lv_timer_create(drawer_clock_timer_cb, wait_ms, NULL);
}
#endif

/* ------------------------------------------------------------------- fades */

/* The glyph is a child of the tile, so LV_STYLE_OPA on the tile fades it too
   (lv_obj_get_style_opa_recursive); the name is a sibling and uses text_opa. */
static void drawer_fade_exec(void *var, int32_t value) {
  app_menu_drawer_t *drawer = (app_menu_drawer_t *)var;
  int32_t clamped = value < 0 ? 0 : (value > LV_OPA_COVER ? LV_OPA_COVER : value);
  lv_opa_t opa = (lv_opa_t)clamped;
  uint8_t i;

  if (drawer->tile != NULL) lv_obj_set_style_opa(drawer->tile, opa, 0);
  if (drawer->name != NULL) lv_obj_set_style_text_opa(drawer->name, opa, 0);
  /* The slivers fade with the cell, at their own lower level, so a page change
     does not leave two bright strips behind while the cell is dark. They are
     set from the cell opacity, never animated on their own. */
  for (i = 0; i < 2u; ++i) {
    if (drawer->peek[i] != NULL) {
      lv_obj_set_style_opa(drawer->peek[i], drawer_peek_opa(opa), 0);
    }
  }
}

static void drawer_fade_in_ready(lv_anim_t *anim) {
  (void)anim;
  g_drawer.anim_busy = false;
}

static void drawer_fade_out_ready(lv_anim_t *anim) {
  (void)anim;
  if (g_drawer.overlay == NULL) return;
  drawer_apply_page(g_drawer.page);

  lv_anim_t fade;
  lv_anim_init(&fade);
  lv_anim_set_var(&fade, &g_drawer);
  lv_anim_set_exec_cb(&fade, drawer_fade_exec);
  lv_anim_set_values(&fade, LV_OPA_TRANSP, LV_OPA_COVER);
  lv_anim_set_time(&fade, DRAWER_FADE_IN_MS);
  lv_anim_set_path_cb(&fade, lv_anim_path_ease_out);
  lv_anim_set_ready_cb(&fade, drawer_fade_in_ready);
  lv_anim_start(&fade);
}

static void drawer_start_fade(lv_opa_t from, lv_opa_t to, uint32_t time,
                              lv_anim_ready_cb_t ready_cb) {
  lv_anim_t fade;

  /* One fade at a time: a second anim on the same variable would fight it. */
  lv_anim_del(&g_drawer, drawer_fade_exec);

  lv_anim_init(&fade);
  lv_anim_set_var(&fade, &g_drawer);
  lv_anim_set_exec_cb(&fade, drawer_fade_exec);
  lv_anim_set_values(&fade, from, to);
  lv_anim_set_time(&fade, time);
  lv_anim_set_path_cb(&fade, lv_anim_path_ease_in_out);
  if (ready_cb != NULL) lv_anim_set_ready_cb(&fade, ready_cb);
  lv_anim_start(&fade);
}

/* --------------------------------------------------------------- navigation */

static void drawer_change_page(int delta) {
  uint8_t next;

  if (g_drawer.overlay == NULL || g_drawer.count == 0u) return;
  next = drawer_wrap((int)g_drawer.page + delta);
  if (next == g_drawer.page) return;

  g_drawer.page = next;
  /* A swipe that lands mid-fade used to be dropped, which reads as "the swipe
   * did nothing" during a fast page run. Finish the fade now and start the next
   * one: the page below has already changed. */
  if (g_drawer.anim_busy) {
    lv_anim_del(&g_drawer, drawer_fade_exec);
    g_drawer.anim_busy = false;
  }
  if (DRAWER_FADE_OUT_MS == 0u) {
    /* No fade: swap the cell in place, one frame. */
    drawer_apply_page(next);
    drawer_fade_exec(&g_drawer, LV_OPA_COVER);
    liot_trace("[menu] drawer page=%u %s", (unsigned int)next,
               g_drawer.items[next].label != NULL ? g_drawer.items[next].label
                                                  : "?");
    return;
  }
  g_drawer.anim_busy = true;
  drawer_start_fade(LV_OPA_COVER, LV_OPA_TRANSP, DRAWER_FADE_OUT_MS,
                    drawer_fade_out_ready);
}

void app_menu_icons_close(void) {
  lv_obj_t *overlay = g_drawer.overlay;

  if (overlay == NULL) return;

#if APP_MENU_DRAWER_CLOCK_EN
  drawer_clock_stop();
#endif
  /* Stop any running fade first: its callbacks test these pointers. */
  lv_anim_del(&g_drawer, NULL);
  drawer_reset();
  /* Close is called from the gesture handler, which runs inside LVGL's event
   * dispatch for the overlay's own children. Deleting it there would free the
   * objects the dispatch still holds, so defer the free by one task cycle. */
  if (lv_obj_is_valid(overlay)) lv_obj_del_async(overlay);
}

bool app_menu_icons_is_open(void) { return g_drawer.overlay != NULL; }

static bool drawer_dispatch_gesture(lv_dir_t dir) {
  switch (dir) {
  case LV_DIR_LEFT:
    /* The cell follows the finger, the way a scroll or a deck of cards does:
       moving the finger left brings the next cell in from the right. The
       reference implementation gets this for free from LV_SCROLL_SNAP; we page
       in discrete steps, so the mapping has to be spelled out.
       APP_MENU_PAGER_FOLLOW_FINGER=0 restores the old direction. */
#if APP_MENU_PAGER_FOLLOW_FINGER
    drawer_change_page(1);
#else
    drawer_change_page(-1);
#endif
    return true;
  case LV_DIR_RIGHT:
#if APP_MENU_PAGER_FOLLOW_FINGER
    drawer_change_page(-1);
#else
    drawer_change_page(1);
#endif
    return true;
  case LV_DIR_BOTTOM:
    /* No down gesture: the drawer is the home surface, there is nothing to
       fall back to. */
    return true;
  default:
    return false;
  }
}

bool app_menu_icons_handle_gesture(lv_dir_t dir) {
  if (g_drawer.overlay == NULL) return false;
  if (g_drawer.gesture_seen) return true;

  g_drawer.gesture_seen = true;
  return drawer_dispatch_gesture(dir);
}

/* ------------------------------------------------------------------ events */

static void drawer_activate_current(void) {
  void (*activate)(const void *user_data);
  const void *user_data;

  if (g_drawer.page >= g_drawer.count) return;
  liot_trace("[menu] drawer tap page=%u %s", (unsigned int)g_drawer.page,
             g_drawer.items[g_drawer.page].label != NULL
                 ? g_drawer.items[g_drawer.page].label
                 : "?");
  activate = g_drawer.items[g_drawer.page].activate;
  user_data = g_drawer.items[g_drawer.page].user_data;

  app_menu_icons_close();
  if (activate != NULL) activate(user_data);
}

static void drawer_delete_cb(lv_event_t *event) {
  if (lv_event_get_code(event) != LV_EVENT_DELETE) return;
  if (lv_event_get_target(event) == g_drawer.overlay) {
#if APP_MENU_DRAWER_CLOCK_EN
    drawer_clock_stop();
#endif
    drawer_reset();
  }
}

/* Press tracking must run for the tile too: events go to the object under the
   finger, so a swipe that starts on the tile never reaches the overlay. */
static void drawer_track_press(lv_event_t *event) {
  lv_event_code_t code = lv_event_get_code(event);
  lv_indev_t *indev;

  if (code != LV_EVENT_PRESSED && code != LV_EVENT_PRESSING &&
      code != LV_EVENT_RELEASED && code != LV_EVENT_PRESS_LOST &&
      code != LV_EVENT_GESTURE) {
    /* Ignore non-touch events before querying the active input device. */
    return;
  }
  if (code == LV_EVENT_GESTURE) return;
  indev = lv_indev_get_act();
  if (code == LV_EVENT_PRESSED) {
    g_drawer.dragged = false;
    g_drawer.gesture_seen = false;
    if (indev != NULL) lv_indev_get_point(indev, &g_drawer.press);
  } else if (code == LV_EVENT_PRESSING && !g_drawer.dragged && indev != NULL) {
    lv_point_t point;
    lv_indev_get_point(indev, &point);
    if (LV_ABS(point.x - g_drawer.press.x) >= APP_MENU_SWIPE_LIMIT ||
        LV_ABS(point.y - g_drawer.press.y) >= APP_MENU_SWIPE_LIMIT) {
      g_drawer.dragged = true;
    }
  } else if (code == LV_EVENT_RELEASED || code == LV_EVENT_PRESS_LOST) {
    /* LVGL may report no gesture for a slow or short swipe; the finger is off
       the panel now, so the travel is final and can still be acted on. */
    if (g_drawer.dragged && !g_drawer.gesture_seen) {
      g_drawer.gesture_seen = true;
      if (indev != NULL) {
        lv_point_t point;
        lv_dir_t dir;

        lv_indev_get_point(indev, &point);
        dir = app_menu_gesture_dir_from_travel(g_drawer.press, point);
        if (dir != LV_DIR_NONE) drawer_dispatch_gesture(dir);
      }
    }
    g_drawer.dragged = false;
  }
}

static void drawer_tile_event_cb(lv_event_t *event) {
  lv_event_code_t code = lv_event_get_code(event);

  drawer_track_press(event);
  if (code != LV_EVENT_CLICKED) return;
  /* A swipe that started on the tile must never turn into a tap on it (that
     closed the drawer and opened the app on a downward swipe). */
  if (g_drawer.dragged || g_drawer.gesture_seen || g_drawer.anim_busy) {
    g_drawer.dragged = false;
    return;
  }
  drawer_activate_current();
}

/* A tap on an arrow is one page. The arrows sit outside the cell, so they never
 * compete with "tap the cell to open the app"; a swipe that starts on one still
 * bubbles its gesture to the overlay (LV_OBJ_FLAG_GESTURE_BUBBLE) and pages. */
static void drawer_arrow_event_cb(lv_event_t *event) {
  int delta = (int)(intptr_t)lv_event_get_user_data(event);
  lv_event_code_t code = lv_event_get_code(event);

  /* Track presses here too: a tap on an arrow starts on the arrow, so without
     this the overlay never sees PRESSED and the previous touch's gesture_seen
     would keep blocking the arrow. */
  drawer_track_press(event);
  if (code != LV_EVENT_CLICKED) return;
  if (g_drawer.dragged || g_drawer.gesture_seen || g_drawer.anim_busy) {
    g_drawer.dragged = false;
    return;
  }
  drawer_change_page(delta);
}

static void drawer_overlay_event_cb(lv_event_t *event) {
  lv_event_code_t code = lv_event_get_code(event);
  lv_indev_t *indev;

  drawer_track_press(event);
  if (code != LV_EVENT_GESTURE) return;
  indev = lv_indev_get_act();

  switch (code) {
  case LV_EVENT_GESTURE:
    if (g_drawer.gesture_seen) break;
    g_drawer.gesture_seen = true;
    if (indev != NULL) {
      lv_point_t point;
      lv_dir_t dir;

      lv_indev_get_point(indev, &point);
      dir = app_menu_gesture_dir_from_travel(g_drawer.press, point);
      liot_trace("[menu] overlay gesture dir=%d", (int)dir);
      if (dir != LV_DIR_NONE) drawer_dispatch_gesture(dir);
    }
    lv_event_stop_bubbling(event);
    break;
  default:
    break;
  }
}

/* ------------------------------------------------------------------- build */

static void drawer_build_dots(lv_obj_t *overlay) {
  uint8_t i;

  g_drawer.dots_box = lv_obj_create(overlay);
  if (g_drawer.dots_box == NULL) return;
  lv_obj_set_size(g_drawer.dots_box, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
  lv_obj_set_style_bg_opa(g_drawer.dots_box, LV_OPA_TRANSP, 0);
  lv_obj_set_style_border_width(g_drawer.dots_box, 0, 0);
  lv_obj_set_style_pad_all(g_drawer.dots_box, 0, 0);
  lv_obj_set_style_pad_column(g_drawer.dots_box, DRAWER_DOT_GAP, 0);
  lv_obj_set_flex_flow(g_drawer.dots_box, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(g_drawer.dots_box, LV_FLEX_ALIGN_CENTER,
                        LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_clear_flag(g_drawer.dots_box, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_clear_flag(g_drawer.dots_box, LV_OBJ_FLAG_CLICKABLE);

  for (i = 0; i < g_drawer.count; ++i) {
    lv_obj_t *dot = lv_obj_create(g_drawer.dots_box);
    if (dot == NULL) break;
    g_drawer.dots[i] = dot;
    lv_obj_set_size(dot, DRAWER_DOT_SIZE, DRAWER_DOT_SIZE);
    lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_border_width(dot, 0, 0);
    lv_obj_set_style_bg_color(dot, lv_color_hex(DRAWER_DOT_COLOR), 0);
    lv_obj_set_style_bg_opa(dot, LV_OPA_70, 0);
    lv_obj_clear_flag(dot, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_clear_flag(dot, LV_OBJ_FLAG_CLICKABLE);
  }

  /* A single page has nothing to indicate. */
  if (g_drawer.count > 1u) {
    lv_obj_align(g_drawer.dots_box, LV_ALIGN_BOTTOM_MID, 0,
                 -DRAWER_DOTS_BOTTOM);
  } else {
    lv_obj_add_flag(g_drawer.dots_box, LV_OBJ_FLAG_HIDDEN);
  }
}

static void drawer_build_arrows(lv_obj_t *overlay);

static bool drawer_build(void) {
  lv_obj_t *overlay;
  lv_obj_t *tile;
  lv_obj_t *glyph;
#if APP_MENU_ICON_BITMAP_EN
  lv_obj_t *image;
#endif
  lv_obj_t *name;
  uint8_t i;

  overlay = lv_obj_create(lv_scr_act());
  if (overlay == NULL) return false;

  g_drawer.overlay = overlay;
  lv_obj_set_size(overlay, DRAWER_WIDTH, DRAWER_HEIGHT);
  lv_obj_set_pos(overlay, 0, 0);
  lv_obj_clear_flag(overlay, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_style_radius(overlay, 0, 0);
  lv_obj_set_style_border_width(overlay, 0, 0);
  lv_obj_set_style_pad_all(overlay, 0, 0);
  lv_obj_set_style_bg_color(overlay, lv_color_hex(DRAWER_BG_COLOR), 0);
  lv_obj_set_style_bg_opa(overlay, LV_OPA_COVER, 0);
  lv_obj_add_event_cb(overlay, drawer_overlay_event_cb, LV_EVENT_ALL, NULL);
  lv_obj_add_event_cb(overlay, drawer_delete_cb, LV_EVENT_DELETE, NULL);

  /* Neighbour slivers first, so the cell is painted over them and the arrows
     over both. */
  for (i = 0; i < 2u; ++i) {
    lv_obj_t *peek = lv_obj_create(overlay);

    if (peek == NULL) return false;
    g_drawer.peek[i] = peek;
    lv_obj_set_size(peek, DRAWER_PEEK_WIDTH, DRAWER_PEEK_HEIGHT);
    lv_obj_set_pos(peek,
                   i == 0u ? (DRAWER_WIDTH - DRAWER_TILE_SIZE) / 2 -
                                 DRAWER_PEEK_GAP - DRAWER_PEEK_WIDTH
                           : (DRAWER_WIDTH + DRAWER_TILE_SIZE) / 2 +
                                 DRAWER_PEEK_GAP,
                   DRAWER_TILE_TOP + (DRAWER_TILE_SIZE - DRAWER_PEEK_HEIGHT) / 2);
    lv_obj_clear_flag(peek, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_clear_flag(peek, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_radius(peek, DRAWER_PEEK_WIDTH / 2, 0);
    lv_obj_set_style_border_width(peek, 0, 0);
    lv_obj_set_style_pad_all(peek, 0, 0);
    lv_obj_set_style_bg_color(peek, lv_color_hex(DRAWER_DOT_COLOR), 0);
    lv_obj_set_style_bg_opa(peek, LV_OPA_COVER, 0);
    lv_obj_set_style_opa(peek, drawer_peek_opa(LV_OPA_COVER), 0);
  }

  tile = lv_obj_create(overlay);
  if (tile == NULL) return false;
  g_drawer.tile = tile;
  lv_obj_set_size(tile, DRAWER_TILE_SIZE, DRAWER_TILE_SIZE);
  lv_obj_set_pos(tile, (DRAWER_WIDTH - DRAWER_TILE_SIZE) / 2, DRAWER_TILE_TOP);
  lv_obj_clear_flag(tile, LV_OBJ_FLAG_SCROLLABLE);
  /* Swipes that start on the tile still page; the overlay handles them. */
  lv_obj_add_flag(tile, LV_OBJ_FLAG_GESTURE_BUBBLE);
  lv_obj_set_style_radius(tile, LV_RADIUS_CIRCLE, 0);
  lv_obj_set_style_border_width(tile, 0, 0);
  lv_obj_set_style_pad_all(tile, 0, 0);
  lv_obj_set_style_bg_color(tile, lv_color_hex(0x2B6CB0), 0);
  lv_obj_set_style_bg_opa(tile, LV_OPA_COVER, 0);
  lv_obj_add_event_cb(tile, drawer_tile_event_cb, LV_EVENT_ALL, NULL);

  glyph = lv_label_create(tile);
  if (glyph == NULL) return false;
  g_drawer.glyph = glyph;
  lv_label_set_text(glyph, "");
  lv_obj_set_style_text_font(glyph, &lv_font_montserrat_48, 0);
  lv_obj_set_style_text_color(glyph, lv_color_white(), 0);
  lv_obj_clear_flag(glyph, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_center(glyph);

#if APP_MENU_ICON_BITMAP_EN
  image = lv_img_create(tile);
  if (image == NULL) return false;
  g_drawer.image = image;
  lv_obj_clear_flag(image, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_add_flag(image, LV_OBJ_FLAG_HIDDEN);
  lv_obj_center(image);
#endif

  name = lv_label_create(overlay);
  if (name == NULL) return false;
  g_drawer.name = name;
  lv_label_set_text(name, "");
  lv_obj_set_width(name, DRAWER_NAME_WIDTH);
  lv_obj_set_style_text_align(name, LV_TEXT_ALIGN_CENTER, 0);
  lv_obj_set_style_text_font(name, &lv_font_montserratMedium_23, 0);
  lv_obj_set_style_text_color(name, lv_color_hex(DRAWER_NAME_COLOR), 0);
  lv_obj_align(name, LV_ALIGN_TOP_MID, 0, DRAWER_NAME_TOP);
  lv_obj_clear_flag(name, LV_OBJ_FLAG_CLICKABLE);

  drawer_build_arrows(overlay);
  drawer_build_dots(overlay);
#if APP_MENU_DRAWER_CLOCK_EN
  drawer_clock_build(overlay);
#endif
  lv_obj_update_layout(overlay);
  return true;
}

/* Two tappable chevrons outside the cell. A user who will not (or cannot) swipe
 * still gets to the next app; with wrap-around they are meaningful on every
 * page, so they never need to be disabled. */
static void drawer_build_arrows(lv_obj_t *overlay) {
  static const char *const symbols[2] = {LV_SYMBOL_LEFT, LV_SYMBOL_RIGHT};
  uint8_t i;

  /* Arrows are off by default (drawer 2026-12-15): a swipe that started on an
     arrow area was being swallowed on some backing screens, and the product
     gesture is the swipe itself. Kept for a future opt-in. */
  (void)overlay;
  (void)symbols;
  if (true) return;

  if (g_drawer.count < 2u) return;

  for (i = 0; i < 2u; ++i) {
    lv_obj_t *arrow = lv_obj_create(overlay);
    lv_obj_t *glyph;

    if (arrow == NULL) return;
    g_drawer.arrow[i] = arrow;
    lv_obj_set_size(arrow, DRAWER_ARROW_SIZE, DRAWER_ARROW_SIZE);
    lv_obj_set_pos(arrow,
                   i == 0u ? DRAWER_ARROW_X
                           : DRAWER_WIDTH - DRAWER_ARROW_X - DRAWER_ARROW_SIZE,
                   DRAWER_TILE_TOP + (DRAWER_TILE_SIZE - DRAWER_ARROW_SIZE) / 2);
    lv_obj_clear_flag(arrow, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_radius(arrow, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_border_width(arrow, 0, 0);
    lv_obj_set_style_pad_all(arrow, 0, 0);
    lv_obj_set_style_bg_color(arrow, lv_color_hex(DRAWER_ARROW_BG), 0);
    lv_obj_set_style_bg_opa(arrow, LV_OPA_60, 0);
    /* A swipe that starts on an arrow still pages: bubble the gesture to the
       overlay, which owns the swipe handling. */
    lv_obj_add_flag(arrow, LV_OBJ_FLAG_GESTURE_BUBBLE);
    lv_obj_add_event_cb(arrow, drawer_arrow_event_cb, LV_EVENT_ALL,
                        (void *)(intptr_t)(i == 0u ? -1 : 1));

    glyph = lv_label_create(arrow);
    if (glyph == NULL) continue;
    lv_label_set_text(glyph, symbols[i]);
    lv_obj_set_style_text_font(glyph, &lv_font_montserrat_16, 0);
    lv_obj_set_style_text_color(glyph, lv_color_hex(DRAWER_NAME_COLOR), 0);
    lv_obj_clear_flag(glyph, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(glyph);
  }
}

bool app_menu_icons_open(const app_menu_icon_item_t *items, uint8_t count,
                         uint8_t page, bool fade) {
  if (items == NULL || count == 0u || count > APP_MENU_ICONS_MAX_ITEMS) {
    return false;
  }
  if (g_drawer.overlay != NULL) return true;

  drawer_reset();
  memcpy(g_drawer.items, items, sizeof(g_drawer.items[0]) * count);
  g_drawer.count = count;
  g_drawer.page = (page < count) ? page : 0u;

  if (!drawer_build()) {
    lv_obj_t *overlay = g_drawer.overlay;
    drawer_reset();
    if (overlay != NULL && lv_obj_is_valid(overlay)) lv_obj_del(overlay);
    return false;
  }

  drawer_apply_page(g_drawer.page);

  if (fade) {
    /* The backdrop paints in one full-screen frame; only the cell fades in. */
    drawer_fade_exec(&g_drawer, LV_OPA_TRANSP);
    g_drawer.anim_busy = true;
    drawer_start_fade(LV_OPA_TRANSP, LV_OPA_COVER, DRAWER_OPEN_FADE_MS,
                      drawer_fade_in_ready);
  } else {
    /* Boot path: the frame that is about to be painted is the menu itself, so
       the cell starts fully visible instead of fading over an empty overlay. */
    drawer_fade_exec(&g_drawer, LV_OPA_COVER);
    g_drawer.anim_busy = false;
  }
  liot_trace("[menu] icon drawer open count=%d page=%d\n", (int)count,
             (int)g_drawer.page);
  return true;
}

#endif /* APP_MENU_ICONS_EN */
