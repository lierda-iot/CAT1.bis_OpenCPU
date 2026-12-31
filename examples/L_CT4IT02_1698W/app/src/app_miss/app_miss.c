/**
 * @file app_miss.c
 * @brief Target app_miss page lifecycle and target app-menu descriptor.
 */

#include "app_miss.h"

#include "liot_log.h"
#include "liot_sms_mqtt_bond_ui.h"
#include "lvgl.h"
#include "miss_platform.h"

#define APP_MISS_CLOSE_RETRY_MS 20U

typedef enum {
  APP_MISS_STATE_IDLE = 0,
  APP_MISS_STATE_OPENING,
  APP_MISS_STATE_VISIBLE,
  APP_MISS_STATE_CLOSING,
} app_miss_state_t;

static app_miss_state_t s_state = APP_MISS_STATE_IDLE;
static lv_obj_t *s_screen;
static lv_timer_t *s_close_timer;
static bool s_reenter_requested;

static void app_miss_begin_enter(void);

/* The page's controls live in nested containers. Bubble their gestures to the
 * target menu callback attached by app_menu_page_shown(). */
static void app_miss_enable_gesture_bubble(lv_obj_t *obj) {
  uint32_t i;
  uint32_t count;

  if (obj == NULL) return;
  lv_obj_add_flag(obj, LV_OBJ_FLAG_GESTURE_BUBBLE);
  count = lv_obj_get_child_cnt(obj);
  for (i = 0; i < count; ++i) {
    app_miss_enable_gesture_bubble(lv_obj_get_child(obj, i));
  }
}

static void app_miss_finish_close(void) {
  lv_obj_t *screen = s_screen;

  if (s_close_timer != NULL) {
    lv_timer_del(s_close_timer);
    s_close_timer = NULL;
  }
  s_screen = NULL;
  miss_platform_set_page_started(false);
  s_state = APP_MISS_STATE_IDLE;
  if (screen != NULL) lv_obj_del_async(screen);

  if (s_reenter_requested) {
    s_reenter_requested = false;
    app_miss_begin_enter();
  }
}

static void app_miss_close_retry_cb(lv_timer_t *timer) {
  liot_err_t ret;

  (void)timer;
  if (s_state != APP_MISS_STATE_CLOSING) return;
  ret = liot_sms_mqtt_bond_ui_shutdown();
  if (ret == LIOT_ERR_NOT_READY) return;
  if (ret != LIOT_OK) {
    liot_trace("app_miss shutdown retry result=%d\n", (int)ret);
  }
  s_close_timer = NULL;
  lv_timer_del(timer);
  app_miss_finish_close();
}

static void app_miss_enter_async(void *unused) {
  lv_obj_t *screen = NULL;
  liot_err_t ret;

  (void)unused;
  if (s_state != APP_MISS_STATE_OPENING) return;
  miss_platform_set_page_started(true);
  ret = liot_sms_mqtt_bond_ui_open(miss_platform_handle(), &screen);
  if (ret != LIOT_OK || screen == NULL) {
    miss_platform_set_page_started(false);
    s_state = APP_MISS_STATE_IDLE;
    liot_trace("app_miss open failed ret=%d screen=%d\n", (int)ret,
               screen != NULL ? 1 : 0);
    app_menu_go_home();
    return;
  }

  s_screen = screen;
  s_state = APP_MISS_STATE_VISIBLE;
  lv_scr_load_anim(screen, LV_SCR_LOAD_ANIM_NONE, 0U, 0U, false);
  app_menu_page_shown(screen);
  app_miss_enable_gesture_bubble(screen);
  liot_trace("app_miss page shown\n");
}

static void app_miss_begin_enter(void) {
  if (s_state != APP_MISS_STATE_IDLE) return;
  s_state = APP_MISS_STATE_OPENING;
  if (lv_async_call(app_miss_enter_async, NULL) != LV_RES_OK) {
    s_state = APP_MISS_STATE_IDLE;
    liot_trace("app_miss async enter failed\n");
    app_menu_go_home();
  }
}

static void app_miss_page_enter(void) {
  if (s_state == APP_MISS_STATE_CLOSING) {
    s_reenter_requested = true;
    return;
  }
  app_miss_begin_enter();
}

static void app_miss_page_leave(void) {
  liot_err_t ret;

  if (s_state == APP_MISS_STATE_IDLE) return;
  if (s_state == APP_MISS_STATE_OPENING) {
    /* The async callback is already queued and cannot be cancelled. */
    s_state = APP_MISS_STATE_IDLE;
    return;
  }
  if (s_state == APP_MISS_STATE_CLOSING) return;

  s_state = APP_MISS_STATE_CLOSING;
  ret = liot_sms_mqtt_bond_ui_shutdown();
  if (ret == LIOT_ERR_NOT_READY) {
    if (s_close_timer == NULL) {
      s_close_timer = lv_timer_create(app_miss_close_retry_cb,
                                      APP_MISS_CLOSE_RETRY_MS, NULL);
    }
    if (s_close_timer == NULL) {
      liot_trace("app_miss close retry timer unavailable\n");
      app_miss_finish_close();
    }
    return;
  }
  if (ret != LIOT_OK) {
    liot_trace("app_miss shutdown result=%d\n", (int)ret);
  }
  app_miss_finish_close();
}

static const app_desc_t g_app_miss_desc = {
    "miss", "Miss", LV_SYMBOL_ENVELOPE, 0xC2185B,
    NULL, app_miss_page_enter, NULL, false, app_miss_page_leave,
};

const app_desc_t *app_miss_desc(void) { return &g_app_miss_desc; }
