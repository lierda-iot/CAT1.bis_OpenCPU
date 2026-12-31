#pragma once

/* target_lvgl backend for the Miss page port.
 *
 * Uses the target repository's existing LVGL 8.3.10, display/indev task and
 * existing Montserrat 12/14/16/48 fonts. It deliberately does not initialize
 * LVGL, create a task, touch the target display/indev, register a liot_lvgl
 * app or own the target watch shell. The only target-supplied symbol is the
 * mic image (target voice/profile builds can provide it without liot_lvgl).
 */

#include "lvgl.h"

#define LIOT_SMS_MQTT_BOND_UI_PORT_HAS_APP_REGISTRY 0

typedef lv_img_dsc_t liot_sms_mqtt_bond_ui_image_dsc_t;

/* Target-side image asset. Voice-off builds do not need to define it unless
 * the linker keeps a reference through the page object. */
extern const lv_img_dsc_t liot_sms_mqtt_bond_ui_target_mic_icon;
#define LIOT_SMS_MQTT_BOND_UI_MIC_ICON (&liot_sms_mqtt_bond_ui_target_mic_icon)

/* Reuse the target's LVGL fonts when the target UI profile enables them,
 * matching the source theme's fallback rules. */
#define LIOT_SMS_MQTT_BOND_UI_FONT_14 (&lv_font_montserrat_14)
#if defined(LV_FONT_MONTSERRAT_12) && LV_FONT_MONTSERRAT_12
#define LIOT_SMS_MQTT_BOND_UI_FONT_12 (&lv_font_montserrat_12)
#else
#define LIOT_SMS_MQTT_BOND_UI_FONT_12 LIOT_SMS_MQTT_BOND_UI_FONT_14
#endif
#if defined(LV_FONT_MONTSERRAT_16) && LV_FONT_MONTSERRAT_16
#define LIOT_SMS_MQTT_BOND_UI_FONT_16 (&lv_font_montserrat_16)
#else
#define LIOT_SMS_MQTT_BOND_UI_FONT_16 LIOT_SMS_MQTT_BOND_UI_FONT_14
#endif
#if defined(LV_FONT_MONTSERRAT_48) && LV_FONT_MONTSERRAT_48
#define LIOT_SMS_MQTT_BOND_UI_FONT_DIGITS_48 (&lv_font_montserrat_48)
#else
#define LIOT_SMS_MQTT_BOND_UI_FONT_DIGITS_48 LIOT_SMS_MQTT_BOND_UI_FONT_16
#endif

static inline lv_obj_t *liot_sms_mqtt_bond_ui_port_screen_create(void)
{
    lv_obj_t *root = lv_obj_create(NULL);

    if (root == NULL) {
        return NULL;
    }
    lv_obj_set_size(root, LV_PCT(100), LV_PCT(100));
    lv_obj_set_style_bg_color(root, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa(root, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(root, 0, 0);
    lv_obj_set_style_radius(root, 0, 0);
    lv_obj_set_style_pad_all(root, 0, 0);
    lv_obj_set_style_shadow_width(root, 0, 0);
    lv_obj_set_scrollbar_mode(root, LV_SCROLLBAR_MODE_OFF);
    lv_obj_add_flag(root, LV_OBJ_FLAG_EVENT_BUBBLE);
    lv_obj_clear_flag(root, LV_OBJ_FLAG_SCROLLABLE);
    return root;
}

static inline lv_indev_t *liot_sms_mqtt_bond_ui_port_active_indev(void)
{
    return lv_indev_get_act();
}

static inline void liot_sms_mqtt_bond_ui_port_obj_delete(lv_obj_t *obj)
{
    lv_obj_del(obj);
}
