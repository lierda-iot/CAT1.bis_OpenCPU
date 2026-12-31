#include "board_map.h"

#include "board_map_page.h"

bool board_map_show(void) {
  lv_obj_t *screen = board_map_page_screen();

  if (screen == NULL) {
    if (!board_map_page_create()) return false;
    screen = board_map_page_screen();
    if (screen == NULL) return false;
  }

  if (lv_scr_act() != screen) {
    lv_scr_load_anim(screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);
  }
  return true;
}

lv_obj_t *board_map_screen(void) { return board_map_page_screen(); }
