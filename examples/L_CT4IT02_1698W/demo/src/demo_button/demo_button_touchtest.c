/**
 * @file demo_button_touchtest.c
 * @brief Touch Test page for L_CT4IT02_1698W: rings, follow dot and calibration grid
 *
 * @details
 * Adapted from the ui-watch Touch Test app but kept inside demo_button:
 *  - display/LVGL come from ui_panel_begin() (ui_widgets.c);
 *  - touch, coordinate mapping and swipe recognition come from ui_touch_begin();
 *  - all judging math lives in demo_button_touchtest_core.h (host-tested);
 *  - this file only owns the LVGL objects, event glue and bench logging.
 *
 * Classic mode shows five rings (centre plus four diagonal targets). Tapping a
 * ring turns it green and counts it once. A white dot follows the finger and
 * the top label reports the mapped (x, y) plus distance from the centre.
 * Swipe left to enter the calibration grid: one target at a time, three probes
 * per target, with signed dx/dy and centred/hit/miss verdicts. Swipe right
 * leaves the grid; it never closes the demo and never takes over PWRKEY.
 *
 * Bench builds (DEMO_ATCMD_UI_EN) also pump ui_control_at_service() so the
 * existing AT+UI injection and AT+SCRSHOT frame capture drive this page.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-17
 * @version 1.0
 */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "lvgl.h"
#include "liot_log.h"
#include "liot_os.h"

#include "demo_button_touchtest_core.h"
#include "demo_button_touchtest_version_core.h"
#include "ui_touch.h"
#include "ui_widgets.h"

#if defined(DEMO_ATCMD_UI_EN)
#include "ui_control_at.h"
#endif

#define DEMO_BUTTON_TOUCHTEST_TAG           "[touchtest]"
#define DEMO_BUTTON_TOUCHTEST_GRID_MARKER   (4)

#define DEMO_BUTTON_TOUCHTEST_COLOR_BG          0x000000u
#define DEMO_BUTTON_TOUCHTEST_COLOR_TEXT        0xE8F1F5u
#define DEMO_BUTTON_TOUCHTEST_COLOR_TEXT_DIM    0x93A4AEu
#define DEMO_BUTTON_TOUCHTEST_COLOR_RING_IDLE   0x3A4A55u
#define DEMO_BUTTON_TOUCHTEST_COLOR_RING_HIT    0x00E676u
#define DEMO_BUTTON_TOUCHTEST_COLOR_GUIDE       0x22303Au
#define DEMO_BUTTON_TOUCHTEST_COLOR_RING_GRID   0xFFB300u

typedef struct {
    lv_obj_t *root;
    lv_obj_t *coord_label;
    lv_obj_t *stats_label;
    lv_obj_t *dot;
    lv_obj_t *targets[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT];

    demo_button_touchtest_geometry_t geometry;
    demo_button_touchtest_point_t target_points[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT];
    bool target_hit[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT];

    uint32_t press_count;
    uint32_t hit_count;
    const char *state_text;

    bool press_active;
    bool gesture_seen;
    demo_button_touchtest_point_t press_point;
    int32_t last_x;
    int32_t last_y;

    bool grid_mode;
    lv_obj_t *grid_ring;
    lv_obj_t *grid_center;
    demo_button_touchtest_point_t grid_points[DEMO_BUTTON_TOUCHTEST_GRID_MAX_POINTS];
    int32_t grid_count;
    int32_t grid_index;
    int32_t grid_repeat;
    int32_t grid_sum_dx;
    int32_t grid_sum_dy;
    uint32_t grid_centered;
    uint32_t grid_hit;
    uint32_t grid_miss;
} demo_button_touchtest_owner_t;

static demo_button_touchtest_owner_t s_owner;
static bool s_grid_toggle_pending;
static bool s_grid_exit_pending;
static ui_touch_chip_info_t s_tp_chip_info;
static bool s_tp_chip_info_loaded;
static bool s_tp_first_touch_logged;

static const char *demo_button_touchtest_verdict_name(
    demo_button_touchtest_verdict_t verdict)
{
    switch (verdict) {
    case DEMO_BUTTON_TOUCHTEST_VERDICT_CENTERED:
        return "centered";
    case DEMO_BUTTON_TOUCHTEST_VERDICT_HIT:
        return "hit";
    default:
        return "miss";
    }
}

static void demo_button_touchtest_log_chip_version(void)
{
    char line[DEMO_BUTTON_TOUCHTEST_VERSION_LINE_MAX];
    demo_button_touchtest_version_t version = {0};
    demo_button_touchtest_fw_verdict_t verdict;

    if (!s_tp_chip_info_loaded || !s_tp_chip_info.valid) {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " tp chip_info=unavailable\n");
        return;
    }

    version.valid = true;
    version.fw_main = s_tp_chip_info.fw_main;
    version.fw_argu = s_tp_chip_info.fw_argu;
    version.prj_id = s_tp_chip_info.prj_id;
    version.builtin_valid = s_tp_chip_info.builtin_valid;
    version.expected_main = s_tp_chip_info.expected_main;
    version.expected_argu = s_tp_chip_info.expected_argu;
    version.expected_prj = s_tp_chip_info.expected_prj;

    verdict = demo_button_touchtest_fw_compare(&version);
    if (demo_button_touchtest_fmt_version(&version, line, sizeof(line))) {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " %s\n", line);
    }
    if (demo_button_touchtest_fmt_latest(&version, verdict, line, sizeof(line))) {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " %s\n", line);
    }
}

static lv_obj_t *demo_button_touchtest_create_label(lv_obj_t *root,
                                                    lv_align_t align,
                                                    int32_t y_offset,
                                                    uint32_t color,
                                                    const lv_font_t *font)
{
    lv_obj_t *label = lv_label_create(root);

    if (label == NULL) {
        return NULL;
    }

    lv_obj_align(label, align, 0, (lv_coord_t)y_offset);
    lv_obj_set_style_text_color(label, lv_color_hex(color), 0);
    lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
    if (font != NULL) {
        lv_obj_set_style_text_font(label, font, 0);
    }
    lv_obj_clear_flag(label, LV_OBJ_FLAG_CLICKABLE);
    return label;
}

static lv_obj_t *demo_button_touchtest_create_ring(lv_obj_t *root, int32_t diameter)
{
    lv_obj_t *ring = lv_obj_create(root);

    if (ring == NULL) {
        return NULL;
    }

    lv_obj_remove_style_all(ring);
    lv_obj_set_size(ring, (lv_coord_t)diameter, (lv_coord_t)diameter);
    lv_obj_set_style_radius(ring, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_opa(ring, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(ring, 2, 0);
    lv_obj_set_style_border_color(ring,
                                  lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_RING_IDLE), 0);
    lv_obj_clear_flag(ring, LV_OBJ_FLAG_CLICKABLE);
    return ring;
}

static void demo_button_touchtest_refresh_stats(demo_button_touchtest_owner_t *owner)
{
    if ((owner == NULL) || (owner->stats_label == NULL)) {
        return;
    }

    if (owner->grid_mode) {
        if (owner->grid_index >= owner->grid_count) {
            lv_label_set_text_fmt(owner->stats_label,
                                  "grid done c=%u h=%u m=%u",
                                  (unsigned)owner->grid_centered,
                                  (unsigned)owner->grid_hit,
                                  (unsigned)owner->grid_miss);
        } else {
            lv_label_set_text_fmt(owner->stats_label,
                                  "grid %d/%d r%d/%d c=%u h=%u m=%u",
                                  (int)(owner->grid_index + 1),
                                  (int)owner->grid_count,
                                  (int)(owner->grid_repeat + 1),
                                  (int)DEMO_BUTTON_TOUCHTEST_GRID_REPEATS,
                                  (unsigned)owner->grid_centered,
                                  (unsigned)owner->grid_hit,
                                  (unsigned)owner->grid_miss);
        }
        return;
    }

    lv_label_set_text_fmt(owner->stats_label,
                          "p=%u hit=%u/%u %s",
                          (unsigned)owner->press_count,
                          (unsigned)owner->hit_count,
                          (unsigned)DEMO_BUTTON_TOUCHTEST_TARGET_COUNT,
                          owner->state_text != NULL ? owner->state_text : "idle");
}

static void demo_button_touchtest_apply_press(demo_button_touchtest_owner_t *owner,
                                              demo_button_touchtest_point_t press)
{
    demo_button_touchtest_point_t dot_top_left;
    int32_t distance;
    int32_t hit_index;

    if ((owner == NULL) || (owner->root == NULL)) {
        return;
    }

    owner->state_text = "down";
    if (demo_button_touchtest_clamp_dot(&owner->geometry, press, &dot_top_left)) {
        lv_obj_set_pos(owner->dot, (lv_coord_t)dot_top_left.x, (lv_coord_t)dot_top_left.y);
        lv_obj_clear_flag(owner->dot, LV_OBJ_FLAG_HIDDEN);
    }

    distance = demo_button_touchtest_distance_from_center(&owner->geometry, press);
    if (owner->coord_label != NULL) {
        lv_label_set_text_fmt(owner->coord_label,
                              "x=%d y=%d r=%d",
                              (int)press.x,
                              (int)press.y,
                              (int)distance);
    }

    /* Grid mode judges one target per release; classic rings are hidden and
     * must not collect hits there. */
    hit_index = owner->grid_mode ? -1
                                 : demo_button_touchtest_hit_target(&owner->geometry,
                                                                    owner->target_points,
                                                                    press);
    if ((hit_index >= 0) && !owner->target_hit[hit_index]) {
        owner->target_hit[hit_index] = true;
        owner->hit_count++;
        if (owner->targets[hit_index] != NULL) {
            lv_obj_set_style_border_color(owner->targets[hit_index],
                                          lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_RING_HIT), 0);
            lv_obj_set_style_bg_color(owner->targets[hit_index],
                                      lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_RING_HIT), 0);
            lv_obj_set_style_bg_opa(owner->targets[hit_index], LV_OPA_30, 0);
        }
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " target=%d hit=%u/%u\n",
                   (int)hit_index,
                   (unsigned)owner->hit_count,
                   (unsigned)DEMO_BUTTON_TOUCHTEST_TARGET_COUNT);
    }

    demo_button_touchtest_refresh_stats(owner);
}

static void demo_button_touchtest_release(demo_button_touchtest_owner_t *owner, bool lost)
{
    if ((owner == NULL) || (owner->root == NULL)) {
        return;
    }

    if (owner->dot != NULL) {
        lv_obj_add_flag(owner->dot, LV_OBJ_FLAG_HIDDEN);
    }
    owner->state_text = lost ? "lost" : "up";
    demo_button_touchtest_refresh_stats(owner);
}

static void demo_button_touchtest_grid_show_current(demo_button_touchtest_owner_t *owner)
{
    demo_button_touchtest_point_t target;
    int32_t ring_radius;
    const int32_t marker = DEMO_BUTTON_TOUCHTEST_GRID_MARKER;

    if ((owner == NULL) || (owner->grid_ring == NULL) || (owner->grid_center == NULL)) {
        return;
    }
    if (!owner->grid_mode || (owner->grid_index >= owner->grid_count)) {
        lv_obj_add_flag(owner->grid_ring, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(owner->grid_center, LV_OBJ_FLAG_HIDDEN);
        return;
    }

    target = owner->grid_points[owner->grid_index];
    ring_radius = demo_button_touchtest_ring_radius(&owner->geometry);
    lv_obj_set_pos(owner->grid_ring,
                   (lv_coord_t)(target.x - ring_radius),
                   (lv_coord_t)(target.y - ring_radius));
    lv_obj_set_pos(owner->grid_center,
                   (lv_coord_t)(target.x - marker / 2),
                   (lv_coord_t)(target.y - marker / 2));
    lv_obj_clear_flag(owner->grid_ring, LV_OBJ_FLAG_HIDDEN);
    lv_obj_clear_flag(owner->grid_center, LV_OBJ_FLAG_HIDDEN);
}

static void demo_button_touchtest_grid_set_mode(demo_button_touchtest_owner_t *owner,
                                                bool enabled)
{
    int32_t index;

    if (owner == NULL) {
        return;
    }
    if (enabled && (owner->grid_count <= 0)) {
        return;
    }

    if (enabled) {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid start points=%d repeats=%d tol=%d ring=%d\n",
                   (int)owner->grid_count,
                   (int)DEMO_BUTTON_TOUCHTEST_GRID_REPEATS,
                   (int)DEMO_BUTTON_TOUCHTEST_CENTERED_TOLERANCE_PX,
                   (int)demo_button_touchtest_ring_radius(&owner->geometry));
    } else {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid stop idx=%d/%d\n",
                   (int)owner->grid_index,
                   (int)owner->grid_count);
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid stop c=%u h=%u m=%u\n",
                   (unsigned)owner->grid_centered,
                   (unsigned)owner->grid_hit,
                   (unsigned)owner->grid_miss);
    }

    owner->grid_mode = enabled;
    owner->grid_index = 0;
    owner->grid_repeat = 0;
    owner->grid_sum_dx = 0;
    owner->grid_sum_dy = 0;
    owner->grid_centered = 0u;
    owner->grid_hit = 0u;
    owner->grid_miss = 0u;

    for (index = 0; index < DEMO_BUTTON_TOUCHTEST_TARGET_COUNT; index++) {
        if (owner->targets[index] == NULL) {
            continue;
        }
        if (enabled) {
            lv_obj_add_flag(owner->targets[index], LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_clear_flag(owner->targets[index], LV_OBJ_FLAG_HIDDEN);
        }
    }

    owner->state_text = enabled ? "grid" : "idle";
    demo_button_touchtest_grid_show_current(owner);
    demo_button_touchtest_refresh_stats(owner);
}

static void demo_button_touchtest_grid_record(demo_button_touchtest_owner_t *owner,
                                              demo_button_touchtest_point_t press)
{
    demo_button_touchtest_probe_result_t result;
    demo_button_touchtest_point_t target;

    if ((owner == NULL) || !owner->grid_mode ||
        (owner->grid_index >= owner->grid_count)) {
        return;
    }

    target = owner->grid_points[owner->grid_index];
    if (!demo_button_touchtest_probe(&owner->geometry, target, press, &result)) {
        return;
    }

    switch (result.verdict) {
    case DEMO_BUTTON_TOUCHTEST_VERDICT_CENTERED:
        owner->grid_centered++;
        break;
    case DEMO_BUTTON_TOUCHTEST_VERDICT_HIT:
        owner->grid_hit++;
        break;
    default:
        owner->grid_miss++;
        break;
    }
    owner->grid_sum_dx += result.dx;
    owner->grid_sum_dy += result.dy;

    liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid idx=%d/%d rep=%d\n",
               (int)owner->grid_index,
               (int)owner->grid_count,
               (int)(owner->grid_repeat + 1));
    liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid target=(%d,%d) press=(%d,%d)\n",
               (int)target.x,
               (int)target.y,
               (int)press.x,
               (int)press.y);
    liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid dx=%d dy=%d err=%d %s\n",
               (int)result.dx,
               (int)result.dy,
               (int)result.error,
               demo_button_touchtest_verdict_name(result.verdict));

    owner->grid_repeat++;
    if (owner->grid_repeat >= DEMO_BUTTON_TOUCHTEST_GRID_REPEATS) {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid avg target=(%d,%d) dx=%d dy=%d\n",
                   (int)target.x,
                   (int)target.y,
                   (int)(owner->grid_sum_dx / DEMO_BUTTON_TOUCHTEST_GRID_REPEATS),
                   (int)(owner->grid_sum_dy / DEMO_BUTTON_TOUCHTEST_GRID_REPEATS));
        owner->grid_index++;
        owner->grid_repeat = 0;
        owner->grid_sum_dx = 0;
        owner->grid_sum_dy = 0;
        if (owner->grid_index >= owner->grid_count) {
            liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " grid done points=%d c=%u h=%u m=%u\n",
                       (int)owner->grid_count,
                       (unsigned)owner->grid_centered,
                       (unsigned)owner->grid_hit,
                       (unsigned)owner->grid_miss);
        }
        demo_button_touchtest_grid_show_current(owner);
    }
    demo_button_touchtest_refresh_stats(owner);
}

static bool demo_button_touchtest_read_point(int32_t *x_out, int32_t *y_out)
{
    lv_indev_t *indev = lv_indev_get_act();
    lv_point_t point;

    if (indev == NULL) {
        return false;
    }
    lv_indev_get_point(indev, &point);
    if (x_out != NULL) {
        *x_out = (int32_t)point.x;
    }
    if (y_out != NULL) {
        *y_out = (int32_t)point.y;
    }
    return true;
}

static void demo_button_touchtest_event_cb(lv_event_t *e)
{
    demo_button_touchtest_owner_t *owner;
    lv_event_code_t code;
    int32_t x;
    int32_t y;

    if (e == NULL) {
        return;
    }

    code = lv_event_get_code(e);
    owner = (demo_button_touchtest_owner_t *)lv_event_get_user_data(e);
    if (owner == NULL) {
        return;
    }

    if (code == LV_EVENT_PRESSED) {
        if (!s_tp_first_touch_logged) {
            s_tp_first_touch_logged = true;
            demo_button_touchtest_log_chip_version();
        }
        if (!demo_button_touchtest_read_point(&x, &y)) {
            return;
        }
        owner->press_count++;
        owner->press_active = true;
        owner->press_point.x = x;
        owner->press_point.y = y;
        owner->last_x = x;
        owner->last_y = y;
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " down x=%d y=%d\n", (int)x, (int)y);
        demo_button_touchtest_apply_press(owner, owner->press_point);
        return;
    }

    if (code == LV_EVENT_PRESSING) {
        if (!owner->press_active) {
            return;
        }
        if (!demo_button_touchtest_read_point(&x, &y)) {
            return;
        }
        if ((x == owner->last_x) && (y == owner->last_y)) {
            return;
        }
        owner->last_x = x;
        owner->last_y = y;
        owner->state_text = "down";
        demo_button_touchtest_apply_press(owner, (demo_button_touchtest_point_t){.x = x, .y = y});
        return;
    }

    if (code == LV_EVENT_RELEASED) {
        bool record = owner->grid_mode && owner->press_active && !owner->gesture_seen;

        owner->press_active = false;
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " up x=%d y=%d\n",
                   (int)owner->last_x,
                   (int)owner->last_y);
        demo_button_touchtest_release(owner, false);
        if (record) {
            demo_button_touchtest_grid_record(owner, owner->press_point);
        }
        owner->gesture_seen = false;
        return;
    }

    if (code == LV_EVENT_PRESS_LOST) {
        owner->press_active = false;
        demo_button_touchtest_release(owner, true);
        owner->gesture_seen = false;
    }
}

static void demo_button_touchtest_touch_cb(ui_event_t ev, int32_t x, int32_t y)
{
    (void)x;
    (void)y;

    if (ev == UI_EV_SWIPE_LEFT) {
        s_owner.gesture_seen = true;
        s_grid_toggle_pending = true;
    } else if (ev == UI_EV_SWIPE_RIGHT) {
        s_owner.gesture_seen = true;
        s_grid_exit_pending = true;
    }
}

static void demo_button_touchtest_apply_pending(void)
{
    if (s_grid_toggle_pending) {
        s_grid_toggle_pending = false;
        demo_button_touchtest_grid_set_mode(&s_owner, !s_owner.grid_mode);
    }
    if (s_grid_exit_pending) {
        s_grid_exit_pending = false;
        if (s_owner.grid_mode) {
            demo_button_touchtest_grid_set_mode(&s_owner, false);
        }
    }
}

static int demo_button_touchtest_page_init(void)
{
    demo_button_touchtest_owner_t *owner = &s_owner;
    lv_obj_t *root;
    lv_obj_t *guide;
    lv_disp_t *disp;
    int32_t width = UI_SCREEN_W;
    int32_t height = UI_SCREEN_H;
    int32_t ring_radius;
    int32_t radius;
    int32_t index;

    root = ui_screen_begin();
    if (root == NULL) {
        return -1;
    }
    lv_obj_set_style_bg_color(root, lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_BG), 0);
    lv_obj_set_style_bg_opa(root, LV_OPA_COVER, 0);
    lv_obj_clear_flag(root, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(root, LV_OBJ_FLAG_CLICKABLE);

    disp = lv_disp_get_default();
    if (disp != NULL) {
        width = (int32_t)lv_disp_get_hor_res(disp);
        height = (int32_t)lv_disp_get_ver_res(disp);
    }

    owner->root = root;
    demo_button_touchtest_geometry_default(width, height, &owner->geometry);
    demo_button_touchtest_target_positions(&owner->geometry, owner->target_points);
    ring_radius = demo_button_touchtest_ring_radius(&owner->geometry);
    radius = demo_button_touchtest_radius(&owner->geometry);

    for (index = 0; index < DEMO_BUTTON_TOUCHTEST_TARGET_COUNT; index++) {
        owner->target_hit[index] = false;
    }

    /* Bezel guide: where the round lens clips. Purely visual. */
    guide = lv_obj_create(root);
    if (guide == NULL) {
        lv_obj_clean(root);
        return -1;
    }
    lv_obj_remove_style_all(guide);
    lv_obj_set_size(guide, (lv_coord_t)(radius * 2 - 4), (lv_coord_t)(radius * 2 - 4));
    lv_obj_set_style_radius(guide, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_opa(guide, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(guide, 1, 0);
    lv_obj_set_style_border_color(guide,
                                  lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_GUIDE), 0);
    lv_obj_align(guide, LV_ALIGN_CENTER, 0, 0);
    lv_obj_clear_flag(guide, LV_OBJ_FLAG_CLICKABLE);

    for (index = 0; index < DEMO_BUTTON_TOUCHTEST_TARGET_COUNT; index++) {
        owner->targets[index] = demo_button_touchtest_create_ring(root, owner->geometry.ring_diameter);
        if (owner->targets[index] == NULL) {
            lv_obj_clean(root);
            return -1;
        }
        lv_obj_set_pos(owner->targets[index],
                       (lv_coord_t)(owner->target_points[index].x - ring_radius),
                       (lv_coord_t)(owner->target_points[index].y - ring_radius));
    }

    owner->grid_count = demo_button_touchtest_grid_positions(&owner->geometry, owner->grid_points);
    owner->grid_ring = demo_button_touchtest_create_ring(root, owner->geometry.ring_diameter);
    owner->grid_center = lv_obj_create(root);
    if ((owner->grid_ring == NULL) || (owner->grid_center == NULL)) {
        lv_obj_clean(root);
        return -1;
    }
    lv_obj_set_style_border_color(owner->grid_ring,
                                  lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_RING_GRID), 0);
    lv_obj_add_flag(owner->grid_ring, LV_OBJ_FLAG_HIDDEN);
    lv_obj_remove_style_all(owner->grid_center);
    lv_obj_set_size(owner->grid_center,
                    DEMO_BUTTON_TOUCHTEST_GRID_MARKER,
                    DEMO_BUTTON_TOUCHTEST_GRID_MARKER);
    lv_obj_set_style_radius(owner->grid_center, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(owner->grid_center,
                              lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_RING_GRID), 0);
    lv_obj_set_style_bg_opa(owner->grid_center, LV_OPA_COVER, 0);
    lv_obj_add_flag(owner->grid_center, LV_OBJ_FLAG_HIDDEN);
    lv_obj_clear_flag(owner->grid_center, LV_OBJ_FLAG_CLICKABLE);

    owner->coord_label = demo_button_touchtest_create_label(
        root, LV_ALIGN_TOP_MID, radius / 9,
        DEMO_BUTTON_TOUCHTEST_COLOR_TEXT, UI_FONT_TITLE);
    owner->stats_label = demo_button_touchtest_create_label(
        root, LV_ALIGN_BOTTOM_MID, -(radius / 5),
        DEMO_BUTTON_TOUCHTEST_COLOR_TEXT_DIM, UI_FONT_CAPTION);
    owner->dot = lv_obj_create(root);
    if ((owner->coord_label == NULL) || (owner->stats_label == NULL) || (owner->dot == NULL)) {
        lv_obj_clean(root);
        return -1;
    }

    lv_label_set_text(owner->coord_label, "x=--- y=--- r=-");
    owner->state_text = "idle";
    owner->grid_mode = false;
    owner->grid_index = 0;
    owner->grid_repeat = 0;
    owner->grid_sum_dx = 0;
    owner->grid_sum_dy = 0;
    owner->grid_centered = 0u;
    owner->grid_hit = 0u;
    owner->grid_miss = 0u;

    lv_obj_remove_style_all(owner->dot);
    lv_obj_set_size(owner->dot, (lv_coord_t)owner->geometry.dot_size,
                    (lv_coord_t)owner->geometry.dot_size);
    lv_obj_set_style_radius(owner->dot, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(owner->dot,
                              lv_color_hex(DEMO_BUTTON_TOUCHTEST_COLOR_TEXT), 0);
    lv_obj_set_style_bg_opa(owner->dot, LV_OPA_COVER, 0);
    lv_obj_add_flag(owner->dot, LV_OBJ_FLAG_HIDDEN);
    lv_obj_clear_flag(owner->dot, LV_OBJ_FLAG_CLICKABLE);

    demo_button_touchtest_refresh_stats(owner);

    lv_obj_add_event_cb(root, demo_button_touchtest_event_cb, LV_EVENT_PRESSED, owner);
    lv_obj_add_event_cb(root, demo_button_touchtest_event_cb, LV_EVENT_PRESSING, owner);
    lv_obj_add_event_cb(root, demo_button_touchtest_event_cb, LV_EVENT_RELEASED, owner);
    lv_obj_add_event_cb(root, demo_button_touchtest_event_cb, LV_EVENT_PRESS_LOST, owner);

    liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " page=%dx%d ring=%d dot=%d\n",
               (int)owner->geometry.width,
               (int)owner->geometry.height,
               (int)owner->geometry.ring_diameter,
               (int)owner->geometry.dot_size);
    liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " corner=(%d,%d) grid=%d\n",
               (int)owner->target_points[1].x,
               (int)owner->target_points[1].y,
               (int)owner->grid_count);
    return 0;
}

static void demo_button_touchtest_touch_failed(void)
{
    s_owner.state_text = "touch off";
    lv_obj_add_flag(s_owner.dot, LV_OBJ_FLAG_HIDDEN);
    lv_label_set_text(s_owner.coord_label, "TOUCH INIT FAILED");
    lv_label_set_text(s_owner.stats_label, "touch init failed");
    liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " touch=off init failed\n");
}

void liot_button_touchtest_demo_thread(void *argv)
{
    (void)argv;

    if (ui_panel_begin(DEMO_BUTTON_TOUCHTEST_TAG) != 0) {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " panel init failed\n");
        return;
    }

    if (demo_button_touchtest_page_init() != 0) {
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " page init failed\n");
        return;
    }

    if (ui_touch_begin(DEMO_BUTTON_TOUCHTEST_TAG, demo_button_touchtest_touch_cb) != 0) {
        demo_button_touchtest_touch_failed();
    } else {
        s_tp_chip_info_loaded = ui_touch_get_chip_info(&s_tp_chip_info);
        demo_button_touchtest_log_chip_version();
        liot_trace(DEMO_BUTTON_TOUCHTEST_TAG " page ready\n");
    }

    for (;;) {
#if defined(DEMO_ATCMD_UI_EN)
        ui_control_at_service();
        if (ui_control_at_shot_armed()) {
            /* This page owns its loop instead of an LVGL timer, so nudge the
             * dirty screen through the shared flush hook before lv_task_handler
             * gets a chance to finish the capture. */
            lv_refr_now(NULL);
        }
#endif
        demo_button_touchtest_apply_pending();
        lv_task_handler();
        liot_rtos_task_sleep_ms(5u);
    }
}
