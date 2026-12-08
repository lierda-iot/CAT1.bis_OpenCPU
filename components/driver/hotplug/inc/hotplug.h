/**
 * @File Name: hotplug.h
 * @brief  SIM card hot plug detection interface
 * @details Provides APIs for SIM card hotplug detection with debounce support
 * @Author : Lierda IoT
 * @Email : ciot_iot_support@lierda.com
 * @Version : 1.0
 * @Creat Date : 2024-01-01
 *
 * @copyright Copyright (c) 2024 Lierda Science & Technology Group Co., Ltd.
 *
 */

#ifndef __HOTPLUG_H__
#define __HOTPLUG_H__

#ifdef __cplusplus
extern "C" {
#endif

#include <stdbool.h>
#include <stdint.h>
#include "liot_gpio2.h"
#include "liot_type.h"
#include "liot_api_common.h"
#include "liot_datacall.h"

#define LIOT_HOTPLUG_ERRCODE_BASE (LIOT_COMPONENT_BSP_HOTPLUG << 16)

/**
 * @brief Hotplug error codes
 */
typedef enum
{
    LIOT_HOTPLUG_SUCCESS = 0,
    LIOT_HOTPLUG_EXECUTE_ERR = 1 | LIOT_HOTPLUG_ERRCODE_BASE,
    LIOT_HOTPLUG_INVALID_PARAM_ERR,
    LIOT_HOTPLUG_NOT_INIT_ERR,
} liot_hotplug_errcode_e;

/**
 * @brief Hotplug event types
 */
typedef enum
{
    LIOT_HOTPLUG_EVENT_INSERT = 0,
    LIOT_HOTPLUG_EVENT_REMOVE,
} liot_hotplug_event_e;

/**
 * @brief Hotplug event callback function type
 */
typedef void (*Liot_HotplugEventCallback_t)(liot_hotplug_event_e event);

/**
 * @brief Hotplug configuration structure
 */
typedef struct
{
    liot_wakeuppad_e wakeup_pad;        /**< Wakeup pad for detection */
    liot_gpiolvl_e insert_level;        /**< GPIO level when card is inserted */
    liot_intsig_e trigger;              /**< Interrupt trigger mode */
    liot_gpio_pull_mode_e pull_mode;    /**< Pull mode configuration */
    uint32_t debounce_ms;               /**< Debounce delay in milliseconds (0 to disable) */
    bool enable_ps_event_cb;            /**< Process PS events forwarded via Liot_HotplugPsEventNotify() */
} liot_hotplug_config_t;

/**
 * @brief Register hotplug event callback
 * @param[in] callback Callback function to be invoked on insert/remove events
 * @return liot_hotplug_errcode_e Error code
 */
liot_hotplug_errcode_e Liot_HotplugEventCb(Liot_HotplugEventCallback_t callback);

/**
 * @brief Initialize hotplug detection
 * @param[in] config Hotplug configuration parameters
 * @return liot_hotplug_errcode_e Error code
 */
liot_hotplug_errcode_e Liot_HotplugInit(liot_hotplug_config_t *config);

/**
 * @brief Deinitialize hotplug detection
 * @return liot_hotplug_errcode_e Error code
 */
liot_hotplug_errcode_e Liot_HotplugDeinit(void);

/**
 * @brief Get current card insertion state
 * @return true if card is inserted, false otherwise
 */
bool Liot_HotplugIsInserted(void);

/**
 * @brief Forward a PS (protocol stack) event into the hotplug module.
 * @details Liot_PsEventCb() exposes a single global callback slot shared by the whole
 *          firmware (network manager, router light module, etc. may already occupy it),
 *          so this driver does NOT call Liot_PsEventCb() itself. The application owns
 *          registering Liot_PsEventCb() and must call this function from its own
 *          callback to let hotplug observe SIM-related PS events. No-op if
 *          enable_ps_event_cb was false at Liot_HotplugInit() time, or if not initialized.
 * @param[in] eventId  Event type, see Liot_PsEvent_e.
 * @param[in] param    Parameters related to the event, forwarded as-is.
 * @param[in] paramLen Length of the parameters, forwarded as-is.
 */
void Liot_HotplugPsEventNotify(Liot_PsEvent_e eventId, void *param, UINT32 paramLen);

#ifdef __cplusplus
}
#endif

#endif /* __HOTPLUG_H__ */
