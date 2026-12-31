#ifndef __PINMAP_H__
#define __PINMAP_H__

#include "liot_adc.h"
#include "liot_gpio2.h"

#define SC7A20H_I2C_SDA_PIN     38
#define SC7A20H_I2C_SCL_PIN     39
#define SC7A20H_I2C1_SDA_FUNC   L_PIN_FUNC_2
#define SC7A20H_I2C1_SCL_FUNC   L_PIN_FUNC_2

#define G_INT1_WKUP             L_WAKEUPAD_3
#define G_INT2_WKUP             L_WAKEUPAD_4

/*
 * Battery on-demand ADC sampling.
 * Schematic: docs/sch/L_CT4IT02_1698W_SCH_Battery_ADC.md
 *
 * BAT_ADC_EN_* : sampling switch control, net "STATUS" == schematic "ADC_CTRL".
 *                High = divider branch closed (sampling), low = branch open (no leakage).
 * BAT_ADC_IN_* : 1/2 divided battery voltage, net "ADC1" (analog input, no digital pad mapping).
 *
 * Module pin 25 -> pad 51 -> L_GPIO_26. Note module pin 25 is NOT L_GPIO_25:
 * on this board L_GPIO_25 is module pin 106 (LDO3V3_CTRL).
 */
#define BAT_ADC_EN_MODULE_PIN   25
#define BAT_ADC_EN_PAD          51
#define BAT_ADC_EN_GPIO         L_GPIO_26
#define BAT_ADC_EN_FUNC         L_PIN_FUNC_0

#define BAT_ADC_IN_MODULE_PIN   96
#define BAT_ADC_IN_CHANNEL      LIOT_ADC1_CHANNEL

/* R128 = R129 = 47K/1% => Vadc = Vbat / 2 => Vbat = Vadc * 2 */
#define BAT_ADC_DIVIDER_NUM     2
#define BAT_ADC_DIVIDER_DEN     1

#endif
