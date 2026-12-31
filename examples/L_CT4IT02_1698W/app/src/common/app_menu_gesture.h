/**
 * @file app_menu_gesture.h
 * @brief The one place that turns touch travel into a menu command.
 *
 * The poster pager and the icon drawer used to carry their own copy of the
 * swipe limit and of the travel-to-direction rule. Two copies drift: a fixed
 * threshold on one side and a stale one on the other read as "the menu feels
 * different from the page". Keep both here so a change lands on both.
 *
 * Plan and rationale: docs/internal/plans/gesture_ux_plan.md.
 */
#ifndef APP_MENU_GESTURE_H
#define APP_MENU_GESTURE_H

#include <stdint.h>

#include "lvgl.h"
#include "lvgl_port.h"

/* Travel that separates a tap from a swipe. 32 px is 9% of the 360 px diameter:
 * small enough for a thumb on a round panel, large enough that a shaky tap does
 * not page. Matches LVGL's own gesture_limit so both detectors agree - and the
 * check below is what keeps that sentence true instead of hopeful.
 *
 * The demo pages use a different rule on purpose (ui/ui_swipe.h: 40 px, and
 * only the horizontal axis). Do not "unify" them: they drive different
 * interactions. */
#define APP_MENU_SWIPE_LIMIT 32

#if APP_MENU_SWIPE_LIMIT != LVGL_PORT_GESTURE_LIMIT
#error "app_menu and the LVGL indev must agree on the swipe threshold, or the travel between them is a dead band: no click and no gesture (measured 33..40 px before 2026-12-01)"
#endif

/* A second delivery of one swipe lands within a few milliseconds at the same
 * point; a genuinely new swipe lifts somewhere else, or later. */
#define APP_MENU_SWIPE_REPEAT_MS 120u
#define APP_MENU_SWIPE_REPEAT_PX 4

/* Which way the menu pages. 1: the cell follows the finger, the way a scroll or
 * a deck of cards moves - finger left brings the next cell in from the right.
 * 0: the mapping used before 2026-12-01 (finger right = next cell). Kept as a
 * switch because the direction is the one gesture decision that only the device
 * can settle. */
#ifndef APP_MENU_PAGER_FOLLOW_FINGER
#define APP_MENU_PAGER_FOLLOW_FINGER 1
#endif

/**
 * @brief Turn raw travel into a direction.
 *
 * The vertical actions win a tie: a swipe that goes up while drifting sideways
 * should open the menu, not page. A diagonal that is not clearly either way is
 * no command at all.
 */
static inline lv_dir_t app_menu_gesture_dir_from_travel(lv_point_t from,
                                                        lv_point_t to)
{
  lv_coord_t dx = to.x - from.x;
  lv_coord_t dy = to.y - from.y;
  lv_coord_t ax = LV_ABS(dx);
  lv_coord_t ay = LV_ABS(dy);

  if (ay * 2 > ax * 3) return (dy < 0) ? LV_DIR_TOP : LV_DIR_BOTTOM;
  if (ax * 2 > ay * 3) return (dx < 0) ? LV_DIR_LEFT : LV_DIR_RIGHT;
  return LV_DIR_NONE;
}

#endif /* APP_MENU_GESTURE_H */
