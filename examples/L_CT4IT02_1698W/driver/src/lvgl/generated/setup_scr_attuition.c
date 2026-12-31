/*
* Copyright 2026 NXP
* NXP Proprietary. This software is owned or controlled by NXP and may only be used strictly in
* accordance with the applicable license terms. By expressly accepting such terms or by downloading, installing,
* activating and/or otherwise using the software, you are agreeing that you have read, and that you agree to
* comply with and are bound by, such license terms.  If you do not agree to be bound by the applicable license
* terms, then you may not retain, install, activate or otherwise use the software.
*/

#include "lvgl.h"
#include <stdio.h>
#include "gui_guider.h"
#include "events_init.h"
#include "widgets_init.h"
#include "custom.h"



void setup_scr_attuition(lv_ui *ui)
{
    //Write codes attuition
    ui->attuition = lv_obj_create(NULL);
    lv_obj_set_size(ui->attuition, 360, 360);
    lv_obj_set_scrollbar_mode(ui->attuition, LV_SCROLLBAR_MODE_OFF);

    //Write style for attuition, Part: LV_PART_MAIN, State: LV_STATE_DEFAULT.
    /* Product default: no full-screen poster. This screen used to be
       painted by the bitmap below, so with the poster off it has to paint
       itself or it stays fully transparent and the previous page shows
       through. The gradient keeps the app's tile colour at 22% so the
       page and its menu cell read as one family. Regenerating this file
       with GUI Guider drops the branch: see
       docs/internal/plans/menu_no_poster_plan_2026-12-12.md. */
#if defined(APP_POSTER_EN) && APP_POSTER_EN
    lv_obj_set_style_bg_opa(ui->attuition, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    lv_obj_set_style_bg_img_src(ui->attuition, &_attitude_360x360, LV_PART_MAIN|LV_STATE_DEFAULT);
#else
    lv_obj_set_style_bg_opa(ui->attuition, 255, LV_PART_MAIN|LV_STATE_DEFAULT);
    lv_obj_set_style_bg_color(ui->attuition, lv_color_hex(0x152E31), LV_PART_MAIN|LV_STATE_DEFAULT);
    lv_obj_set_style_bg_grad_color(ui->attuition, lv_color_hex(0x0E1626), LV_PART_MAIN|LV_STATE_DEFAULT);
    lv_obj_set_style_bg_grad_dir(ui->attuition, LV_GRAD_DIR_VER, LV_PART_MAIN|LV_STATE_DEFAULT);
#endif
    lv_obj_set_style_bg_img_opa(ui->attuition, 255, LV_PART_MAIN|LV_STATE_DEFAULT);
    lv_obj_set_style_bg_img_recolor_opa(ui->attuition, 0, LV_PART_MAIN|LV_STATE_DEFAULT);


    //The custom code of attuition.


    //Update current screen layout.
    lv_obj_update_layout(ui->attuition);

    //Init events for screen.
    events_init_attuition(ui);
}
