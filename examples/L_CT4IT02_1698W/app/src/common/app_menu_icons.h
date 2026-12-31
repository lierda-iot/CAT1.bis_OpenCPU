/**
 * @file app_menu_icons.h
 * @brief One-cell icon drawer that sits on top of the poster pager.
 *
 * The drawer is a plain overlay on the active screen: it owns one visible cell
 * (icon tile, name, page dots) and swaps that cell with a short cross-fade when
 * the user swipes.  It knows nothing about the screens it launches - the caller
 * hands over a small table of {label, symbol, colour, activate} entries.
 */
#ifndef APP_MENU_ICONS_H
#define APP_MENU_ICONS_H

#include <stdbool.h>
#include <stdint.h>

#include "lvgl.h"

/**
 * Compile-time switch.  Build with -DAPP_MENU_ICONS_EN=0 to compile the whole
 * drawer away; the entry points below then become no-ops and the poster pager
 * behaves exactly as it did before the drawer existed.
 */
#ifndef APP_MENU_ICONS_EN
#define APP_MENU_ICONS_EN 1
#endif

/**
 * 128x128 RGB565+alpha icons in the drawer cells.  Build with
 * -DAPP_MENU_ICON_BITMAP_EN=0 to keep the legacy colour tile plus LV_SYMBOL
 * glyph; the icon objects are then neither referenced nor linked.  The build
 * derives this to 0 for map/demo images (one home surface per firmware).
 */
#ifndef APP_MENU_ICON_BITMAP_EN
#define APP_MENU_ICON_BITMAP_EN 1
#endif

/** Upper bound of drawer cells: the same bound as the apps a menu can host. */
#define APP_MENU_ICONS_MAX_ITEMS 16u

typedef struct {
  const char *label;      /**< short ASCII name drawn under the tile */
  const char *symbol;     /**< LV_SYMBOL_* glyph drawn inside the tile */
  uint32_t color;         /**< 0xRRGGBB tile background */
  /** Optional 128x128 RGB565+alpha icon; NULL falls back to symbol/color. */
  const lv_img_dsc_t *image;
  /** Called after the drawer closed itself, with @c user_data verbatim. */
  void (*activate)(const void *user_data);
  const void *user_data;  /**< opaque caller pointer, e.g. an app descriptor */
} app_menu_icon_item_t;

/**
 * @brief Build the drawer on the active screen and copy @p items.
 *
 * The table is copied, so the caller's array may live on its own stack frame.
 *
 * @param page first cell to show, counted from 0; out-of-range falls back to 0.
 *             Callers pass the cell of the screen on show, so a swipe up from an
 *             app lands on that app and tapping it returns there.
 * @param fade true to cross-fade the cell in, false to show it at full opacity
 *             straight away. The boot path uses false: the product opens on the
 *             menu, so the first painted frame should already be the menu.
 *
 * @return true when the drawer is now open.
 */
bool app_menu_icons_open(const app_menu_icon_item_t *items, uint8_t count,
                         uint8_t page, bool fade);

/** @brief Close and delete the drawer; safe to call when it is already closed. */
void app_menu_icons_close(void);

/** @brief True while the drawer owns the active screen. */
bool app_menu_icons_is_open(void);

/**
 * @brief Steer the drawer with a swipe direction.
 *
 * The poster screen keeps receiving gestures while the overlay is up (the input
 * path can keep the screen as the gesture target), so the menu forwards them
 * here instead of paging underneath the drawer.
 *
 * @return true when the direction was consumed by the drawer.
 */
bool app_menu_icons_handle_gesture(lv_dir_t dir);

#endif /* APP_MENU_ICONS_H */
