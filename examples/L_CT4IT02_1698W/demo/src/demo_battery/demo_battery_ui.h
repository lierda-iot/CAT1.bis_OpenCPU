/**
 * @file demo_battery_ui.h
 * @brief LVGL battery/charging screen task entry
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 1.0
 */

#ifndef DEMO_BATTERY_UI_H
#define DEMO_BATTERY_UI_H

/**
 * @brief Battery UI task: owns the GC9B72 panel, renders the service snapshot.
 *
 * Requires HWDEMO_BATTERY_ADC_EN (the service must be running). The task never
 * returns; a panel init failure stops it with a log line.
 */
void liot_battery_ui_demo_thread(void *argv);

#endif /* DEMO_BATTERY_UI_H */
