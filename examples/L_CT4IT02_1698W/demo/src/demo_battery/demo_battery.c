/**
 * @file demo_battery.c
 * @brief Compatibility entry point for the battery hardware demo.
 */
extern void board_battery_service_thread(void *argument);

void liot_battery_adc_demo_thread(void *argv)
{
    board_battery_service_thread(argv);
}
