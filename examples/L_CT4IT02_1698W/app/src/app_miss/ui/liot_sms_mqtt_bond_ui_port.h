#pragma once

#ifndef LIOT_BOND_UI_EXPLICIT_ENTRIES
#define LIOT_BOND_UI_EXPLICIT_ENTRIES 0
#endif

/* Miss page platform seam.
 *
 * The page/theme code talks to LVGL and to this small port only. Platform
 * differences (watch-shell handle, app registration, root screen helper,
 * indev/object wrappers, fonts, image type and the mic image) belong to the
 * selected backend. The default backend is the existing liot_lvgl path.
 */

#if defined(LIOT_BOND_UI_BACKEND_TARGET_LVGL)
#include "liot_sms_mqtt_bond_ui_port_target_lvgl.h"
#else
#include "liot_sms_mqtt_bond_ui_port_lvgl.h"
#endif
