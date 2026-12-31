#pragma once

/* liot_lvgl backend for the Miss page port.
 *
 * This header is the only place in the Miss page/theme/icon sources that
 * includes and calls liot_lvgl watch-shell APIs. It preserves the current
 * liot_lvgl backend semantics: same root screen helper, same indev/delete
 * compatibility wrappers, same registry macro/app-info name, same fonts and
 * same LVGL assets. The registry symbol names stay for the liot_lvgl home
 * contract.
 */

#include "apps/liot_lvgl_ui_watch_app_common.h"
#include "liot_lvgl_ui_watch.h"
#include "ui.h"
#include "ui/fonts/liot_lvgl_ui_watch_fonts_digits.h"

#define LIOT_SMS_MQTT_BOND_UI_PORT_HAS_APP_REGISTRY 1

typedef liot_lvgl_ui_watch_image_dsc_t liot_sms_mqtt_bond_ui_image_dsc_t;

#define LIOT_SMS_MQTT_BOND_UI_MIC_ICON (&ui_img_mic_icon_png)

#define LIOT_SMS_MQTT_BOND_UI_FONT_12 (LIOT_LVGL_UI_WATCH_FONT_12)
#define LIOT_SMS_MQTT_BOND_UI_FONT_14 (LIOT_LVGL_UI_WATCH_FONT_14)
#define LIOT_SMS_MQTT_BOND_UI_FONT_16 (LIOT_LVGL_UI_WATCH_FONT_16)
#define LIOT_SMS_MQTT_BOND_UI_FONT_DIGITS_48 \
    (LIOT_LVGL_UI_WATCH_FONT_DIGITS_48)

#define LIOT_SMS_MQTT_BOND_UI_APP_INFO(...) LIOT_LVGL_UI_WATCH_APP_INFO(__VA_ARGS__)
#define LIOT_SMS_MQTT_BOND_UI_REGISTER_APP(_symbol, _init) \
    REGISTER_APP(_symbol, _init)
#define LIOT_SMS_MQTT_BOND_UI_APP_OPEN_HANDLE_T liot_lvgl_ui_watch_handle_t

static inline lv_obj_t *liot_sms_mqtt_bond_ui_port_screen_create(void)
{
    return liot_lvgl_ui_watch_app_common_create_screen();
}

static inline lv_indev_t *liot_sms_mqtt_bond_ui_port_active_indev(void)
{
    return liot_lvgl_lv_indev_active();
}

static inline void liot_sms_mqtt_bond_ui_port_obj_delete(lv_obj_t *obj)
{
    liot_lvgl_lv_obj_delete(obj);
}

static inline void liot_sms_mqtt_bond_ui_port_registry_register(void *node)
{
    liot_lvgl_ui_watch_app_registry_register(
        (liot_lvgl_ui_watch_app_registry_node_t *)node);
}
