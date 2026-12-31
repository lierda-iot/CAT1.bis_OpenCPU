/**
 * @file board_battery_service.h
 * @brief Neutral board-facing battery snapshot contract.
 *
 * Product code uses this façade so it does not depend on the demo-facing API.
 * The existing demo thread and its AT/UI entry points remain compatible.
 */
#ifndef BOARD_BATTERY_SERVICE_H
#define BOARD_BATTERY_SERVICE_H

#include "battery_service.h"

typedef demo_bat_status_t board_battery_status_t;

#define BOARD_BAT_CHG_IDLE      DEMO_BAT_CHG_IDLE
#define BOARD_BAT_CHG_CHARGING  DEMO_BAT_CHG_CHARGING
#define BOARD_BAT_CHG_FULL      DEMO_BAT_CHG_FULL
#define BOARD_BAT_CHG_FAULT     DEMO_BAT_CHG_FAULT

static inline void board_battery_get_status(board_battery_status_t *out)
{
    demo_battery_get_status(out);
}

void board_battery_service_thread(void *argument);

#endif /* BOARD_BATTERY_SERVICE_H */
