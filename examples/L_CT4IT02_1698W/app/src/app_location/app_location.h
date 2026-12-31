/**
 * @file app_location.h
 * @brief Public interface of the location app: page, network service and GNSS.
 *
 * The GNSS service is owned by this app because the location page is its only
 * consumer in app mode; the hardware GNSS demo mounts the same object directly.
 */
#ifndef APP_LOCATION_H
#define APP_LOCATION_H

#include "app_menu.h"
#include "gnss_service.h"
#include "location_page.h"
#include "location_service.h"

/** @brief The location app's row in the app table. */
const app_desc_t *app_location_desc(void);

#endif /* APP_LOCATION_H */
