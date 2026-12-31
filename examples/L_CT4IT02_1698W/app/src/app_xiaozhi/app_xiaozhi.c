/**
 * @file app_xiaozhi.c
 * @brief Xiaozhi's row in the app table.
 */
#include "app_xiaozhi.h"

#include "app_owner.h"
#include "app_menu.h"
#include "liot_log.h"
#include "xiaozhi_core.h"

static void xiaozhi_page_enter(void) {
  int start_ret;

  /* The assistant owns the one ES8375 path for its whole life: capture, the
   * codec and the playback all go through it. Refusing to open the page is
   * the designed answer when another app holds the codec. A parked service has
   * released it, and claiming it again under the same id is what re-arms it. */
  if (!app_owner_claim(APP_OWNER_CODEC, "xiaozhi")) {
    liot_trace("[xiaozhi] codec busy, page not entered\n");
    /* A refused entry must not leave the panel on an empty home screen. */
    app_menu_go_home();
    return;
  }
  /* Start (or reuse) the service first: it marks the session active, which is
   * the gate xiaozhi_ui_attach() checks before building the page. */
  start_ret = xiaozhi_main_start();
  if (start_ret != 0) {
    liot_trace("[xiaozhi] service start failed ret=%d, page not entered\n",
               start_ret);
    app_owner_release(APP_OWNER_CODEC, "xiaozhi");
    app_menu_go_home();
    return;
  }
  /* The page, so the cell opens on something the user can press; the protocol
   * task reports its progress into the same status label. */
  xiaozhi_ui_attach();
}

void xiaozhi_page_enter_async(void) { xiaozhi_page_enter(); }

/* Map-mode exit: stop the voice session and release the page. The protocol task
 * parks (and releases the codec) at its next check point, so the next entry is
 * a clean start rather than a hidden background connection. */
static void xiaozhi_leave(void) {
  xiaozhi_main_stop();
  xiaozhi_ui_stop();
  /* The task and socket stay alive, but the audio path is idle: returning the
     codec lets the player open it while the assistant is off-screen. */
  app_owner_release(APP_OWNER_CODEC, "xiaozhi");
}

static const app_desc_t g_app_xiaozhi_desc = {
    "xiaozhi", "Xiaozhi", LV_SYMBOL_BELL, 0x6B46C1,
    NULL, xiaozhi_page_enter_async, NULL, false, xiaozhi_leave,
};

const app_desc_t *app_xiaozhi_desc(void) { return &g_app_xiaozhi_desc; }
