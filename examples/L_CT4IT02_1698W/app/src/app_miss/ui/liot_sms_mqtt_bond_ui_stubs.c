#include "liot_sms_mqtt_bond_ui.h"

/* UI-off/headless Bond lane. The watch shell references the legacy lifecycle
 * symbols even when the optional component page is excluded, so keep them
 * linkable without pulling LVGL, resources or the page implementation. */

void app_bond_ui_force_link(void)
{
}

liot_err_t app_bond_ui_open(liot_sms_mqtt_bond_ui_handle_t handle,
                            lv_obj_t **screen_out)
{
    (void)handle;
    if (screen_out != NULL) *screen_out = NULL;
    return LIOT_ERR_NOT_SUPPORTED;
}

liot_err_t app_bond_ui_shutdown(void)
{
    return LIOT_OK;
}
