#include "board_map_page.h"

#include <string.h>

#include "app_menu.h"
#include "board_map.h"
#include "board_map_img.h"
#if APP_MENU_HOME_DUAL_EFFECTIVE && APP_MENU_ICON_BITMAP_EN
#include "menu_icons.h"
#endif
#include "liot_os.h" /* UINT8/UINT32: liot_power.h assumes them */
#include "liot_power.h"
#include "liot_log.h"

#define BM_BG 0x0B1218
#define BM_PANEL 0x101A22
#define BM_HAIRLINE 0x22303C
#define BM_TEXT 0xF2F5F8
#define BM_TEXT_2 0x8A98A8
#define BM_ACCENT 0x00C2FF
#define BM_WARN 0xFFB020

#define BM_CARD_X 84
#define BM_CARD_Y 248
#define BM_CARD_W 192
#define BM_CARD_H 64

/* The home surface must keep long-press shutdown, and liot_pwrkey_callback_register
   is a single slot, so the map never registers a callback. It raises the shutdown
   threshold instead and samples the level: anything shorter than the threshold
   steps the cursor, anything at least that long never comes back here. */
#define BM_KEY_PERIOD_MS 30u
#define BM_KEY_LONG_MS 1500u
#define BM_KEY_FAULT_LIMIT 10u

/* The selected hotspot breathes so the eye finds it without a finger on the
   glass: 1200 ms per cycle (BM_T_BREATH in docs/board-map-ui-tech-spec), opacity
   100% -> 30% (deep enough that the dim half visibly recedes). A dark keyline
   under the accent lifts it off the bright base map. The level is quantised to
   ten buckets, so a style write - and the invalidation it causes - happens about
   eight times a second instead of thirty. Only the selected members are touched:
   their union boxes reach 75,660 px for audio, past the per-frame budget. */
#define BM_BLINK_PERIOD_MS 1200u
#define BM_BLINK_STEP_MS 33u
#define BM_BLINK_LEVELS 10u
#define BM_BLINK_OPA_MIN 77u /* 30% of LV_OPA_COVER; deepens the breath so the
                                dim half visibly recedes instead of hovering. */
/* Main stroke width. Pulsed +1 on the bright half of the breath at
   BOARD_MAP_MOTION >= 2, so a hot block reads thicker as well as brighter. */
#define BM_STROKE_W 3u
/* Dark keyline under the accent: same vertices, wider by this many px, so ~1 px
   of dark peeks each side and lifts the accent off a bright base map. Compiled
   at every motion level (contrast matters in the static build too). */
#define BM_KEYLINE_W 2u
/* Glow layer (S4), only compiled at BOARD_MAP_MOTION >= 3. A soft halo under the
   main stroke: 8<->12 px wide, 25%<->55% opaque, riding the same breath bucket. */
#define BM_GLOW_WIDTH_MIN 8u
#define BM_GLOW_WIDTH_MAX 12u
#define BM_GLOW_OPA_MIN ((LV_OPA_COVER * 25u) / 100u)
#define BM_GLOW_OPA_MAX ((LV_OPA_COVER * 55u) / 100u)

static lv_obj_t *s_screen;
#if APP_MENU_HOME_DUAL_EFFECTIVE && APP_SETTINGS_EN && APP_BOARD_MAP_SETTINGS_ICON_EN
static lv_obj_t *s_settings_btn;
#endif
static lv_obj_t *s_card;
static lv_obj_t *s_title;
static lv_obj_t *s_subtitle;
static lv_obj_t *s_lines[BOARD_MAP_MAX_TOTAL_MEMBERS];
static lv_obj_t *s_keyline[BOARD_MAP_MAX_MEMBERS]; /* dark backing under the accent */
#if BOARD_MAP_MOTION >= 3
static lv_obj_t *s_glow[BOARD_MAP_MAX_MEMBERS]; /* S4 halo pool, <= selected members */
#endif
static lv_point_t s_points[BOARD_MAP_MAX_TOTAL_MEMBERS][BOARD_MAP_MAX_POINTS + 1];
static const board_map_poly_t *s_member_poly[BOARD_MAP_MAX_TOTAL_MEMBERS];
static board_map_hitbox_t s_hitboxes[BOARD_MAP_MAX_TOTAL_MEMBERS];
static uint8_t s_hitbox_count;
static uint8_t s_selected;
static lv_timer_t *s_key_timer;
static board_map_key_t s_key;
static uint8_t s_key_faults;
static lv_timer_t *s_blink_timer;
static uint32_t s_blink_base; /* lv_tick_get() the current breath started at */
static uint8_t s_blink_level; /* opacity bucket, BM_BLINK_LEVELS-1 = brightest */

static void board_map_drop_refs(void) {
  uint8_t i;

  s_screen = NULL;
#if APP_MENU_HOME_DUAL_EFFECTIVE && APP_SETTINGS_EN && APP_BOARD_MAP_SETTINGS_ICON_EN
  s_settings_btn = NULL;
#endif
  s_card = NULL;
  s_title = NULL;
  s_subtitle = NULL;
  for (i = 0; i < BOARD_MAP_MAX_TOTAL_MEMBERS; ++i) {
    s_lines[i] = NULL;
    s_member_poly[i] = NULL;
  }
  for (i = 0; i < BOARD_MAP_MAX_MEMBERS; ++i) s_keyline[i] = NULL;
#if BOARD_MAP_MOTION >= 3
  for (i = 0; i < BOARD_MAP_MAX_MEMBERS; ++i) s_glow[i] = NULL;
#endif
}

/* One bucket of the breath, applied to the selected hotspot's members only. The
   colour stays as board_map_select() wrote it, so "not in this build" still reads
   as amber while it pulses. */
static void board_map_blink_apply(uint8_t level) {
  uint8_t i;
  lv_opa_t opa = (lv_opa_t)(BM_BLINK_OPA_MIN +
                            ((uint32_t)(LV_OPA_COVER - BM_BLINK_OPA_MIN) * level) /
                                (BM_BLINK_LEVELS - 1u));
  lv_coord_t width = (lv_coord_t)BM_STROKE_W;
#if BOARD_MAP_MOTION >= 2
  /* Width pulse shares the opacity bucket: the bright half of the cycle also
     thickens the outline, so the edge reads hotter, not only brighter.
     Compiled out below BOARD_MAP_MOTION 2, where the width stays at BM_STROKE_W. */
  width += (level >= (BM_BLINK_LEVELS / 2u) ? 1 : 0);
#endif

  for (i = 0; i < s_hitbox_count; ++i) {
    if (s_lines[i] == NULL || s_hitboxes[i].hotspot != s_selected) continue;
    lv_obj_set_style_line_opa(s_lines[i], opa, 0);
    lv_obj_set_style_line_width(s_lines[i], width, 0);
  }

  /* Dark keyline tracks the stroke width exactly (wider by BM_KEYLINE_W) so the
     dark margin stays a constant ~1 px each side through the pulse. Only the
     selection's slots are unhidden, so this writes at most BOARD_MAP_MAX_MEMBERS. */
  for (i = 0; i < BOARD_MAP_MAX_MEMBERS; ++i) {
    if (s_keyline[i] == NULL || lv_obj_has_flag(s_keyline[i], LV_OBJ_FLAG_HIDDEN)) continue;
    lv_obj_set_style_line_width(s_keyline[i], width + BM_KEYLINE_W, 0);
  }

#if BOARD_MAP_MOTION >= 3
  /* Halo follows the same bucket: widest and strongest at the peak. Only the
     selected hotspot's slots are unhidden, so the loop writes at most
     BOARD_MAP_MAX_MEMBERS lines and never touches a stale selection. */
  {
    lv_coord_t gw = (lv_coord_t)(BM_GLOW_WIDTH_MIN +
        (level * (BM_GLOW_WIDTH_MAX - BM_GLOW_WIDTH_MIN)) / (BM_BLINK_LEVELS - 1u));
    lv_opa_t gopa = (lv_opa_t)(BM_GLOW_OPA_MIN +
        ((uint32_t)(BM_GLOW_OPA_MAX - BM_GLOW_OPA_MIN) * level) / (BM_BLINK_LEVELS - 1u));
    for (i = 0; i < BOARD_MAP_MAX_MEMBERS; ++i) {
      if (s_glow[i] == NULL || lv_obj_has_flag(s_glow[i], LV_OBJ_FLAG_HIDDEN)) continue;
      lv_obj_set_style_line_width(s_glow[i], gw, 0);
      lv_obj_set_style_line_opa(s_glow[i], gopa, 0);
    }
  }
#endif
}

/* Keep one persistent outline per member. A hotspot such as power owns six
   disjoint blocks, so a single line object cannot draw it; hiding the rest is
   cheaper than rebuilding the pool on every tap. */
static void board_map_select(uint8_t hotspot) {
  const board_map_hotspot_t *h;
  uint8_t i;

  if (hotspot >= g_board_map_hotspot_count) return;
  h = &g_board_map_hotspots[hotspot];
  s_selected = hotspot;

  for (i = 0; i < s_hitbox_count; ++i) {
    lv_obj_t *line = s_lines[i];
    const board_map_poly_t *poly = s_member_poly[i];
    uint8_t p;

    if (line == NULL) continue;
    if (s_hitboxes[i].hotspot != hotspot || poly == NULL) {
      lv_obj_add_flag(line, LV_OBJ_FLAG_HIDDEN);
      continue;
    }

    for (p = 0; p < poly->count; ++p) {
      s_points[i][p].x = poly->pt[p][0];
      s_points[i][p].y = poly->pt[p][1];
    }
    /* lv_line does not close a path on its own. */
    s_points[i][poly->count].x = poly->pt[0][0];
    s_points[i][poly->count].y = poly->pt[0][1];

    lv_line_set_points(line, s_points[i], (uint16_t)(poly->count + 1u));
    lv_obj_set_style_line_color(
        line, lv_color_hex(h->launch_id != NULL ? BM_ACCENT : BM_WARN), 0);
    lv_obj_clear_flag(line, LV_OBJ_FLAG_HIDDEN);
  }

#if BOARD_MAP_MOTION >= 3
  /* Repoint the glow pool at the new selection's members, reusing the very same
     vertex array the main stroke just filled (s_points[i]); LVGL copies it into
     each glow line, so no second vertex buffer is prepared here. */
  {
    uint8_t gi = 0u;
    for (i = 0; i < s_hitbox_count && gi < BOARD_MAP_MAX_MEMBERS; ++i) {
      if (s_hitboxes[i].hotspot != hotspot || s_member_poly[i] == NULL) continue;
      lv_line_set_points(s_glow[gi], s_points[i],
                         (uint16_t)(s_member_poly[i]->count + 1u));
      lv_obj_set_style_line_color(
          s_glow[gi], lv_color_hex(h->launch_id != NULL ? BM_ACCENT : BM_WARN), 0);
      lv_obj_clear_flag(s_glow[gi], LV_OBJ_FLAG_HIDDEN);
      ++gi;
    }
    for (; gi < BOARD_MAP_MAX_MEMBERS; ++gi) {
      lv_obj_add_flag(s_glow[gi], LV_OBJ_FLAG_HIDDEN);
    }
  }
#endif

  /* Keyline reuses the vertex arrays the main-stroke loop just filled
     (s_points[i]); like the glow pool it is dense and hidden for any slot not
     part of the current selection. Colour is set once at create time (BM_BG). */
  {
    uint8_t ki = 0u;
    for (i = 0; i < s_hitbox_count && ki < BOARD_MAP_MAX_MEMBERS; ++i) {
      if (s_hitboxes[i].hotspot != hotspot || s_member_poly[i] == NULL) continue;
      lv_line_set_points(s_keyline[ki], s_points[i],
                         (uint16_t)(s_member_poly[i]->count + 1u));
      lv_obj_clear_flag(s_keyline[ki], LV_OBJ_FLAG_HIDDEN);
      ++ki;
    }
    for (; ki < BOARD_MAP_MAX_MEMBERS; ++ki) {
      lv_obj_add_flag(s_keyline[ki], LV_OBJ_FLAG_HIDDEN);
    }
  }

  if (s_title != NULL) lv_label_set_text(s_title, h->title);
  if (s_subtitle != NULL) lv_label_set_text(s_subtitle, h->subtitle);

  /* A new selection starts at the peak of the breath: the first frame after a tap
     or a key step is the brightest one, never a mid-cycle dim. */
  s_blink_base = lv_tick_get();
  s_blink_level = BM_BLINK_LEVELS - 1u;
  board_map_blink_apply(s_blink_level);
}

static void board_map_step(void) {
  uint8_t next = board_map_next(s_selected, g_board_map_hotspot_count);

  board_map_select(next);
  liot_trace("[map] key next idx=%u id=%s", (unsigned)next,
             g_board_map_hotspots[next].id);
}

/* Runs in the LVGL task, so a selection made here cannot race a tap. The poll
   stops whenever the map is not the screen in front: an app page owns the panel
   then, and the key belongs to that page or to the shutdown path. */
static void board_map_key_timer_cb(lv_timer_t *timer) {
  UINT8 level = LIOT_PWRKEY_FREERELEASE;
  board_map_key_event_e event;

  if (s_screen == NULL || !lv_obj_is_valid(s_screen) || lv_scr_act() != s_screen) {
    lv_timer_pause(timer);
    if (s_screen != NULL && !lv_obj_is_valid(s_screen)) board_map_drop_refs();
    return;
  }

  if (liot_get_pwrkey_status(&level) != LIOT_POWER_POWD_SUCCESS) {
    /* A read fault is treated as released; ten in a row stop the poll rather
       than letting a broken read keep stepping the cursor. */
    if (++s_key_faults >= BM_KEY_FAULT_LIMIT) {
      liot_trace("[map] pwrkey read failed %u times; cursor key off",
                 (unsigned)s_key_faults);
      lv_timer_pause(timer);
    }
    level = LIOT_PWRKEY_FREERELEASE;
  } else {
    s_key_faults = 0u;
  }

  event = board_map_key_feed(&s_key, level == LIOT_PWRKEY_PRESSED, lv_tick_get());
  if (event == BOARD_MAP_KEY_SHORT) {
    board_map_step();
  } else if (event == BOARD_MAP_KEY_LONG) {
    liot_trace("[map] pwrkey long: shutdown path");
  }
}

/* Runs in the LVGL task next to the key poll: one phase calculation plus a style
   write on at most BOARD_MAP_MAX_MEMBERS lines, no allocation. The screen check
   is the key poll's: when an app page owns the panel the map must not cost a
   redraw, and a deleted screen must not be touched at all. */
static void board_map_blink_timer_cb(lv_timer_t *timer) {
  int16_t phase;
  int16_t cosine;
  uint8_t level;

  if (s_screen == NULL || !lv_obj_is_valid(s_screen) || lv_scr_act() != s_screen) {
    lv_timer_pause(timer);
    return;
  }

  /* Degrees, not tenths: lv_trigo_sin() takes 0..360 and reduces modulo 360.
     cos() is 1 at t=0, so a selection resumed after an app closes is bright. */
  phase = (int16_t)(((lv_tick_get() - s_blink_base) % BM_BLINK_PERIOD_MS) * 360u /
                    BM_BLINK_PERIOD_MS);
  cosine = lv_trigo_cos(phase);
  level = (uint8_t)(((int32_t)(cosine + 32767) * (BM_BLINK_LEVELS - 1u)) / 65534);
  if (level == s_blink_level) return; /* same bucket: no style write, no invalidate */
  s_blink_level = level;
  board_map_blink_apply(level);
}

static void board_map_dispatch(uint8_t hotspot) {
  const board_map_hotspot_t *h = &g_board_map_hotspots[hotspot];

  liot_trace("[map] tap id=%s", h->id);
  if (h->launch_id == NULL) return;

  if (!app_menu_launch(h->launch_id)) {
    liot_trace("[map] launch miss id=%s", h->launch_id);
    if (s_subtitle != NULL) lv_label_set_text(s_subtitle, "Not in this build");
  }
}

#if APP_MENU_HOME_DUAL_EFFECTIVE
#if APP_SETTINGS_EN && APP_BOARD_MAP_SETTINGS_ICON_EN
static void board_map_settings_event_cb(lv_event_t *event)
{
  if (lv_event_get_code(event) != LV_EVENT_CLICKED) return;
  lv_event_stop_bubbling(event);
  if (!app_menu_launch("settings")) {
    liot_trace("[map] settings launch miss");
  }
}

static void board_map_build_settings_button(void)
{
  lv_obj_t *btn = lv_btn_create(s_screen);
#if APP_MENU_ICON_BITMAP_EN
  lv_obj_t *icon;
#else
  lv_obj_t *label;
#endif

  if (btn == NULL) return;
  lv_obj_remove_style_all(btn);
  /* Round-safe right-side gap (inside the 360 circle, clear of the card and
     the Audio/3-Axis hit boxes). */
  lv_obj_set_pos(btn, 282, 226);
  lv_obj_set_size(btn, 44, 44);
  lv_obj_set_style_radius(btn, LV_RADIUS_CIRCLE, 0);
  lv_obj_set_style_bg_color(btn, lv_color_hex(0x1B232E), 0);
  lv_obj_set_style_bg_opa(btn, LV_OPA_80, 0);
  lv_obj_set_style_border_color(btn, lv_color_hex(0x243241), 0);
  lv_obj_set_style_border_width(btn, 1, 0);
  lv_obj_set_style_border_opa(btn, LV_OPA_COVER, 0);
  lv_obj_set_style_pad_all(btn, 0, 0);
  lv_obj_clear_flag(btn, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_EVENT_BUBBLE);
  lv_obj_set_ext_click_area(btn, 5);
  lv_obj_add_event_cb(btn, board_map_settings_event_cb, LV_EVENT_CLICKED, NULL);
#if APP_MENU_ICON_BITMAP_EN
  icon = lv_img_create(btn);
  if (icon != NULL) {
    /* Same Settings artwork as the one-cell cell; show it at 40x40 inside the
       44x44 hit target without introducing a second asset. */
    lv_img_set_src(icon, &menu_icon_settings);
    lv_img_set_zoom(icon, 80);
    lv_obj_center(icon);
  }
#else
  label = lv_label_create(btn);
  if (label != NULL) {
    lv_label_set_text(label, LV_SYMBOL_SETTINGS);
    lv_obj_set_style_text_color(label, lv_color_hex(0xEAF1F8), 0);
    lv_obj_center(label);
  }
#endif
  lv_obj_move_foreground(btn);
  s_settings_btn = btn;
}
#endif /* APP_SETTINGS_EN */
#endif /* APP_MENU_HOME_DUAL_EFFECTIVE */

static void board_map_event_cb(lv_event_t *event) {
  lv_event_code_t code = lv_event_get_code(event);
  lv_indev_t *indev = lv_indev_get_act();
  lv_point_t point;
  int hit;

  if (code == LV_EVENT_SCREEN_LOADED) {
    if (s_key_timer != NULL) lv_timer_resume(s_key_timer);
    if (s_blink_timer != NULL) {
      /* Recompute the phase instead of catching up: coming back from an app shows
         a bright block, not the middle of a breath that ran while hidden. */
      s_blink_base = lv_tick_get();
      s_blink_level = BM_BLINK_LEVELS - 1u;
      board_map_blink_apply(s_blink_level);
      lv_timer_resume(s_blink_timer);
    }
    return;
  }

  if (code == LV_EVENT_SCREEN_UNLOADED) {
    if (s_key_timer != NULL) lv_timer_pause(s_key_timer);
    if (s_blink_timer != NULL) lv_timer_pause(s_blink_timer);
    return;
  }

  if (code == LV_EVENT_DELETE) {
    /* An app page deletes the map behind it; the timers must not touch the
       objects that are going away. */
    if (s_key_timer != NULL) lv_timer_pause(s_key_timer);
    if (s_blink_timer != NULL) lv_timer_pause(s_blink_timer);
    board_map_drop_refs();
    return;
  }

  if (code != LV_EVENT_CLICKED || indev == NULL) return;
  lv_indev_get_point(indev, &point);
  hit = board_map_hit(s_hitboxes, s_hitbox_count, (int16_t)point.x,
                      (int16_t)point.y);
  if (hit < 0) return;

  board_map_select((uint8_t)hit);
  board_map_dispatch((uint8_t)hit);
}

static void board_map_build_card(void) {
  lv_obj_t *bar;

  s_card = lv_obj_create(s_screen);
  lv_obj_remove_style_all(s_card);
  lv_obj_set_pos(s_card, BM_CARD_X, BM_CARD_Y);
  lv_obj_set_size(s_card, BM_CARD_W, BM_CARD_H);
  lv_obj_set_style_bg_color(s_card, lv_color_hex(BM_PANEL), 0);
  lv_obj_set_style_bg_opa(s_card, LV_OPA_90, 0);
  lv_obj_set_style_border_width(s_card, 1, 0);
  lv_obj_set_style_border_color(s_card, lv_color_hex(BM_HAIRLINE), 0);
  lv_obj_set_style_radius(s_card, 12, 0);
  lv_obj_clear_flag(s_card, LV_OBJ_FLAG_SCROLLABLE);

  bar = lv_obj_create(s_card);
  lv_obj_remove_style_all(bar);
  lv_obj_set_pos(bar, 4, 6);
  lv_obj_set_size(bar, 2, 18);
  lv_obj_set_style_bg_color(bar, lv_color_hex(BM_ACCENT), 0);
  lv_obj_set_style_bg_opa(bar, LV_OPA_COVER, 0);
  lv_obj_clear_flag(bar, LV_OBJ_FLAG_CLICKABLE);

  s_title = lv_label_create(s_card);
  lv_obj_set_pos(s_title, 12, 2);
  lv_obj_set_size(s_title, 168, 20);
  lv_label_set_long_mode(s_title, LV_LABEL_LONG_DOT);
  lv_obj_set_style_text_font(s_title, &lv_font_montserrat_16, 0);
  lv_obj_set_style_text_color(s_title, lv_color_hex(BM_TEXT), 0);
  lv_label_set_text(s_title, "Board map");

  s_subtitle = lv_label_create(s_card);
  lv_obj_set_pos(s_subtitle, 12, 24);
  lv_obj_set_size(s_subtitle, 168, 18);
  lv_label_set_long_mode(s_subtitle, LV_LABEL_LONG_DOT);
  lv_obj_set_style_text_font(s_subtitle, &lv_font_montserrat_14, 0);
  lv_obj_set_style_text_color(s_subtitle, lv_color_hex(BM_TEXT_2), 0);
  lv_label_set_text(s_subtitle, "Tap a block to open");

  {
    lv_obj_t *hint = lv_label_create(s_card);

    /* Footnote row starting at the card's left edge (x=4, aligned with the accent
       bar) rather than the x=12 text margin, since it has no bar beside it. Shifted
       left from the title's x=12 so it reads flush with the card border. One line,
       CLIP guarded; montserrat_10 keeps it visually secondary. Right edge lands at
       184 (4 + 180), an 8 px inset from the card's 192 width. */
    lv_obj_set_pos(hint, 4, 46);
    lv_obj_set_size(hint, 180, 14);
    lv_label_set_long_mode(hint, LV_LABEL_LONG_CLIP);
    lv_obj_set_style_text_align(hint, LV_TEXT_ALIGN_LEFT, 0);
    lv_obj_set_style_text_font(hint, &lv_font_montserrat_10, 0);
    lv_obj_set_style_text_color(hint, lv_color_hex(BM_TEXT_2), 0);
    lv_label_set_text(hint, "PWRKEY: long off | short next");
  }
}

bool board_map_page_create(void) {
  const uint8_t hotspot_count = g_board_map_hotspot_count;
  uint8_t h;
  uint8_t m;
  uint8_t n = 0u;
  lv_obj_t *image;

  if (s_screen != NULL && lv_obj_is_valid(s_screen)) return true;
  board_map_drop_refs();

  s_screen = lv_obj_create(NULL);
  if (s_screen == NULL) return false;

  lv_obj_clear_flag(s_screen, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_add_flag(s_screen, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_set_style_bg_color(s_screen, lv_color_hex(BM_BG), 0);
  lv_obj_set_style_bg_opa(s_screen, LV_OPA_COVER, 0);

  image = lv_img_create(s_screen);
  lv_img_set_src(image, &board_map_img);
  lv_obj_set_pos(image, 0, 0);
  lv_obj_clear_flag(image, LV_OBJ_FLAG_CLICKABLE);

  board_map_build_hitboxes(g_board_map_hotspots, hotspot_count, s_hitboxes,
                           &s_hitbox_count);

#if BOARD_MAP_MOTION >= 3
  /* Glow pool: the outermost soft halo, created before the keyline and main
     stroke so it sits beneath them (its outer ring, wider than the keyline, is
     what remains visible). Slots stay hidden until a selection. */
  for (m = 0; m < BOARD_MAP_MAX_MEMBERS; ++m) {
    lv_obj_t *g = lv_line_create(s_screen);
    if (g == NULL) break;
    lv_obj_set_pos(g, 0, 0);
    lv_obj_set_style_line_width(g, BM_GLOW_WIDTH_MIN, 0);
    lv_obj_set_style_line_color(g, lv_color_hex(BM_ACCENT), 0);
    lv_obj_set_style_line_opa(g, BM_GLOW_OPA_MIN, 0);
    lv_obj_set_style_line_rounded(g, true, 0);
    lv_obj_clear_flag(g, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(g, LV_OBJ_FLAG_HIDDEN);
    s_glow[m] = g;
  }
#endif

  /* Keyline pool (always compiled): a dark outline under the accent but above the
     glow, same vertices, wider by BM_KEYLINE_W so ~1 px of dark peeks each side
     and lifts the accent off a bright base. Created before the s_lines[] loop so
     the crisp stroke draws on top. Hidden until a selection. */
  for (m = 0; m < BOARD_MAP_MAX_MEMBERS; ++m) {
    lv_obj_t *k = lv_line_create(s_screen);
    if (k == NULL) break;
    lv_obj_set_pos(k, 0, 0);
    lv_obj_set_style_line_width(k, BM_STROKE_W + BM_KEYLINE_W, 0);
    lv_obj_set_style_line_color(k, lv_color_hex(BM_BG), 0);
    lv_obj_set_style_line_opa(k, LV_OPA_COVER, 0);
    lv_obj_set_style_line_rounded(k, true, 0);
    lv_obj_clear_flag(k, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(k, LV_OBJ_FLAG_HIDDEN);
    s_keyline[m] = k;
  }

  for (h = 0; h < hotspot_count; ++h) {
    for (m = 0; m < g_board_map_hotspots[h].member_count; ++m) {
      lv_obj_t *line;

      if (n >= BOARD_MAP_MAX_TOTAL_MEMBERS) break;
      line = lv_line_create(s_screen);
      lv_obj_set_pos(line, 0, 0);
      lv_obj_set_style_line_width(line, BM_STROKE_W, 0);
      lv_obj_set_style_line_color(line, lv_color_hex(BM_ACCENT), 0);
      lv_obj_set_style_line_opa(line, LV_OPA_COVER, 0);
      lv_obj_set_style_line_rounded(line, true, 0);
      lv_obj_clear_flag(line, LV_OBJ_FLAG_CLICKABLE);
      lv_obj_add_flag(line, LV_OBJ_FLAG_HIDDEN);
      s_lines[n] = line;
      s_member_poly[n] = &g_board_map_hotspots[h].poly[m];
      ++n;
    }
  }

  board_map_build_card();
#if APP_MENU_HOME_DUAL_EFFECTIVE && APP_SETTINGS_EN && APP_BOARD_MAP_SETTINGS_ICON_EN
  board_map_build_settings_button();
#endif

  lv_obj_add_event_cb(s_screen, board_map_event_cb, LV_EVENT_CLICKED, NULL);
  lv_obj_add_event_cb(s_screen, board_map_event_cb, LV_EVENT_SCREEN_LOADED, NULL);
  lv_obj_add_event_cb(s_screen, board_map_event_cb, LV_EVENT_SCREEN_UNLOADED, NULL);
  lv_obj_add_event_cb(s_screen, board_map_event_cb, LV_EVENT_DELETE, NULL);

  if (liot_pwrkey_shutdown_time_set(BM_KEY_LONG_MS) != LIOT_POWER_POWD_SUCCESS) {
    liot_trace("[map] pwrkey threshold kept at the base default");
  }
  board_map_key_reset(&s_key, BM_KEY_LONG_MS);
  s_key_faults = 0u;
  if (s_key_timer == NULL) {
    s_key_timer = lv_timer_create(board_map_key_timer_cb, BM_KEY_PERIOD_MS, NULL);
  }
  if (s_key_timer != NULL) {
    lv_timer_resume(s_key_timer);
  } else {
    liot_trace("[map] pwrkey poll not created; touch only");
  }

  if (BOARD_MAP_MOTION && s_blink_timer == NULL) {
    s_blink_timer = lv_timer_create(board_map_blink_timer_cb, BM_BLINK_STEP_MS, NULL);
  }
  if (s_blink_timer != NULL) {
    lv_timer_resume(s_blink_timer);
  } else if (BOARD_MAP_MOTION) {
    liot_trace("[map] blink timer not created; static highlight");
  }

  board_map_select(0u);
  liot_trace("[map] screen built hotspots=%u members=%u", hotspot_count,
             s_hitbox_count);
  return true;
}

lv_obj_t *board_map_page_screen(void) {
  if (s_screen != NULL && !lv_obj_is_valid(s_screen)) board_map_drop_refs();
  return s_screen;
}
