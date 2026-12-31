/**
 * @file board_display.c
 * @brief Board display bring-up shared by every panel user on L_CT4IT02_1698W.
 *
 * Rotation is applied once, after liot_lcd_init(), as a MADCTL write. The
 * panel controller then maps both LVGL flushes and raw boot-splash writes; no
 * software rotation is done in the flush path.
 */

#include "board_display.h"

#include <stddef.h>

#include "liot_gpio2.h"
#include "liot_log.h"
#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02
#include "liot_os.h"
#endif

#define BOARD_DISPLAY_LOG_TAG "[display]"

static liot_lcd_handle_t g_handoff_lcd = NULL;
static bool g_backlight_gated = false;

/*
 * F9D_A LCD ABI (verified against the installed libliot_lcd.a): set_mspi
 * reports 0 for success, while send_cmd reports 1 for success because the
 * underlying LSPI/QSPI callback result is inverted. Treating send_cmd's 0 as
 * success would reject a MADCTL write that reached the panel.
 */
static bool board_display_send_cmd_accepted(liot_lcd_errcode_e rc)
{
    return (int)rc == 1;
}

/*
 * Start PWM at the exact inverted-off duty without letting the SDK open the
 * backlight during liot_lcd_init(). This is only needed on V01, which has no
 * separate enable gate; V02 lets the SDK initialize PWM while pin 101 keeps
 * the rail off.
 */
#if !LIOT_BOARD_EC718_L_CT4IT02_HW_V02
static bool board_display_pwm_off_init(const liot_lcd_blk_t *blk)
{
    liot_pwm_cfg_s pwm_cfg = {0};
    liot_pwm_errcode_e enable_ret;
    liot_pwm_errcode_e open_ret;
    liot_pwm_errcode_e duty_ret;

    if ((blk == NULL) || (blk->type != LIOT_LCD_BACKLIGHT_PWM) || (blk->pin <= 0)) {
        return true;
    }
    pwm_cfg.clk_sel = LIOT_CLK_RC26M;
    pwm_cfg.prescaler = 26u - 1u;
    pwm_cfg.period = 1000u;
    pwm_cfg.duty = 1000u;
    (void)Liot_SetPinFunc(blk->pin, 5);
    enable_ret = liot_pwm_enable(blk->pwm_num, &pwm_cfg);
    open_ret = liot_pwm_open(blk->pwm_num);
    duty_ret = liot_pwm_set_duty_cycle(blk->pwm_num, 1000u);
    if ((enable_ret != LIOT_PWM_SUCCESS) || (open_ret != LIOT_PWM_SUCCESS) ||
        (duty_ret != LIOT_PWM_SUCCESS)) {
        liot_trace("%s dark pwm init failed enable=%d open=%d duty=%d\n",
                   BOARD_DISPLAY_LOG_TAG, (int)enable_ret, (int)open_ret,
                   (int)duty_ret);
        return false;
    }
    liot_trace("%s backlight pwm off duty=1000\n", BOARD_DISPLAY_LOG_TAG);
    return true;
}
#endif

static liot_lcd_handle_t board_display_lcd_init_impl(liot_lcd_config_t *cfg,
                                                     const char *log_tag,
                                                     bool dark_start)
{
    const char *tag = (log_tag != NULL) ? log_tag : BOARD_DISPLAY_LOG_TAG;
    const uint32_t rotation = (uint32_t)LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION;
    liot_lcd_handle_t lcd;
#if !LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    liot_lcd_blk_t saved_blk = {0};
#endif
    uint8_t madctl = 0u;

    if (cfg == NULL) {
        liot_trace("%s lcd init failed: null config\n", tag);
        return NULL;
    }

#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    /*
     * V02 adds module pin 101 as the backlight power enable (active high).
     * The hardware requires it high before liot_lcd_init() so the rail is
     * settled during reset/init. Snow is hidden by keeping the PWM itself at
     * the exact off duty and by the 33 ms first-frame settle, not by gating
     * this rail during init. V01 builds compile this branch out.
     */
    {
        liot_gpioerr_e en_ret = Liot_GpioInitDirect(BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN,
                                                    L_IO_OUTPUT,
                                                    L_IO_HIGH,
                                                    NULL);

        if (en_ret != L_GPIO_ERR_SUCCESS) {
            liot_trace("%s v02 backlight en pin=%u ret=%d\n", tag,
                       (unsigned int)BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN, (int)en_ret);
            return NULL;
        }
        g_backlight_gated = false;
        /* Let the rail settle in both directions. In the dark path this
         * discharges a rail that may still be lit from the previous reset. */
        liot_rtos_task_sleep_ms(BOARD_DISPLAY_V02_BACKLIGHT_EN_DELAY_MS);
    }
#endif
#if !LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    if (dark_start && (cfg->interface.blk.type == LIOT_LCD_BACKLIGHT_PWM) &&
        (cfg->interface.blk.pin > 0)) {
        /*
         * Park the V01/V02 PWM pin low before liot_lcd_init(). This closes the
         * window where the SDK has not configured PWM yet but the panel rail
         * is already powered. On the inverted Q300 driver, pin-low is off.
         */
        if (Liot_GpioInitDirect(cfg->interface.blk.pin, L_IO_OUTPUT, L_IO_LOW,
                                NULL) != L_GPIO_ERR_SUCCESS) {
            liot_trace("%s backlight gpio park failed pin=%d\n", tag,
                       (int)cfg->interface.blk.pin);
            return NULL;
        }
        saved_blk = cfg->interface.blk;
        /* Do not let the SDK's port_init open PWM during reset/init. */
        cfg->interface.blk.type = LIOT_LCD_NO_BACKLIGHT;
    }
#endif

    lcd = liot_lcd_init(cfg);
#if !LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    if (dark_start) {
        cfg->interface.blk = saved_blk;
    }
#endif
    if (lcd == NULL) {
        return NULL;
    }
    if (dark_start) {
#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02
        /* Normal SDK PWM init already leaves duty at 1000 (off) on this
         * inverted panel. Keep that duty while the pin-101 gate is low; do
         * not park pin 100 or repeat PWM setup on the V02 path. */
        if (!board_display_backlight_off()) {
            return NULL;
        }
#else
        /* Restore the public PWM config on the live handle, then program the
         * exact inverted-off duty (1000/1000; the SDK clamps brightness 100 to
         * 99, which still leaks light). */
        ((liot_lcd_config_t *)lcd)->interface.blk = saved_blk;
        if (!board_display_pwm_off_init(&saved_blk)) {
            return NULL;
        }
#endif
    }
    if (rotation == 0u) {
        return lcd;
    }

    if (!board_display_gc9b72_madctl(rotation, &madctl)) {
        liot_trace("%s lcd rotation=%u unsupported\n", tag, (unsigned int)rotation);
        return NULL;
    }
    if (cfg->interface.type == LIOT_LCD_INTERFACE_QSPI) {
        liot_lcd_errcode_e mspi_rc = liot_lcd_set_mspi(lcd, 1u, 0u, 0u, 0x02u);

        if (mspi_rc != LIOT_LCD_OK) {
            liot_trace("%s lcd rotation=%u set_mspi rc=%d\n", tag,
                       (unsigned int)rotation, (int)mspi_rc);
            return lcd;
        }
    }
    {
        liot_lcd_errcode_e madctl_rc = liot_lcd_send_cmd(lcd, 0x36u, &madctl, 1u);

        if (!board_display_send_cmd_accepted(madctl_rc)) {
            liot_trace("%s lcd rotation=%u madctl=0x%x rc=%d\n", tag,
                       (unsigned int)rotation, (unsigned int)madctl, (int)madctl_rc);
            return lcd;
        }
    }
    liot_trace("%s lcd rotation=%u madctl=0x%x\n", tag,
               (unsigned int)rotation, (unsigned int)madctl);
    return lcd;
}

liot_lcd_handle_t board_display_lcd_init(liot_lcd_config_t *cfg, const char *log_tag)
{
    return board_display_lcd_init_impl(cfg, log_tag, false);
}

liot_lcd_handle_t board_display_lcd_init_dark(liot_lcd_config_t *cfg, const char *log_tag)
{
    return board_display_lcd_init_impl(cfg, log_tag, true);
}

bool board_display_backlight_enable(void)
{
    if (!g_backlight_gated) {
        return true;
    }
#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    if (Liot_SetPinLevel(BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN, L_IO_HIGH) !=
        L_GPIO_ERR_SUCCESS) {
        liot_trace("%s v02 backlight gate open failed\n", BOARD_DISPLAY_LOG_TAG);
        return false;
    }
    liot_rtos_task_sleep_ms(BOARD_DISPLAY_V02_BACKLIGHT_EN_DELAY_MS);
#endif
    g_backlight_gated = false;
    return true;
}

bool board_display_backlight_off(void)
{
    liot_pwm_errcode_e pwm_ret = liot_pwm_set_duty_cycle(LIOT_PWM_0, 1000u);

    if (pwm_ret != LIOT_PWM_SUCCESS) {
        liot_trace("%s backlight pwm off failed ret=%d\n",
                   BOARD_DISPLAY_LOG_TAG, (int)pwm_ret);
        return false;
    }
    liot_trace("%s backlight pwm off duty=1000\n", BOARD_DISPLAY_LOG_TAG);
    return true;
}

void board_display_handoff_lcd(liot_lcd_handle_t lcd)
{
    g_handoff_lcd = lcd;
}

liot_lcd_handle_t board_display_take_handoff_lcd(void)
{
    liot_lcd_handle_t lcd = g_handoff_lcd;
    g_handoff_lcd = NULL;
    return lcd;
}
