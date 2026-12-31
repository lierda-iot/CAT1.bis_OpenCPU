/**
 * @file 0demo_main.c
 * @brief Demo mode entry point - hardware validation
 *
 * Starts all hardware-ready modules as independent tasks.
 * Each module is guarded by HW_XXX_READY, set in the config file.
 * A module marked 'n' is excluded from compilation entirely,
 * so an unstable module cannot affect the rest of the system.
 *
 * @copyright Copyright (c) 2025 Lierda Technology Co., Ltd.
 * @date 2025-01-01
 * @version 1.0
 */

#include "liot_log.h"
#include "liot_os.h"

#ifdef HWDEMO_ATCMD_EN
#include "demo_atcmd.h"
#endif

#ifdef HWDEMO_LCD_EN
void liot_lcd_demo_thread(void *argv);
#endif

#ifdef HWDEMO_SC7A20H_EN
void liot_sc7a20h_demo_thread(void *argv);
#endif

#ifdef HWDEMO_GNSS_EN
void liot_gnss_demo_thread(void *argv);
#endif

#ifdef HWDEMO_EXTFLASH_EN
void liot_extflash_demo_thread(void *argv);
#endif

#ifdef HWDEMO_LVGL_PHOTO_LFS_EN
void liot_lvgl_photo_lfs_demo_thread(void *argv);
#endif

#ifdef HWDEMO_AUDIO_ES8375_EN
void liot_audio_es8375_demo_thread(void *argv);
#endif



#ifdef HWDEMO_KV_EN
void liot_kv_demo_thread(void *argv);
#endif

#ifdef HWDEMO_FOTA_EN
void liot_fota_demo_thread(void *argv);
#endif

#ifdef HWDEMO_BATTERY_ADC_EN
void liot_battery_adc_demo_thread(void *argv);
#endif

#ifdef HWDEMO_BATTERY_UI_LVGL_EN
void liot_battery_ui_demo_thread(void *argv);
#endif

#ifdef HWDEMO_AUDIO_METER_EN
void liot_audio_meter_demo_thread(void *argv);
#endif

#ifdef HWDEMO_SLEEP_EN
void liot_sleep_demo_thread(void *argv);
#endif

#ifdef HWDEMO_BUTTON_PWRKEY_EN
void liot_button_pwrkey_demo_thread(void *argv);
#endif

#ifdef HWDEMO_BUTTON_TOUCHKEY_EN
void liot_button_touchkey_demo_thread(void *argv);
#endif

#ifdef HWDEMO_BUTTON_TOUCHTEST_EN
void liot_button_touchtest_demo_thread(void *argv);
#endif

static void __attribute__((unused)) demo_start_task(
                            const char *module_id,
                            const char *task_name,
                            uint32_t stack_bytes,
                            void (*task_entry)(void *))
{
    liot_task_t handle = NULL;
    LiotOSStatus_t ret;

    ret = liot_rtos_task_create(&handle, stack_bytes, LIOT_APP_TASK_PRIORITY,
                                (char *)task_name, task_entry, NULL);
    liot_trace("[demo-boot] module=%s task=%s ret=%d handle=%p\n",
               module_id, task_name, (int)ret, handle);
    liot_trace("[demo-boot] task=%s stack=%u\n",
               task_name, (unsigned int)stack_bytes);
}


void user_main(void)
{
    liot_trace("L_CT4IT02_1698W demo start\n");

#ifdef HWDEMO_ATCMD_EN
    /* One table for every demo; must run before any task registers AT. */
    demo_atcmd_init();
#endif

#ifdef HWDEMO_LCD_EN
    demo_start_task("lcd", "liot_lcd_demo_thread", 10240,
                    liot_lcd_demo_thread);
#endif

#ifdef HWDEMO_SC7A20H_EN
    demo_start_task("sc7a20h", "liot_sc7a20h_demo_thread", 10240,
                    liot_sc7a20h_demo_thread);
#endif

#ifdef HWDEMO_GNSS_EN
    demo_start_task("gnss", "liot_gnss_demo_thread", 10240,
                    liot_gnss_demo_thread);
#endif

#ifdef HWDEMO_EXTFLASH_EN
    demo_start_task("extflash", "liot_extflash_demo_thread", 10240,
                    liot_extflash_demo_thread);
#endif

#ifdef HWDEMO_LVGL_PHOTO_LFS_EN
    demo_start_task("photo_lfs", "liot_lvgl_photo_lfs_demo_thread", 16 * 1024,
                    liot_lvgl_photo_lfs_demo_thread);
#endif


#ifdef HWDEMO_AUDIO_ES8375_EN
    demo_start_task("audio_es8375", "liot_audio_es8375_demo_thread", 10240,
                    liot_audio_es8375_demo_thread);
#endif



#ifdef HWDEMO_BATTERY_ADC_EN
    demo_start_task("battery_adc", "liot_battery_adc_demo", 4096,
                    liot_battery_adc_demo_thread);
#endif

#ifdef HWDEMO_BATTERY_UI_LVGL_EN
    demo_start_task("battery_ui", "liot_battery_ui_demo", 16 * 1024,
                    liot_battery_ui_demo_thread);
#endif


#ifdef HWDEMO_AUDIO_METER_EN
    demo_start_task("audio_meter", "liot_audio_meter_demo", 16 * 1024,
                    liot_audio_meter_demo_thread);
#endif

#ifdef HWDEMO_KV_EN
    demo_start_task("kv", "liot_kv_demo_thread", 10240, liot_kv_demo_thread);
#endif

#ifdef HWDEMO_FOTA_EN
    demo_start_task("fota", "liot_fota_demo_thread", 10240,
                    liot_fota_demo_thread);
#endif

#ifdef HWDEMO_SLEEP_EN
    demo_start_task("sleep", "liot_sleep_demo_thread", 4096,
                    liot_sleep_demo_thread);
#endif

#ifdef HWDEMO_BUTTON_PWRKEY_EN
    demo_start_task("button_pwrkey", "liot_button_pwrkey", 4096,
                    liot_button_pwrkey_demo_thread);
#endif

#ifdef HWDEMO_BUTTON_TOUCHKEY_EN
    demo_start_task("button_touchkey", "liot_button_touchkey", 16 * 1024,
                    liot_button_touchkey_demo_thread);
#endif

#ifdef HWDEMO_BUTTON_TOUCHTEST_EN
    demo_start_task("button_touchtest", "liot_button_touchtest", 16 * 1024,
                    liot_button_touchtest_demo_thread);
#endif

}
