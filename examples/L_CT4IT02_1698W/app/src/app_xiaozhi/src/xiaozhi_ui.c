#include "xiaozhi_core.h"

#include <stdio.h>
#include <string.h>

#include "lcd.h"
#include "lvgl.h"
#include "lvgl_port.h"
#include "liot_log.h"
#include "liot_os.h"
#include "app_menu.h"

LV_IMG_DECLARE(g_xiaozhi_portrait_gif);

static lv_obj_t *g_xz_screen;
static lv_obj_t *g_xz_status;
static lv_obj_t *g_xz_animation;
static lv_obj_t *g_xz_activation;
static bool g_xz_ui_talking;
static bool g_xz_ui_allowed;   /* false while leaving: a queued build must not resurface */
static char g_xz_pending_status[32];
static char g_xz_activation_code[XZ_ACTIVATION_CODE_SIZE];
static volatile uint32_t g_xz_activation_seq;
static uint32_t g_xz_activation_applied_seq;

static void xz_ui_status_async(void *argument)
{
    (void)argument;
    if (g_xz_status != NULL)
        lv_label_set_text(g_xz_status, g_xz_pending_status);
}

/* LVGL task only: render the current activation state on the page. */
static void xz_ui_activation_apply(void)
{
    char code[XZ_ACTIVATION_CODE_SIZE];
    uint32_t seq;
    char text[32];

    if (g_xz_activation == NULL) return;
    liot_rtos_enter_critical();
    memcpy(code, g_xz_activation_code, sizeof(code));
    seq = g_xz_activation_seq;
    liot_rtos_exit_critical();
    if (code[0] != '\0') {
        snprintf(text, sizeof(text), "Activation code\n%s", code);
        lv_label_set_text(g_xz_activation, text);
        lv_obj_clear_flag(g_xz_activation, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_label_set_text(g_xz_activation, "");
        lv_obj_add_flag(g_xz_activation, LV_OBJ_FLAG_HIDDEN);
    }
    g_xz_activation_applied_seq = seq;
}

static void xz_ui_activation_async(void *argument)
{
    uint32_t seq;
    (void)argument;

    if (g_xz_activation == NULL) return;
    liot_rtos_enter_critical();
    seq = g_xz_activation_seq;
    liot_rtos_exit_critical();
    if (seq == g_xz_activation_applied_seq) return;
    xz_ui_activation_apply();
}

void xiaozhi_ui_activation_set(const char *code)
{
    char next[XZ_ACTIVATION_CODE_SIZE] = {0};
    int attempt;

    if (code == NULL) code = "";
    snprintf(next, sizeof(next), "%s", code);
    liot_rtos_enter_critical();
    if (strncmp(g_xz_activation_code, next, sizeof(next)) != 0) {
        memcpy(g_xz_activation_code, next, sizeof(next));
        ++g_xz_activation_seq;
    }
    liot_rtos_exit_critical();
    /* The LVGL task drains its slots within 8 ms. Retry only when all slots
     * are busy so the state transition is not lost during a burst of posts. */
    for (attempt = 0; attempt < 3; ++attempt) {
        if (lvgl_port_defer(xz_ui_activation_async, NULL)) return;
        liot_rtos_task_sleep_ms(5);
    }
    liot_trace("[xiaozhi] activation UI post busy\n");
}

void xiaozhi_ui_status(const char *status)
{
    if (status == NULL) return;
    if (strcmp(status, "Connecting...") != 0 &&
        strcmp(status, "Hold to talk") != 0 &&
        strcmp(status, "Listening...") != 0 &&
        strcmp(status, "Thinking...") != 0 &&
        strcmp(status, "Speaking...") != 0 &&
        strcmp(status, "Reconnecting...") != 0)
        return;
    snprintf(g_xz_pending_status, sizeof(g_xz_pending_status), "%s", status);
    /* Called from the protocol/talk threads. Two status updates in one LVGL loop
     * collapse into the last one, which is what the label should show anyway. */
    (void)lvgl_port_defer(xz_ui_status_async, NULL);
}

static void xz_ui_talk_event(lv_event_t *event)
{
    lv_event_code_t code = lv_event_get_code(event);
    if (code == LV_EVENT_LONG_PRESSED) {
        g_xz_ui_talking = xiaozhi_talk_set(true);
        if (g_xz_ui_talking) {
            lv_obj_add_state(g_xz_screen, LV_STATE_CHECKED);
            xiaozhi_ui_status("Listening...");
        }
    } else if (code == LV_EVENT_RELEASED || code == LV_EVENT_PRESS_LOST) {
        lv_obj_clear_state(g_xz_screen, LV_STATE_CHECKED);
        if (g_xz_ui_talking) {
            xiaozhi_ui_status("Thinking...");
            xiaozhi_talk_set(false);
            g_xz_ui_talking = false;
        }
    }
}

static void xz_ui_create(void *argument)
{
    lv_obj_t *screen;
    (void)argument;
    /* Idempotent: the app entry builds the page as soon as the cell is tapped,
     * and the protocol thread asks for it again once its probes are done. */
    if (!g_xz_ui_allowed) return;
    if (g_xz_screen != NULL) return;
    screen = lv_obj_create(NULL);
    g_xz_screen = screen;
    lv_obj_set_style_bg_color(screen, lv_color_hex(0x101820), 0);
    lv_obj_set_style_bg_color(screen, lv_color_hex(0x172B34), LV_STATE_CHECKED);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    lv_obj_add_flag(screen, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(screen, xz_ui_talk_event, LV_EVENT_ALL, NULL);

    g_xz_animation = lv_gif_create(screen);
    lv_gif_set_src(g_xz_animation, &g_xiaozhi_portrait_gif);
    lv_obj_center(g_xz_animation);
    lv_obj_clear_flag(g_xz_animation, LV_OBJ_FLAG_CLICKABLE);

    g_xz_activation = lv_label_create(screen);
    lv_label_set_long_mode(g_xz_activation, LV_LABEL_LONG_CLIP);
    lv_label_set_text(g_xz_activation, "");
    lv_obj_set_width(g_xz_activation, 240);
    lv_obj_set_style_text_align(g_xz_activation, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(g_xz_activation, lv_color_white(), 0);
    lv_obj_set_style_text_font(g_xz_activation, &lv_font_montserrat_16, 0);
    lv_obj_set_style_bg_color(g_xz_activation, lv_color_hex(0x101820), 0);
    lv_obj_set_style_bg_opa(g_xz_activation, LV_OPA_80, 0);
    lv_obj_set_style_radius(g_xz_activation, 10, 0);
    lv_obj_set_style_pad_all(g_xz_activation, 10, 0);
    lv_obj_align(g_xz_activation, LV_ALIGN_TOP_MID, 0, 78);
    lv_obj_add_flag(g_xz_activation, LV_OBJ_FLAG_HIDDEN);
    lv_obj_clear_flag(g_xz_activation, LV_OBJ_FLAG_CLICKABLE);
    xz_ui_activation_apply();

    g_xz_status = lv_label_create(screen);
    lv_label_set_text(g_xz_status, "Connecting...");
    lv_obj_set_width(g_xz_status, 180);
    lv_obj_set_style_text_align(g_xz_status, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(g_xz_status, lv_color_white(), 0);
    lv_obj_set_style_text_font(g_xz_status, &lv_font_montserrat_16, 0);
    lv_obj_set_style_bg_color(g_xz_status, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(g_xz_status, LV_OPA_60, 0);
    lv_obj_set_style_radius(g_xz_status, 6, 0);
    lv_obj_set_style_pad_ver(g_xz_status, 5, 0);
    lv_obj_align(g_xz_status, LV_ALIGN_TOP_MID, 0, 26);
    lv_obj_clear_flag(g_xz_status, LV_OBJ_FLAG_CLICKABLE);

#ifdef APP_XIAOZHI_EN
    /* Inside the app shell the panel is already up and the menu poster behind
     * this page is disposable. A map build keeps it: going back to the map must
     * not rebuild that screen. */
#if APP_MENU_HOME_MAP
    lv_scr_load_anim(screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);
#else
    lv_scr_load_anim(screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);
#endif
    app_menu_page_shown(screen);
#else
    lv_scr_load(screen);
#endif
}

void xiaozhi_ui_stop(void)
{
    if (g_xz_ui_talking) {
        (void)xiaozhi_talk_set(false);
        g_xz_ui_talking = false;
    }
    /* Leaving for the map: a page still queued by lvgl_port_defer must not
       resurface over it, and the page itself goes away with its gif. */
    g_xz_ui_allowed = false;
    if (g_xz_screen != NULL) {
        /* Next LVGL handler pass: a queued build must not resurface over the
         * map, and the page goes away with its gif. */
        lv_obj_del_async(g_xz_screen);
        g_xz_screen = NULL;
        g_xz_status = NULL;
        g_xz_animation = NULL;
        g_xz_activation = NULL;
    }
}

/* App entry: LVGL is already running, only the page has to be created. */
void xiaozhi_ui_attach(void)
{
    /* Only while the user is on the page: the protocol task asks again when its
     * probes finish, and that must not resurrect the page over the map or the
     * drawer after the user already left. */
    if (!xiaozhi_session_active()) {
        g_xz_ui_allowed = false;
        return;
    }
    /* The menu builds the page from the LVGL task; the protocol task asks again
     * once its probes are done. An existing page has nothing left to do, and the
     * post never touches LVGL's timer list (see lvgl_port_defer). */
    if (g_xz_screen != NULL) return;
    g_xz_ui_allowed = true;
    (void)lvgl_port_defer(xz_ui_create, NULL);
}

void xiaozhi_ui_init(void)
{
#ifndef APP_XIAOZHI_EN
    /* Demo image: nobody has initialised the panel or LVGL yet. */
    lvgl_init();
#endif
    xiaozhi_ui_attach();
    liot_trace("[xiaozhi] UI initialized\n");
}
