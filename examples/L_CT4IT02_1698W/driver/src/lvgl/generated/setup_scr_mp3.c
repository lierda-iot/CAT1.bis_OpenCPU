/*
* Copyright 2026 NXP
* NXP Proprietary. This software is owned or controlled by NXP and may only be used strictly in
* accordance with the applicable license terms.
*/

#include "lvgl.h"
#include <stdio.h>
#include "gui_guider.h"
#include "events_init.h"
#include "custom.h"

void setup_scr_mp3(lv_ui *ui)
{
    ui->mp3 = lv_obj_create(NULL);
    lv_obj_set_size(ui->mp3, 360, 360);
    lv_obj_set_scrollbar_mode(ui->mp3, LV_SCROLLBAR_MODE_OFF);
    lv_obj_clear_flag(ui->mp3, LV_OBJ_FLAG_SCROLLABLE);

    /* Product default: no full-screen poster. This screen used to be painted by
       the cover bitmap below, so with the poster off it has to paint itself or
       it stays fully transparent and the previous page shows through. The
       gradient keeps the app's tile colour at 22% so the page and its menu cell
       read as one family. Regenerating this file with GUI Guider drops the
       branch: see docs/internal/plans/menu_no_poster_plan_2026-12-12.md. */
#if defined(APP_POSTER_EN) && APP_POSTER_EN
    lv_obj_set_style_bg_opa(ui->mp3, 0, LV_PART_MAIN | LV_STATE_DEFAULT);
    lv_obj_set_style_bg_img_src(ui->mp3, &_mp3_360x360, LV_PART_MAIN | LV_STATE_DEFAULT);
#else
    lv_obj_set_style_bg_opa(ui->mp3, 255, LV_PART_MAIN | LV_STATE_DEFAULT);
    lv_obj_set_style_bg_color(ui->mp3, lv_color_hex(0x2D1B27), LV_PART_MAIN | LV_STATE_DEFAULT);
    lv_obj_set_style_bg_grad_color(ui->mp3, lv_color_hex(0x0E1626), LV_PART_MAIN | LV_STATE_DEFAULT);
    lv_obj_set_style_bg_grad_dir(ui->mp3, LV_GRAD_DIR_VER, LV_PART_MAIN | LV_STATE_DEFAULT);
#endif
    lv_obj_set_style_bg_img_opa(ui->mp3, 255, LV_PART_MAIN | LV_STATE_DEFAULT);
    lv_obj_set_style_bg_img_recolor_opa(ui->mp3, 0, LV_PART_MAIN | LV_STATE_DEFAULT);

    lv_obj_update_layout(ui->mp3);
    events_init_mp3(ui);
}