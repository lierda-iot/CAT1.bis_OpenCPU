/**
 * @file explore_page.c
 * @brief Explore page: one full-screen card with a fixed static QR code.
 *
 * The page is a read-only drawer entry: no timers, tasks, network calls or
 * dynamic binding state.  The fixed URL is encoded once when the page is
 * created; the menu's page_shown handler owns the up-swipe exit.
 */
#include "explore_page.h"

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "app_menu.h"
#include "liot_log.h"
#include "lvgl.h"

#define EXPLORE_PAGE_WIDTH 360
#define EXPLORE_PAGE_HEIGHT 360
#define EXPLORE_BG_COLOR 0x000000
#define EXPLORE_TITLE_COLOR 0xEAF1F8
#define EXPLORE_HINT_COLOR 0x8A98A8
#define EXPLORE_QR_SIZE 180
#define EXPLORE_CARD_SIZE 216

static lv_obj_t *s_explore_screen;
static bool s_explore_qr_ok;

/* Keep gestures reaching the screen handler from every child, including the
   QR canvas and the white card.  The menu's own bubble helper covers events;
   gestures need the matching gesture flag on each child. */
static void explore_enable_gesture_bubble(lv_obj_t *obj) {
  uint32_t i;
  uint32_t count;

  if (obj == NULL) return;
  count = lv_obj_get_child_cnt(obj);
  for (i = 0; i < count; ++i) {
    lv_obj_t *child = lv_obj_get_child(obj, i);

    if (child == NULL) continue;
    lv_obj_add_flag(child, LV_OBJ_FLAG_EVENT_BUBBLE |
                               LV_OBJ_FLAG_GESTURE_BUBBLE);
    explore_enable_gesture_bubble(child);
  }
}

static void explore_page_build(void) {
  lv_obj_t *scr;
  lv_obj_t *title;
  lv_obj_t *card;
  lv_obj_t *hint;
  lv_obj_t *qr = NULL;
  bool qr_ok = false;

  scr = lv_obj_create(NULL);
  if (scr == NULL) {
    liot_trace("[explore] screen alloc failed\n");
    return;
  }
  s_explore_screen = scr;
  lv_obj_set_size(scr, EXPLORE_PAGE_WIDTH, EXPLORE_PAGE_HEIGHT);
  lv_obj_set_style_bg_color(scr, lv_color_hex(EXPLORE_BG_COLOR), 0);
  lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
  lv_obj_clear_flag(scr, LV_OBJ_FLAG_SCROLLABLE);

  title = lv_label_create(scr);
  if (title != NULL) {
    lv_label_set_text(title, "Explore");
    lv_obj_set_style_text_color(title, lv_color_hex(EXPLORE_TITLE_COLOR), 0);
    lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 24);
  }

  card = lv_obj_create(scr);
  if (card != NULL) {
    lv_obj_set_size(card, EXPLORE_CARD_SIZE, EXPLORE_CARD_SIZE);
    lv_obj_align(card, LV_ALIGN_CENTER, 0, -6);
    lv_obj_set_style_bg_color(card, lv_color_hex(0xFFFFFF), 0);
    lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(card, 0, 0);
    lv_obj_set_style_radius(card, 8, 0);
    lv_obj_set_style_pad_all(card, 0, 0);
    lv_obj_clear_flag(card, LV_OBJ_FLAG_SCROLLABLE);

#if defined(LV_USE_QRCODE) && LV_USE_QRCODE
    qr = lv_qrcode_create(card, EXPLORE_QR_SIZE, lv_color_black(),
                          lv_color_white());
    if (qr != NULL) {
      lv_obj_set_style_border_color(qr, lv_color_hex(0xFFFFFF), 0);
      lv_obj_set_style_border_width(qr, 5, 0);
      lv_obj_set_style_bg_color(qr, lv_color_hex(0xFFFFFF), 0);
      lv_obj_set_style_bg_opa(qr, LV_OPA_COVER, 0);
      lv_obj_clear_flag(qr, LV_OBJ_FLAG_SCROLLABLE);
      if (lv_qrcode_update(qr, EXPLORE_QR_URL,
                           (uint32_t)strlen(EXPLORE_QR_URL)) == LV_RES_OK) {
        lv_obj_center(qr);
        qr_ok = true;
      } else {
        lv_obj_add_flag(qr, LV_OBJ_FLAG_HIDDEN);
        liot_trace("[explore] qr update failed\n");
      }
    }
#endif
    if (!qr_ok) {
      lv_obj_t *fail = lv_label_create(card);

      if (fail != NULL) {
        lv_label_set_text(fail, "QR unavailable");
        lv_obj_set_style_text_color(fail, lv_color_hex(0x111111), 0);
        lv_obj_center(fail);
      }
    }
  }

  hint = lv_label_create(scr);
  if (hint != NULL) {
    lv_label_set_text(hint, "Scan to open GitHub");
    lv_obj_set_style_text_color(hint, lv_color_hex(EXPLORE_HINT_COLOR), 0);
    lv_obj_align(hint, LV_ALIGN_BOTTOM_MID, 0, -22);
  }

  s_explore_qr_ok = qr_ok;
  lv_scr_load_anim(scr, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
  app_menu_page_shown(scr);
  explore_enable_gesture_bubble(scr);
  liot_trace("[explore] page shown qr=%d\n", qr_ok ? 1 : 0);
}

void explore_page_enter(void) {
  if (s_explore_screen != NULL) {
    lv_scr_load_anim(s_explore_screen, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
    app_menu_page_shown(s_explore_screen);
    explore_enable_gesture_bubble(s_explore_screen);
    liot_trace("[explore] page shown qr=%d\n", s_explore_qr_ok ? 1 : 0);
    return;
  }
  explore_page_build();
}

static void explore_page_enter_async_cb(void *arg) {
  (void)arg;
  explore_page_enter();
}

void explore_page_enter_async(void) {
  (void)lv_async_call(explore_page_enter_async_cb, NULL);
}

void explore_page_leave(void) {
  lv_obj_t *scr = s_explore_screen;

  s_explore_screen = NULL;
  s_explore_qr_ok = false;
  if (scr != NULL) lv_obj_del_async(scr);
  liot_trace("[explore] leave\n");
}
