/*
 * P0 bring-up of the PC simulator.
 *
 * What this file proves: LVGL 8.3.10 compiles on the host with the device's
 * own lv_conf.h, a display can be registered against a plain RGB565 frame
 * buffer, and a frame can be dumped as PPM without SDL.  The SDL window layer
 * is a later step (P1); nothing here depends on it.
 *
 * Deliberately mirrors the product display settings in driver/src/lvgl/lvgl.c
 * (two full-frame buffers, direct_mode = 1) so that the flush path under test
 * is the one the device runs.
 */
#include <stdio.h>
#include <stdlib.h>
#include <limits.h>
#include <string.h>
#include <time.h>

#include "gui_guider.h"
#include "lvgl.h"
#include "sim_config.h"
#include "sim_fb.h"
#include "sim_shim.h"

#ifdef SIM_FEATURE_DEMO
#include "sim_demo.h"

#ifdef SIM_FEATURE_DEMO
#endif
#endif
#ifdef SIM_FEATURE_BOARD_MAP
#include "board_map.h"
#endif
#include "sim_tft_port.h"
#include "ui_place.h"
#include "ui_scrshot.h"
#include "ui_tokens.h"
#include "ui_touch.h"
#include "ui_widgets.h"
#include "watch_earth_2015.h"

#if LV_COLOR_DEPTH != 16
#error "the simulator shares the device lv_conf.h: LV_COLOR_DEPTH must be 16"
#endif
#if LV_COLOR_16_SWAP != 0
#error "byte-swapped pixels would upload wrong colours; LV_COLOR_16_SWAP must be 0"
#endif

#define SIM_DEFAULT_FRAMES 3
#define SIM_TICK_MS        16   /* lv_conf.h refresh period */

/* Which scene to put on the panel: the simulator's own verification scene, the
 * product's ui_widgets page, or the product's lvgl.c driver chain. */
typedef enum {
    SIM_SCENE_VERIFY = 0,
    SIM_SCENE_UI = 1,
    SIM_SCENE_APP = 2,
    SIM_SCENE_WATCH = 3,
    /* A firmware demo page.  Only built with --feature demo: the scene starts the
     * demo's own liot_*_demo_thread() on a host thread and lets it own LVGL. */
    SIM_SCENE_DEMO = 4
} sim_scene_kind_t;

static sim_fb_t g_fb;
static lv_color_t *g_buf0;
static lv_color_t *g_buf1;
static lv_disp_draw_buf_t g_draw_buf;
static lv_disp_drv_t g_disp_drv;
static int g_flush_count;

static void sim_flush_cb(lv_disp_drv_t *drv, const lv_area_t *area, lv_color_t *px)
{
    int stride;

    /* In direct/full-refresh mode LVGL hands over the frame buffer itself, so the
     * stride is the panel width and the pointer has to move to the area's first
     * pixel; with a partial buffer it already points there. */
    if (drv->direct_mode || drv->full_refresh) {
        stride = g_fb.width;
        px += (size_t)area->y1 * (size_t)stride + (size_t)area->x1;
    }
    else {
        stride = lv_area_get_width(area);
    }
    sim_fb_write(&g_fb, area->x1, area->y1, area->x2, area->y2,
                 (const uint16_t *)px, stride);
    ++g_flush_count;
    lv_disp_flush_ready(drv);
}

/*
 * A scene simple enough to need no font and no asset: dark background, one
 * round accent in the middle, one bar along the bottom.  Enough to tell a
 * working flush from a black screen.
 */
static void sim_build_scene(int width, int height)
{
    lv_obj_t *scr = lv_scr_act();
    lv_obj_t *accent;
    lv_obj_t *bar;
    int side = (width < height ? width : height) / 3;

    lv_obj_set_style_bg_color(scr, lv_color_hex(0x101418), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);

    accent = lv_obj_create(scr);
    lv_obj_remove_style_all(accent);
    lv_obj_set_size(accent, side, side);
    lv_obj_center(accent);
    lv_obj_set_style_bg_color(accent, lv_color_hex(0x2ECC71), 0);
    lv_obj_set_style_bg_opa(accent, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(accent, LV_RADIUS_CIRCLE, 0);

    bar = lv_obj_create(scr);
    lv_obj_remove_style_all(bar);
    lv_obj_set_size(bar, width / 2, height / 24 > 4 ? height / 24 : 4);
    lv_obj_align(bar, LV_ALIGN_BOTTOM_MID, 0, -(height / 12));
    lv_obj_set_style_bg_color(bar, lv_color_hex(0xE67E22), 0);
    lv_obj_set_style_bg_opa(bar, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(bar, LV_RADIUS_CIRCLE, 0);
}

/*
 * The product UI scene: ui_widgets.h owns the panel, the display driver and the
 * 1 ms tick, exactly as on the device.  Nothing here knows how a card is drawn.
 */
static void sim_card_clicked(lv_event_t *event)
{
    printf("card clicked: target=%p code=%d\n", (void *)lv_event_get_target(event),
           (int)lv_event_get_code(event));
}

static void sim_touch_event(ui_event_t ev, int32_t x, int32_t y)
{
    printf("touch event=%d at (%d,%d)\n", (int)ev, (int)x, (int)y);
}

static int sim_build_ui_scene(int width, int height)
{
    lv_obj_t *scr;
    lv_obj_t *card;
    ui_box_t box;

    if (ui_panel_begin("sim") != 0) {
        return -1;
    }
    scr = ui_screen_begin();
    if (scr == NULL) {
        return -1;
    }
    ui_screen_reset();
    ui_title(scr, "PC SIM");
    box = ui_place_center(width * 2 / 3, height / 4);
    card = ui_card(scr, box);
    ui_metric(scr, "360x360");
    ui_hint(scr, "product ui on host");

    /* A tap has to land on something that reacts, otherwise "the click reached
     * the UI" would be an assumption. */
    if (card != NULL) {
        lv_obj_add_flag(card, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_event_cb(card, sim_card_clicked, LV_EVENT_CLICKED, NULL);
    }

    if (ui_touch_begin("sim", sim_touch_event) != 0) {
        fprintf(stderr, "cannot start the touch path\n");
        return -1;
    }
    return 0;
}

/* Turn the pointer into touch samples.  A press is DOWN, a release is UP and a
 * move while pressed is MOVE, which is what the panel controller reports.  The
 * events come from the port's queue rather than from a once-per-frame state
 * snapshot: a click that starts and ends inside one frame leaves the snapshot
 * untouched and used to be dropped. */
static void sim_poll_mouse(void)
{
    int x;
    int y;
    int event;

    while (sim_port_mouse_event(&x, &y, &event)) {
        sim_input_touch(x, y, event);
    }
}

/* lvgl.c's init chain, called directly instead of through lvgl_init(), which
 * spawns the product's task and waits on it.  Everything else is the same code
 * the device runs. */
extern void lvgl_tick_timer_init(void);
extern void lvgl_disp_init(void);
extern void lvgl_index_init(void);

typedef struct {
    int hour;
    int minute;
    int second;
} sim_clock_t;

/* A slide is press, N moves, release across frames.  LVGL's gesture detection
 * needs the intermediate positions: a press followed by a release at another
 * point is a click with the wrong coordinates, not a swipe.
 *
 * --slide may be given several times.  Each starts after the previous one has
 * finished, which is how a run walks two screens down the menu ring: one gesture
 * per screen, and the ring keeps growing as apps are enabled. */
#define SIM_SLIDE_STEPS 8
#define SIM_MAX_SLIDES 4
#define SIM_SLIDE_FIRST_FRAME 1
/* --tap-first: frames between the tap's release and the first slide sample, so
 * a page the tap opened has finished loading and is listening for gestures. */
#define SIM_TAP_FIRST_SETTLE 8
/* The menu runs a 200 ms screen animation and ignores new loads until the
 * SCREEN_LOADED event arrives, so consecutive gestures are spaced well past it
 * (24 frames at 16 ms).  Packing them closer makes the second swipe vanish into
 * the transition and the run silently stays on the first screen. */
#define SIM_SLIDE_SPACING (SIM_SLIDE_STEPS + 16)

/*
 * The app screens that are compiled into the host build.  Each entry is the
 * product's own setup_scr_*() plus the slot it fills and the delete flag that
 * goes with it, which is exactly the quadruple ui_load_scr_animation() wants -
 * so switching screens here runs gui_guider's own navigation code, not a copy
 * of it.
 */
#define SIM_GOTO_ANIM_MS 200

typedef struct {
    const char *name;
    ui_setup_scr_t setup;
    lv_obj_t **screen;
    bool *deleted;
} sim_screen_t;

/* Ordered like the product's menu ring (g_app_menu_enabled_order:
 * time -> baji -> attuition -> salary -> positioning -> mp3), because the arrow
 * keys step this table and a finger steps that ring.  Keeping the two orders in
 * step is what makes "keyboard == swipe" true instead of merely plausible. */
static const sim_screen_t g_sim_screens[] = {
    {"time", setup_scr_time, &guider_ui.time, &guider_ui.time_del},
    {"baji", setup_scr_baji, &guider_ui.baji, &guider_ui.baji_del},
    {"attuition", setup_scr_attuition, &guider_ui.attuition, &guider_ui.attuition_del},
    {"salary", setup_scr_salary, &guider_ui.salary, &guider_ui.salary_del},
    {"positioning", setup_scr_positioning, &guider_ui.positioning, &guider_ui.positioning_del},
    {"mp3", setup_scr_mp3, &guider_ui.mp3, &guider_ui.mp3_del},
};

static const sim_screen_t *sim_screen_find(const char *name)
{
    size_t i;

    for (i = 0; i < sizeof(g_sim_screens) / sizeof(g_sim_screens[0]); ++i) {
        if (strcmp(g_sim_screens[i].name, name) == 0) {
            return &g_sim_screens[i];
        }
    }
    return NULL;
}

static void sim_screen_build(const sim_screen_t *screen)
{
    screen->setup(&guider_ui);
}

/* Switch to another screen through gui_guider's animation helper, the same call
 * the menu's click handlers make. */
static const char *sim_active_screen_name(void);

/* --emit-shot: run the device's own capture path and write its log lines to a
 * file, so the format can be decoded and compared without a board.
 *
 * The encoder (ui_scrshot.c) is the firmware's, the sampling happens in the same
 * place the firmware's would (the flush, here the LCD shim), and the decoder is
 * tools/flashtools/flash_cli/shot.py.  What is missing from this rehearsal is
 * exactly one thing: a device to run it on.
 */
static FILE *g_shot_file;

static void sim_shot_line(void *ctx, const char *line)
{
    FILE *file = (FILE *)ctx;

    (void)ctx;
    if (file != NULL) {
        fprintf(file, "%s\n", line);
    }
}

static int sim_shot_capture(const char *path, int scale)
{
    lv_obj_t *scr = lv_scr_act();
    int lines;

    if (scr == NULL) {
        fprintf(stderr, "--emit-shot found no active screen\n");
        return -1;
    }
    g_shot_file = fopen(path, "wb");
    if (g_shot_file == NULL) {
        fprintf(stderr, "cannot open %s for the shot\n", path);
        return -1;
    }
    ui_scrshot_attach(sim_shot_line, g_shot_file);
    ui_scrshot_watch_reset();
    if (!ui_scrshot_begin((int32_t)lv_disp_get_hor_res(NULL),
                       (int32_t)lv_disp_get_ver_res(NULL))) {
        fprintf(stderr, "--emit-shot could not allocate the frame\n");
        fclose(g_shot_file);
        g_shot_file = NULL;
        return -1;
    }
    /* One full repaint, in this call, so every pixel reaches the hook. */
    lv_obj_invalidate(scr);
    lv_refr_now(NULL);
    if (!ui_scrshot_finish()) {
        fprintf(stderr, "--emit-shot: the frame was not covered by the flushes\n");
        ui_scrshot_release_frame();
        fclose(g_shot_file);
        g_shot_file = NULL;
        return -1;
    }
    lines = ui_scrshot_emit(scale);
    ui_scrshot_release_frame();
    fclose(g_shot_file);
    g_shot_file = NULL;
    if (lines <= 0) {
        fprintf(stderr, "--emit-shot: the encoder produced nothing\n");
        return -1;
    }
    printf("shot chars=%d scale=%d odd_blocks=%u -> %s\n", lines, scale,
           (unsigned)ui_scrshot_odd_blocks(), path);
    return 0;
}

/* The hands of the time page are set by an explicit call, not by the page's own
 * setup. Two places used to make that call (the --screen path and the startup path),
 * and --goto did not: arriving at the time page by navigation therefore drew a
 * different clock than building it directly, which is exactly the "same frame" claim
 * this simulator is supposed to be able to make. One applier, called from all of them. */
static sim_clock_t g_sim_clock;
static int g_sim_clock_set;

static void sim_apply_clock(void)
{
    if (g_sim_clock_set) {
        watch_earth_2015_update_time(g_sim_clock.hour, g_sim_clock.minute,
                                     g_sim_clock.second);
    }
}

static int sim_screen_goto(const char *name)
{
    const sim_screen_t *target = sim_screen_find(name);

    if (target == NULL) {
        return -1;
    }
    target->setup(&guider_ui);
    ui_load_scr_animation(&guider_ui, target->screen, false, target->deleted,
                          target->setup, LV_SCR_LOAD_ANIM_MOVE_LEFT,
                          SIM_GOTO_ANIM_MS, 0, false, false);
    if (strcmp(target->name, "time") == 0) {
        sim_apply_clock();
    }
    return 0;
}

/* Arrow-key navigation for the window: step the same ring the product's swipe
 * walks, so what the keyboard does and what a finger does produce the same
 * screen.  The start point is whichever screen is actually active, not a stored
 * index - a gesture may have moved it since the last key press. */
static void sim_step_screen(int direction)
{
    const char *active = sim_active_screen_name();
    size_t count = sizeof(g_sim_screens) / sizeof(g_sim_screens[0]);
    size_t index = count;
    size_t i;

    for (i = 0; i < count; ++i) {
        if (active != NULL && strcmp(g_sim_screens[i].name, active) == 0) {
            index = i;
            break;
        }
    }
    if (index == count) {
        index = 0;
    } else if (direction > 0) {
        index = (index + 1) % count;
    } else {
        index = (index + count - 1) % count;
    }
    if (sim_screen_goto(g_sim_screens[index].name) == 0) {
        printf("key %s -> %s\n", (direction > 0) ? "next" : "prev",
               g_sim_screens[index].name);
    }
}

/* Diagnostic: report a gesture that reaches the active screen.  It is attached
 * in addition to whatever the product bound, so "nothing happened" can be told
 * apart from "LVGL never sent a gesture". */
/* Which product screen is on the display right now, named for the log. */
static const char *sim_active_screen_name(void)
{
    lv_obj_t *scr = lv_scr_act();

    if (scr == NULL) {
        return "none";
    }
#ifdef SIM_FEATURE_BOARD_MAP
    if (scr == board_map_screen()) {
        return "board_map";
    }
#endif
    if (scr == guider_ui.time) {
        return "time";
    }
    if (scr == guider_ui.attuition) {
        return "attuition";
    }
    if (scr == guider_ui.baji) {
        return "baji";
    }
    if (scr == guider_ui.salary) {
        return "salary";
    }
    if (scr == guider_ui.positioning) {
        return "positioning";
    }
    if (scr == guider_ui.mp3) {
        return "mp3";
    }
    return "other";
}

/* LVGL 8 does not name its classes, so the ones this product actually builds are
 * spelled out. An unknown widget prints as "obj", which is still enough for a
 * positional assertion; the class list only has to cover what is on screen. */
static const char *sim_widget_class(lv_obj_t *obj)
{
    if (lv_obj_check_type(obj, &lv_label_class)) return "label";
    if (lv_obj_check_type(obj, &lv_img_class)) return "img";
    if (lv_obj_check_type(obj, &lv_btn_class)) return "btn";
    if (lv_obj_check_type(obj, &lv_bar_class)) return "bar";
    if (lv_obj_check_type(obj, &lv_arc_class)) return "arc";
    if (lv_obj_check_type(obj, &lv_line_class)) return "line";
    if (lv_obj_check_type(obj, &lv_slider_class)) return "slider";
    if (lv_obj_check_type(obj, &lv_switch_class)) return "switch";
    if (lv_obj_check_type(obj, &lv_imgbtn_class)) return "imgbtn";
    if (lv_obj_check_type(obj, &lv_roller_class)) return "roller";
    if (lv_obj_check_type(obj, &lv_dropdown_class)) return "dropdown";
    return "obj";
}

/* One line per widget, depth first:
 *   TREE <depth> <class> <x> <y> <w> <h> "<text>"
 * Text is quoted and escaped so a label containing a quote cannot break the parse,
 * and it is only printed for labels - the rest have none. */
static void sim_dump_tree(lv_obj_t *obj, int depth)
{
    const char *text = "";
    char escaped[192];
    char flags[5];
    size_t out = 0;
    size_t flags_out = 0;

    if (obj == NULL) {
        return;
    }
    if (lv_obj_check_type(obj, &lv_label_class)) {
        const char *raw = lv_label_get_text(obj);
        text = (raw != NULL) ? raw : "";
    }
    for (const char *p = text; *p != '\0' && out + 2u < sizeof escaped; ++p) {
        if (*p == '"' || *p == '\\') {
            escaped[out++] = '\\';
        }
        if (*p == '\n' || *p == '\r') {
            continue;
        }
        escaped[out++] = *p;
    }
    escaped[out] = '\0';

    /* d = disabled, h = hidden, c = clickable: the three the checks ask about. */
    if (lv_obj_has_state(obj, LV_STATE_DISABLED)) {
        flags[flags_out++] = 'd';
    }
    if (lv_obj_has_flag(obj, LV_OBJ_FLAG_HIDDEN)) {
        flags[flags_out++] = 'h';
    }
    if (lv_obj_has_flag(obj, LV_OBJ_FLAG_CLICKABLE)) {
        flags[flags_out++] = 'c';
    }
    if (flags_out == 0) {
        flags[flags_out++] = '-';
    }
    flags[flags_out] = '\0';

    printf("TREE %d %s %d %d %d %d %s \"%s\"\n", depth, sim_widget_class(obj),
           (int)lv_obj_get_x(obj), (int)lv_obj_get_y(obj),
           (int)lv_obj_get_width(obj), (int)lv_obj_get_height(obj),
           flags, escaped);

    for (uint32_t index = 0; index < lv_obj_get_child_cnt(obj); ++index) {
        sim_dump_tree(lv_obj_get_child(obj, index), depth + 1);
    }
}

static void sim_log_gesture(lv_event_t *event)
{
    lv_indev_t *indev = lv_indev_get_act();

    (void)event;
    printf("gesture dir=%d on %s\n", (indev != NULL) ? (int)lv_indev_get_gesture_dir(indev) : -1,
           sim_active_screen_name());
}

static int sim_build_app_scene(int width, int height, const char *screen_name,
                              const sim_clock_t *clock)
{
    lv_obj_t *scr;
    const sim_screen_t *screen = NULL;

    if (clock != NULL) {
        g_sim_clock = *clock;
        g_sim_clock_set = 1;
    }

    /* lvgl.c allocates 360*360 draw buffers and sets hor_res/ver_res to 360. */
    if (width != 360 || height != 360) {
        fprintf(stderr, "the app scene drives lvgl.c, which is fixed at 360x360\n");
        return -1;
    }
    lvgl_tick_timer_init();
    lv_init();
    lvgl_disp_init();
    lvgl_index_init();

    if (screen_name != NULL) {
        screen = sim_screen_find(screen_name);
        if (screen == NULL) {
            size_t si;
            size_t screen_count = sizeof(g_sim_screens) / sizeof(g_sim_screens[0]);
            fprintf(stderr, "no app screen named '%s' in this build\n", screen_name);
            fprintf(stderr, "compiled screens:");
            for (si = 0; si < screen_count; ++si) {
                fprintf(stderr, " %s", g_sim_screens[si].name);
            }
            fprintf(stderr, "\n");
            return -1;
        }
        sim_screen_build(screen);
        lv_scr_load(*screen->screen);
        if (strcmp(screen_name, "time") == 0) {
            /* The host has no RTC, and a fixed time is what a baseline needs. */
            sim_apply_clock();
        }
        return 0;
    }

    /* No --screen: run the product's own entry point.  setup_ui() hands control
     * to app_menu_setup(), which picks the first enabled app, builds its screen
     * and loads it - so the default app scene is the firmware's startup path,
     * not a drawing of ours. */
    setup_ui(&guider_ui);
    scr = lv_scr_act();
    if (scr == NULL) {
        fprintf(stderr, "setup_ui left no active screen\n");
        return -1;
    }
    if (guider_ui.time != NULL) {
        /* Same fixed clock as --screen time, so the two entry paths can be
         * compared pixel for pixel. */
        sim_apply_clock();
    }
    lv_obj_add_event_cb(scr, sim_log_gesture, LV_EVENT_GESTURE, NULL);
    return 0;
}

static void sim_usage(const char *argv0)
{
    printf("usage: %s [options]\n", argv0);
    printf("  --panel <name>     panel from the table (default: %s)\n",
           sim_panel_default()->name);
    printf("  --size <WxH>       override the panel geometry (frame buffer and window only:\n");
    printf("                     the product pages are laid out for 360x360, so a smaller\n");
    printf("                     size clips them and the app scene refuses it outright)\n");
    printf("  --scene <name>     sim (verification), ui (ui_core page), app (lvgl.c chain)\n");
#ifdef SIM_FEATURE_DEMO
    printf("                     demo (a firmware demo page; needs --demo)\n");
    printf("  --demo <name>      demo scene page: %s\n", sim_demo_names());
    printf("  --demo-list        print every demo page and its source, and exit\n");
#else
    printf("  --scene demo       NOT in this build: rebuild with --feature demo\n");
#endif
#if defined(SIM_FEATURE_DEMO) || defined(SIM_FEATURE_BOARD_MAP)
    printf("  --pwrkey <event>   press | long | release | click, injected once the page\n"
           "                     can hear it (demo: callback; board_map: level samples)\n");
    printf("  --shim-selftest    check the queue and power-key stand-ins and exit\n");
#else
    printf("  --pwrkey           NOT in this build: rebuild with --feature demo or board_map\n");
#endif
    printf("                     or watch (alias for app --screen time)\n");
    printf("  --screen <name>    app scene screen: time or attuition (default:\n");
    printf("                     run the product's setup_ui() entry point)\n");
    printf("  --goto <name>      switch to that screen at frame 2, through\n");
    printf("                     ui_load_scr_animation (needs enough --frames)\n");
    printf("  --time <HH:MM:SS>  hands position for the time screen (default 10:08:30)\n");
    printf("  --tour             demo page: walk every page once by itself, then come\n");
    printf("                     home. Default: on with --headless (an unattended capture\n");
    printf("                     wants every page), off in a window (a person drives)\n");
    printf("  --no-tour          force the walk off, whatever the mode\n");
    printf("  --tap <X,Y>        tap that point (press frame 1, release frame 2; with\n");
    printf("                     --slide, after the last slide has been released);\n");
    printf("                     a demo page takes it through its own touch driver\n");
    printf("  --tap-first        run --tap before --slide instead of after it, so one\n");
    printf("                     run can enter a page and then swipe back\n");
    printf("  --slide <X1,Y1,X2,Y2>  press, %d moves, release, across frames; may be\n",
           SIM_SLIDE_STEPS);
    printf("                     repeated (up to %d) to walk the menu ring\n", SIM_MAX_SLIDES);
    printf("  --frames <n>       frames to render (default: %d, or until the window\n",
           SIM_DEFAULT_FRAMES);
    printf("                     is closed when windowed)\n");
    printf("  --duration <s>     run for s seconds of wall time instead of a frame\n");
    printf("                     count (soak test; --frames becomes a safety cap)\n");
    printf("  --snapshot <path>  write the last frame as a binary PPM; on a round panel it is\n");
    printf("                     masked to the inscribed circle by default\n");
    printf("  --snapshot-round   the default: mask the --snapshot PPM to the inscribed circle\n");
    printf("  --snapshot-full    keep the full square frame in --snapshot (raw frame buffer)\n");
    printf("  --headless         never open a window\n");
    printf("  --scale <n>        window scale factor, 1..8 (default: 1)\n");
    printf("  --stats            print frame and flush counters\n");
    printf("  --probe-overflow   check the panel refuses out-of-bounds flushes, then exit\n");
    printf("  --timing           print build/first-frame/steady frame time in microseconds\n");
    printf("  --invalidate       redraw the active screen every frame (with --timing, this\n");
    printf("                     measures a full-frame render instead of an idle loop)\n");
    printf("  --key next|prev    step the menu ring at the same frames a --slide would\n");
    printf("                     (repeatable, up to %d) - the keyboard path, scripted\n",
           SIM_MAX_SLIDES);
    printf("  --emit-shot <file> write the frame as the device's SHOT log lines, through\n");
    printf("                     ui_scrshot.c and the flush hook (decode: flash_cli/shot.py)\n");
    printf("  --shot-scale <1|2> sample the shot at full or half resolution (default 1)\n");
    printf("  --verbose          print each step\n");
    printf("  --dump-tree        print the widget tree (class, box, label text)\n");
    printf("  --help             this text\n");
}

static int sim_parse_size(const char *text, int *width, int *height)
{
    char extra;
    int w = 0;
    int h = 0;

    if (text == NULL || sscanf(text, "%dx%d%c", &w, &h, &extra) != 2) {
        return -1;
    }
    if (w < 16 || h < 16 || w > 4096 || h > 4096) {
        return -1;
    }
    *width = w;
    *height = h;
    return 0;
}

static long long sim_now_ms(void)
{
    return (long long)clock() * 1000 / CLOCKS_PER_SEC;
}

int main(int argc, char **argv)
{
    const sim_panel_t *panel = sim_panel_default();
    const char *snapshot = NULL;
    int snapshot_round = 1;   /* default: round glass; --snapshot-full keeps the square */
    int width = panel->hor_res;
    int height = panel->ver_res;
    int frames = SIM_DEFAULT_FRAMES;
    int frames_given = 0;
    int want_stats = 0;
    int want_tree = 0;
    int want_timing = 0;
    int probe_overflow = 0;
    double duration_s = 0.0;
    int rendered = 0;
    unsigned long long loop_start_us;
    const char *shot_path = NULL;
    int shot_scale = 1;
    int invalidate_each_frame = 0;
    /* Scripted arrow keys, so the window's navigation path is testable without a
     * human at the keyboard: --key next --key prev, at most four. */
    int keys[SIM_MAX_SLIDES];
    int key_count = 0;
    int verbose = 0;
    int headless = 0;
    int shim_selftest = 0;
    int scale = 1;
    int windowed = 0;
    int scene = SIM_SCENE_VERIFY;
    int tap_x = -1;
    int tap_y = -1;
    int tap_first = 0;
    int slide[SIM_MAX_SLIDES][4];
    int slide_count = 0;
    const char *screen = NULL;
    const char *goto_screen = NULL;
    const char *demo_name = NULL;
    int demo_list = 0;
    const char *pwrkey_event = NULL;
    int tour = -1;             /* -1: windowed off, headless on; 0/1: explicit */ 
    sim_clock_t clock = {10, 8, 30};
    int i;
    int frame;
    long long t0;
    long long t1;
    unsigned long long timing_build_start_us = 0ull;
    unsigned long long timing_build_us = 0ull;
    unsigned long long timing_first_frame_us = 0ull;
    unsigned long long timing_steady_us = 0ull;
    unsigned long long timing_frames = 0ull;
    unsigned long long frame_start_us = 0ull;

    for (i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--panel") == 0 && i + 1 < argc) {
            panel = sim_panel_find(argv[++i]);
            if (panel == NULL) {
                fprintf(stderr, "unknown panel: %s\n", argv[i]);
                return 2;
            }
            width = panel->hor_res;
            height = panel->ver_res;
        } else if (strcmp(argv[i], "--size") == 0 && i + 1 < argc) {
            if (sim_parse_size(argv[++i], &width, &height) != 0) {
                fprintf(stderr, "bad --size (expected WxH, 16..4096): %s\n", argv[i]);
                return 2;
            }
        } else if (strcmp(argv[i], "--duration") == 0 && i + 1 < argc) {
            duration_s = atof(argv[++i]);
            if (duration_s <= 0.0) {
                fprintf(stderr, "--duration needs a positive number of seconds: %s\n",
                        argv[i]);
                return 2;
            }
            /* A duration, not a frame budget: the count becomes a safety cap so a
             * default of 120 frames cannot end a ten-minute run after two seconds. */
            frames = INT_MAX;
        } else if (strcmp(argv[i], "--frames") == 0 && i + 1 < argc) {
            frames = atoi(argv[++i]);
            if (frames < 1 || frames > 100000) {
                fprintf(stderr, "bad --frames: %s\n", argv[i]);
                return 2;
            }
            frames_given = 1;
        } else if (strcmp(argv[i], "--snapshot") == 0 && i + 1 < argc) {
            snapshot = argv[++i];
        } else if (strcmp(argv[i], "--snapshot-round") == 0) {
            snapshot_round = 1;
        } else if (strcmp(argv[i], "--snapshot-full") == 0) {
            snapshot_round = 0;
        } else if (strcmp(argv[i], "--demo-list") == 0) {
            /* The registry is the truth; printing it beats reading the source to find
             * out what --demo accepts.  No window, no frame. */
            demo_list = 1;
            headless = 1;
        } else if (strcmp(argv[i], "--shim-selftest") == 0) {
            /* The queue and power-key stand-ins have state machines of their own; they
             * are checked without a demo thread so a failure names the shim, not the
             * page.  Only a --feature demo build has them. */
            shim_selftest = 1;
            headless = 1;   /* a shim check renders nothing, so it wants no window */
        } else if (strcmp(argv[i], "--demo") == 0 && i + 1 < argc) {
            demo_name = argv[++i];
        } else if (strcmp(argv[i], "--pwrkey") == 0 && i + 1 < argc) {
            pwrkey_event = argv[++i];
        } else if (strcmp(argv[i], "--scene") == 0 && i + 1 < argc) {
            if (strcmp(argv[++i], "ui") == 0) {
                scene = SIM_SCENE_UI;
            } else if (strcmp(argv[i], "app") == 0) {
                scene = SIM_SCENE_APP;
            } else if (strcmp(argv[i], "watch") == 0) {
                scene = SIM_SCENE_WATCH;
            } else if (strcmp(argv[i], "sim") == 0) {
                scene = SIM_SCENE_VERIFY;
            } else if (strcmp(argv[i], "demo") == 0) {
#ifdef SIM_FEATURE_DEMO
                scene = SIM_SCENE_DEMO;
#else
                fprintf(stderr, "this build has no demo scene; rebuild with "
                                "--feature demo (tools/build.py)\n");
                return 2;
#endif
            } else {
                fprintf(stderr, "unknown scene (sim|ui|app|watch|demo): %s\n", argv[i]);
                return 2;
            }
        } else if (strcmp(argv[i], "--screen") == 0 && i + 1 < argc) {
            screen = argv[++i];
        } else if (strcmp(argv[i], "--goto") == 0 && i + 1 < argc) {
            goto_screen = argv[++i];
        } else if (strcmp(argv[i], "--slide") == 0 && i + 1 < argc) {
            char extra = 0;
            if (slide_count >= SIM_MAX_SLIDES) {
                fprintf(stderr, "--slide at most %d times\n", SIM_MAX_SLIDES);
                return 2;
            }
            if (sscanf(argv[++i], "%d,%d,%d,%d%c", &slide[slide_count][0],
                       &slide[slide_count][1], &slide[slide_count][2],
                       &slide[slide_count][3], &extra) != 4) {
                fprintf(stderr, "--slide wants X1,Y1,X2,Y2\n");
                return 2;
            }
            ++slide_count;
        } else if (strcmp(argv[i], "--time") == 0 && i + 1 < argc) {
            if (sscanf(argv[++i], "%d:%d:%d", &clock.hour, &clock.minute,
                       &clock.second) != 3) {
                fprintf(stderr, "--time wants HH:MM:SS\n");
                return 2;
            }
        } else if (strcmp(argv[i], "--tap") == 0 && i + 1 < argc) {
            if (sscanf(argv[++i], "%d,%d", &tap_x, &tap_y) != 2) {
                fprintf(stderr, "--tap wants X,Y\n");
                return 2;
            }
        } else if (strcmp(argv[i], "--tap-first") == 0) {
            tap_first = 1;
        } else if (strcmp(argv[i], "--tour") == 0) {
            tour = 1;
        } else if (strcmp(argv[i], "--no-tour") == 0) {
            tour = 0;
        } else if (strcmp(argv[i], "--stats") == 0) {
            want_stats = 1;
        } else if (strcmp(argv[i], "--dump-tree") == 0) {
            want_tree = 1;
        } else if (strcmp(argv[i], "--probe-overflow") == 0) {
            probe_overflow = 1;
        } else if (strcmp(argv[i], "--timing") == 0) {
            want_timing = 1;
        } else if (strcmp(argv[i], "--invalidate") == 0) {
            invalidate_each_frame = 1;
        } else if (strcmp(argv[i], "--emit-shot") == 0 && i + 1 < argc) {
            shot_path = argv[++i];
        } else if (strcmp(argv[i], "--shot-scale") == 0 && i + 1 < argc) {
            shot_scale = atoi(argv[++i]);
            if (shot_scale != 1 && shot_scale != 2) {
                fprintf(stderr, "--shot-scale is 1 or 2, not %d\n", shot_scale);
                return 2;
            }
        } else if (strcmp(argv[i], "--key") == 0 && i + 1 < argc) {
            if (key_count >= SIM_MAX_SLIDES) {
                fprintf(stderr, "--key is limited to %d presses\n", SIM_MAX_SLIDES);
                return 2;
            }
            if (strcmp(argv[i + 1], "next") == 0) {
                keys[key_count++] = 1;
            } else if (strcmp(argv[i + 1], "prev") == 0) {
                keys[key_count++] = -1;
            } else {
                fprintf(stderr, "--key takes 'next' or 'prev', not '%s'\n", argv[i + 1]);
                return 2;
            }
            ++i;
        } else if (strcmp(argv[i], "--headless") == 0) {
            headless = 1;
        } else if (strcmp(argv[i], "--scale") == 0 && i + 1 < argc) {
            scale = atoi(argv[++i]);
            if (scale < 1 || scale > 8) {
                fprintf(stderr, "bad --scale (1..8): %s\n", argv[i]);
                return 2;
            }
        } else if (strcmp(argv[i], "--verbose") == 0) {
            verbose = 1;
        } else if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
            sim_usage(argv[0]);
            return 0;
        } else {
            fprintf(stderr, "unknown option: %s\n", argv[i]);
            sim_usage(argv[0]);
            return 2;
        }
    }

    if (sim_fb_init(&g_fb, width, height) != 0) {
        fprintf(stderr, "cannot allocate a %dx%d frame buffer\n", width, height);
        return 2;
    }
    printf("panel=%s shape=%s size=%dx%d backend=%s\n", panel->name,
           sim_shape_name(panel->shape), width, height, sim_port_backend());

    windowed = !headless && (strcmp(sim_port_backend(), "none") != 0);
    if (windowed) {
        if (sim_port_open("L_CT4IT02_1698W simulator", width, height, scale,
                          panel->shape == SIM_SHAPE_ROUND) != 0) {
            fprintf(stderr, "cannot open the window; use --headless to skip it\n");
            sim_fb_deinit(&g_fb);
            return 2;
        }
        /* A window that closes after three frames is a window nobody sees.  With no
         * explicit budget a windowed run lives until the user closes it; --frames and
         * --duration still win when given, which is what every gate uses. */
        if (!frames_given && duration_s <= 0.0) {
            frames = INT_MAX;
        }
        printf("[sim] window %dx%d scale %d - close it to end the run\n",
               width, height, scale);
        /* What actually moves the screen depends on the scene: the product pages
         * take LEFT/RIGHT, a demo page takes a flick, and the verification page
         * takes nothing at all.  One sentence for all three was wrong twice. */
        if (scene == SIM_SCENE_DEMO) {
            printf("[sim] demo page: flick to swipe (40 px inside 600 ms), "
                   "a click only asks for a screenshot\n");
        } else if (scene == SIM_SCENE_APP || scene == SIM_SCENE_WATCH) {
            printf("[sim] product screens: LEFT/RIGHT step the ring; a page that "
                   "binds touch also takes the mouse\n");
        } else {
            printf("[sim] verification page: it has no navigation; --scene app "
                   "opens the product screens\n");
        }
        /* Flushed now: a redirected stdout is fully buffered, and a hint that only
         * appears when the run ends is a hint nobody reads. */
        fflush(stdout);
    }
    /* --timing measures the scene build separately from the frame loop: a slow
     * first frame is usually the product's own setup, not the renderer. */
    timing_build_start_us = sim_port_ticks_us();

    sim_shim_bind(&g_fb);
    sim_shim_set_verbose(verbose);

    if (probe_overflow) {
        /* The frame buffer's only guard is the bounds check in liot_lcd_write.
         * Run it through the production path rather than trusting that the code
         * is still there. */
        int rejected = sim_shim_lcd_probe_overflow();

        printf("overflow_probe=%s rejected=%u\n", rejected ? "rejected" : "ACCEPTED",
               (unsigned)sim_shim_lcd_overflows());
        sim_fb_deinit(&g_fb);
        return rejected ? 0 : 1;
    }

    if (scene == SIM_SCENE_UI) {
        /* The product path owns lv_init, the display driver and the tick. */
        if (sim_build_ui_scene(width, height) != 0) {
            fprintf(stderr, "cannot build the ui scene\n");
            return 2;
        }
        if (verbose) {
            printf("ui scene built, rendering %d frame(s)\n", frames);
        }
#ifdef SIM_FEATURE_DEMO
    } else if (scene == SIM_SCENE_DEMO) {
        /* The demo thread owns LVGL from lv_init() onwards: the product's own
         * display driver is registered by the page, not by the simulator, so a
         * page that draws through liot_lcd_* lands in the same g_fb that
         * present() and --snapshot read.  The page is 360x360 like the panel it
         * was written for; --size would move the flush geometry out from under
         * code that hard-codes it. */
        if (width != 360 || height != 360) {
            fprintf(stderr, "the demo scene is 360x360; --size %dx%d is refused\n",
                    width, height);
            return 2;
        }
        if (demo_name == NULL) {
            fprintf(stderr, "--scene demo needs --demo <name> (this build has: %s)\n",
                    sim_demo_names());
            return 2;
        }
        if (sim_demo_start(demo_name) != 0) {
            return 2;
        }
        if (verbose) {
            printf("demo scene built (%s from %s), rendering %d frame(s)\n",
                   demo_name, sim_demo_source(demo_name), frames);
        }
#endif
    } else if (scene == SIM_SCENE_APP || scene == SIM_SCENE_WATCH) {
        if (scene == SIM_SCENE_WATCH && screen == NULL) {
            screen = "time";   /* the watch scene is the time screen, kept as an alias */
        }
        if (sim_build_app_scene(width, height, screen, &clock) != 0) {
            fprintf(stderr, "cannot build the app scene\n");
            return 2;
        }
        if (verbose) {
            printf("app scene built (%s), rendering %d frame(s)\n",
                   (screen != NULL) ? screen : "product entry: setup_ui()", frames);
        }
    } else {
        lv_init();

        g_buf0 = (lv_color_t *)malloc((size_t)width * (size_t)height * sizeof(lv_color_t));
        g_buf1 = (lv_color_t *)malloc((size_t)width * (size_t)height * sizeof(lv_color_t));
        if (g_buf0 == NULL || g_buf1 == NULL) {
            fprintf(stderr, "cannot allocate LVGL draw buffers for %dx%d\n", width, height);
            return 2;
        }
        lv_disp_draw_buf_init(&g_draw_buf, g_buf0, g_buf1, (uint32_t)(width * height));

        lv_disp_drv_init(&g_disp_drv);
        g_disp_drv.hor_res = (lv_coord_t)width;
        g_disp_drv.ver_res = (lv_coord_t)height;
        g_disp_drv.flush_cb = sim_flush_cb;
        g_disp_drv.draw_buf = &g_draw_buf;
        g_disp_drv.full_refresh = 0;
        g_disp_drv.direct_mode = 1;
        lv_disp_drv_register(&g_disp_drv);

        sim_build_scene(width, height);
        if (verbose) {
            printf("scene built, rendering %d frame(s)\n", frames);
        }
    }

    if (demo_list) {
#ifdef SIM_FEATURE_DEMO
        sim_demo_list();
        return 0;
#else
        fprintf(stderr, "--demo-list needs --feature demo; the default build has no "
                        "demo pages\n");
        return 2;
#endif
    }

#ifdef SIM_FEATURE_DEMO
    if (shim_selftest) {
        int failures = sim_shim_queue_selftest() + sim_shim_pwrkey_selftest() +
                       sim_port_mouse_selftest();

        printf("shim_selftest=%s\n", (failures == 0) ? "ok" : "FAIL");
        return (failures == 0) ? 0 : 1;
    }
#else
    if (shim_selftest) {
        fprintf(stderr, "--shim-selftest needs --feature demo; the default build has "
                        "no queue or power-key stand-in\n");
        return 2;
    }
#endif

    if (scene == SIM_SCENE_DEMO && demo_name == NULL) {
        fprintf(stderr, "--scene demo needs --demo <name>\n");
        return 2;
    }
    if (scene != SIM_SCENE_DEMO && demo_name != NULL) {
        fprintf(stderr, "--demo only applies to --scene demo\n");
        return 2;
    }
#ifdef SIM_FEATURE_DEMO
    if (demo_name != NULL && !sim_demo_available(demo_name)) {
        fprintf(stderr, "unknown demo '%s' (this build has: %s)\n",
                demo_name, sim_demo_names());
        return 2;
    }
#endif
    if (pwrkey_event != NULL) {
#if !defined(SIM_FEATURE_DEMO) && !defined(SIM_FEATURE_BOARD_MAP)
        fprintf(stderr, "--pwrkey needs a build with --feature demo or board_map\n");
        return 2;
#else
        if (sim_shim_pwrkey_inject_named("probe") == 0 ||
            sim_shim_pwrkey_inject_named(pwrkey_event) != 0) {
            fprintf(stderr, "--pwrkey takes press, long, release or click: %s\n", pwrkey_event);
            return 2;
        }
        /* The probe above only validates the name: the event itself is injected at
         * frame 2, after the page exists, so a press cannot be swallowed by setup. */
        sim_shim_pwrkey_reset();
#endif
    }

    if (goto_screen != NULL) {
        if (scene != SIM_SCENE_APP && scene != SIM_SCENE_WATCH) {
            fprintf(stderr, "--goto needs the app or watch scene\n");
            return 2;
        }
        if (sim_screen_find(goto_screen) == NULL) {
            /* Fail before rendering: a switch that cannot happen should not
             * cost 40 frames to discover. */
            int si;
            size_t screen_count = sizeof(g_sim_screens) / sizeof(g_sim_screens[0]);
            fprintf(stderr, "no app screen named '%s' to switch to\n", goto_screen);
            fprintf(stderr, "compiled screens:");
            for (si = 0; (size_t)si < screen_count; ++si) {
                fprintf(stderr, " %s", g_sim_screens[si].name);
            }
            fprintf(stderr, "\n");
            return 2;
        }
    }

    /* The two output channels describe different things once --size moves the shim
     * framebuffer away from the LVGL display: the snapshot is the framebuffer, the shot
     * is the display (ui_scrshot is the firmware's, and the firmware has no --size).
     * Refusing beats writing a PPM that no SHOT log can ever match. */
    if (scene == SIM_SCENE_DEMO && shot_path != NULL) {
        /* --emit-shot goes through the firmware's ui_scrshot pipeline, which the demo
         * page never feeds; --snapshot reads the panel buffer and works. */
        fprintf(stderr, "--emit-shot needs a product scene; the demo scene uses "
                        "--snapshot\n");
        return 2;
    }
    if (scene != SIM_SCENE_DEMO && shot_path != NULL && snapshot != NULL &&
        ((int)lv_disp_get_hor_res(NULL) != g_fb.width ||
         (int)lv_disp_get_ver_res(NULL) != g_fb.height)) {
        fprintf(stderr, "--snapshot is the %dx%d framebuffer but --emit-shot captures the "
                        "%dx%d display; --size moved them apart, so pick one\n",
                g_fb.width, g_fb.height,
                (int)lv_disp_get_hor_res(NULL), (int)lv_disp_get_ver_res(NULL));
        return 2;
    }

    int demo_input_base = -1;
    int script_frame = 0;
    int pwrkey_sent = 0;
    /* A scripted tap runs after the scripted slides, so one run can express
     * "swipe to a cell, then tap it" - the path the menu is entered by. With no
     * slides it stays on frames 1 and 2. */
    int tap_frame = SIM_SLIDE_FIRST_FRAME + slide_count * SIM_SLIDE_SPACING;
    int slide_base_frame = SIM_SLIDE_FIRST_FRAME;
    if (tap_first && tap_x >= 0) {
        tap_frame = SIM_SLIDE_FIRST_FRAME;
        slide_base_frame = tap_frame + 2 + SIM_TAP_FIRST_SETTLE;
    }

    t0 = sim_now_ms();
    timing_build_us = sim_port_ticks_us() - timing_build_start_us;
    loop_start_us = sim_port_ticks_us();
    for (frame = 0; frame < frames; ++frame) {
        /* --duration ends the loop on wall time, not frame count: the soak asks
         * "does it survive ten minutes of running", which a frame budget only
         * answers if the throughput is already known. */
        if (duration_s > 0.0 &&
            (double)(sim_port_ticks_us() - loop_start_us) >= duration_s * 1000000.0) {
            break;
        }
        rendered++;
        frame_start_us = sim_port_ticks_us();
        /* Product scenes have their page up before the loop starts; a demo page does
         * not.  Its script clock waits for its touch callback: the panel's first
         * flush comes before that, and a sample delivered then is dropped. */
        script_frame = (scene == SIM_SCENE_DEMO) ? -1 : frame;
        if (scene == SIM_SCENE_DEMO && demo_input_base < 0 && sim_shim_touch_ready()) {
            demo_input_base = frame;
        }
        if (scene == SIM_SCENE_DEMO && demo_input_base >= 0) {
            script_frame = frame - demo_input_base;
        }
        if (scene != SIM_SCENE_VERIFY) {
            /* Drive the 1 ms LVGL tick timer through the virtual clock, the
             * way the device's periodic timer does, then hand any queued touch
             * samples to the product's callback.  Frame 1 presses, frame 2
             * releases: one deterministic tap. */
            sim_shim_advance(SIM_TICK_MS);
            /* Scripted input first, for every scene that has a page: --tap and
             * --slide become touch samples on the product's own path (ui_touch.c
             * drains them on its indev read), so the demo pages take input the same
             * way the product scenes do.  Delivering a sample only calls a callback
             * that enqueues it, which is safe while the demo thread is parked.
             *
             * A demo page is not listenable at frame 1: it spends its own boot in
             * lv_init() and the panel bring-up.  script_frame starts counting at the
             * frame of its first flush, so the same --tap works on both. */
            if (tap_x >= 0 && script_frame == tap_frame) {
                sim_input_touch(tap_x, tap_y, 0);
            }
            if (tap_x >= 0 && script_frame == tap_frame + 1) {
                sim_input_touch(tap_x, tap_y, 1);
            }
            {
                int si;
                for (si = 0; si < slide_count; ++si) {
                    int base = slide_base_frame + si * SIM_SLIDE_SPACING;
                    if (script_frame == base) {
                        sim_input_touch(slide[si][0], slide[si][1], 0);
                    } else if (script_frame > base && script_frame <= base + SIM_SLIDE_STEPS) {
                        int step = script_frame - base;
                        sim_input_touch(slide[si][0] + (slide[si][2] - slide[si][0]) * step /
                                                          SIM_SLIDE_STEPS,
                                        slide[si][1] + (slide[si][3] - slide[si][1]) * step /
                                                          SIM_SLIDE_STEPS,
                                        2);
                    } else if (script_frame == base + SIM_SLIDE_STEPS + 1) {
                        sim_input_touch(slide[si][2], slide[si][3], 1);
                    }
                }
            }
            sim_input_deliver();
#ifdef SIM_FEATURE_DEMO
            if (scene == SIM_SCENE_DEMO) {
                /* One slice of the demo thread, with the clock already advanced (so its
                 * own 1 ms LVGL tick timer has fired) and this frame's input already
                 * queued: the page sees the device's order - samples land while it is
                 * parked, its indev read drains them on the next slice. */
                sim_demo_step();
                /* A demo page spends its first frames in lv_init() and the panel
                 * bring-up, so frame 2 of the loop is not necessarily a frame whose
                 * page has registered a handler yet.  Waiting for that registration
                 * (not for a frame number) is what makes --pwrkey reliable: the event
                 * lands on the first frame the page can hear it, and that frame is the
                 * same every run because the demo thread advances one slice per frame.
                 * Firing blindly at frame 2 lost the event whenever a slow boot (cold
                 * cache, busy machine) pushed registration past it. */
                if (pwrkey_event != NULL && !pwrkey_sent && frame >= 2 &&
                    sim_shim_pwrkey_ready()) {
                    pwrkey_sent = (sim_shim_pwrkey_inject_named(pwrkey_event) == 0);
                }
            }
#endif
#ifdef SIM_FEATURE_BOARD_MAP
            if (scene == SIM_SCENE_APP && pwrkey_event != NULL) {
                /* The map samples the key level instead of taking the callback, so a
                 * press and a release have to land on different frames: down at frame
                 * 2, up at frame 15. That is ~200 ms of virtual time, well under the
                 * 1500 ms shutdown threshold, i.e. exactly one cursor step. */
                if (frame == 2) {
                    (void)sim_shim_pwrkey_inject_named("press");
                } else if (frame == 15) {
                    (void)sim_shim_pwrkey_inject_named("release");
                }
            }
#endif
            if (goto_screen != NULL && frame == 2) {
                /* The same frame the tap releases: by then the first screen has
                 * been through a flush, so the switch starts from a drawn frame. */
                if (sim_screen_goto(goto_screen) != 0) {
                    fprintf(stderr, "cannot switch to screen '%s'\n", goto_screen);
                    return 2;
                }
            }
        } else {
            lv_tick_inc(SIM_TICK_MS);
        }
        if (invalidate_each_frame) {
            /* Mark the whole screen dirty: the loop then pays for a full 360x360
             * render every frame, which is the cost the dirty-rect work targets. */
            lv_obj_invalidate(lv_scr_act());
        }
        if (key_count > 0 && (scene == SIM_SCENE_APP || scene == SIM_SCENE_WATCH)) {
            int ki;
            for (ki = 0; ki < key_count; ++ki) {
                if (frame == SIM_SLIDE_FIRST_FRAME + ki * SIM_SLIDE_SPACING) {
                    sim_step_screen(keys[ki]);
                }
            }
        }
        if (scene != SIM_SCENE_DEMO) {
            /* The demo page pumps LVGL itself, on its own thread. */
            lv_timer_handler();
        }
        if (windowed) {
            sim_port_present(&g_fb);
            if (sim_port_pump()) {
                if (verbose) {
                    printf("quit requested at frame %d\n", frame);
                }
                break;
            }
            if (scene != SIM_SCENE_VERIFY) {
                /* A demo page draws the same framebuffer, so the mouse is the same
                 * finger here: its samples are delivered on the next frame, while the
                 * page's thread is parked. */
                sim_poll_mouse();
            }
            if (scene == SIM_SCENE_APP || scene == SIM_SCENE_WATCH) {
                int key = sim_port_take_key();
                if (key != SIM_KEY_NONE) {
                    sim_step_screen(key == SIM_KEY_NEXT ? 1 : -1);
                }
            }
            /* Keep the frame rate honest: without this the loop spins as fast
             * as the CPU allows and the window appears to blink. */
            sim_port_delay(SIM_TICK_MS);
        }
        {
            unsigned long long frame_us = sim_port_ticks_us() - frame_start_us;
            if (frame == 0) {
                timing_first_frame_us = frame_us;
            } else {
                timing_steady_us += frame_us;
                ++timing_frames;
            }
        }
    }
    lv_refr_now(NULL);
    t1 = sim_now_ms();

#ifdef SIM_FEATURE_DEMO
    if (scene == SIM_SCENE_DEMO && pwrkey_event != NULL && sim_shim_pwrkey_delivered() == 0u) {
        /* Silence here is what made a lost click look like a page bug: say it. */
        fprintf(stderr, "[sim] --pwrkey %s was never delivered: no page registered a "
                        "handler\n", pwrkey_event);
    }
#endif

    if (shot_path != NULL) {
        /* After the loop, so the shot is the settled frame the snapshot would
         * have been taken from - the two are meant to be the same picture. */
        if (scene == SIM_SCENE_VERIFY) {
            fprintf(stderr, "--emit-shot needs a scene with a display\n");
            return 2;
        }
        if (sim_shot_capture(shot_path, shot_scale) != 0) {
            return 2;
        }
    }

    if (snapshot != NULL) {
        int round_mask = snapshot_round && panel->shape == SIM_SHAPE_ROUND;

        if (snapshot_round && !round_mask && verbose) {
            printf("panel %s is not round; the snapshot stays the full square frame\n",
                   panel->name);
        }
        if ((round_mask ? sim_fb_write_ppm_round(&g_fb, snapshot)
                        : sim_fb_write_ppm(&g_fb, snapshot)) != 0) {
            fprintf(stderr, "cannot write snapshot: %s\n", snapshot);
            return 2;
        }
        if (verbose) {
            printf("snapshot written: %s\n", snapshot);
        }
    }

    if (verbose && (scene == SIM_SCENE_APP || scene == SIM_SCENE_WATCH)) {
        printf("active screen after %d frame(s): %s\n", rendered, sim_active_screen_name());
    }

    if (want_tree) {
        /* After the frames, so the tree is the state the snapshot shows. The screen
         * name goes on its own line: a downstream check needs to know which screen it
         * is looking at, and "other" means the product switched pages behind our back. */
        printf("TREE-SCREEN %s\n", sim_active_screen_name());
        sim_dump_tree(lv_scr_act(), 0);
        /* Dialogs live on the top layer, not under the screen: a msgbox opened by a
         * click is invisible to a screen-only walk, which looks exactly like "the
         * click did nothing". */
        printf("TREE-LAYER top\n");
        sim_dump_tree(lv_layer_top(), 0);
        printf("TREE-END\n");
    }

    if (want_timing) {
        /* steady_us excludes frame 0: the first frame carries the product's
         * setup and the first full-screen flush, which is a different number
         * from what the loop costs per frame once it is warm. */
        double steady_us = (timing_frames > 0ull)
                               ? (double)timing_steady_us / (double)timing_frames
                               : 0.0;
        printf("timing frames=%llu build_us=%llu first_frame_us=%llu steady_us=%.1f\n",
               timing_frames + 1ull, timing_build_us, timing_first_frame_us, steady_us);
    }

    if (want_stats) {
        printf("frames=%d flushes=%d timers=%u input=%d lcd_writes=%u lcd_overflow=%u dirty=%d elapsed_ms=%lld\n",
               rendered, g_flush_count, (unsigned)sim_shim_timer_fires(),
               sim_input_delivered(), (unsigned)sim_shim_lcd_writes(),
               (unsigned)sim_shim_lcd_overflows(), g_fb.dirty, t1 - t0);
    }

    free(g_buf1);
    free(g_buf0);
    if (windowed) {
        printf("[sim] window closed after %d frame(s)\n", rendered);
        sim_port_close();
    }
    sim_fb_deinit(&g_fb);
    return 0;
}
