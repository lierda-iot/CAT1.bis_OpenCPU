#include "quiz_font.h"

#include "ui_font_zh16.h"

const lv_font_t *quiz_font_zh(void)
{
    return &ui_font_zh16;
}

void quiz_font_apply(lv_obj_t *obj)
{
    if (obj != NULL) {
        lv_obj_set_style_text_font(obj, quiz_font_zh(), 0);
    }
}
