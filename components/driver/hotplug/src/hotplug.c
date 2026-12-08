/**
 * @File Name: hotplug.c
 * @brief  SIM card hot plug detection driver implementation
 * @details Includes SIM card plug-in interrupt detection, debounce timer configuration, and event notification
 * @Author : Lierda IoT
 * @Email : ciot_iot_support@lierda.com
 * @Version : 1.0
 * @Creat Date : 2024-01-01
 *
 * @copyright Copyright (c) 2024 Lierda Science & Technology Group Co., Ltd.
 *
 */

#include <string.h>
#include "hotplug.h"
#include "liot_gpio2.h"
#include "liot_timer.h"
#include "liot_datacall.h"
#include "liot_log.h"
#include "liot_os.h"

#define SIMHOTPLUG_WAKEUP_TIMER_INSTANCE   LIOT_TIMER_4
#define HOTPLUG_EVENT_QUEUE_SIZE           10
#define HOTPLUG_TASK_STACK_SIZE            (1024 * 4)
#define HOTPLUG_TASK_PRIORITY              APP_PRIORITY_LOW

typedef enum
{
    HOTPLUG_EVT_PIN_CHANGED = 0,  /* wakeup irq: pin level changed, (re)start debounce timer */
    HOTPLUG_EVT_DEBOUNCE_TIMEOUT, /* debounce timer expired: verify pin level and notify */
    HOTPLUG_EVT_EXIT,             /* request process task to delete itself and exit */
} hotplug_internal_event_e;

typedef struct
{
    hotplug_internal_event_e type;
    uint8_t pin_level;
} hotplug_event_msg_t;

typedef struct
{
    liot_hotplug_config_t config;
    bool initialized;
    uint8_t last_pin_value;
    uint8_t last_reported_level;   /* level of the last event actually delivered to g_hotplug_event_cb */
    bool timer_initialized;
    liot_task_t process_task;
    liot_queue_t event_queue;
} liot_hotplug_ctx_t;

static liot_hotplug_ctx_t s_hotplug_ctx = {0};
static Liot_HotplugEventCallback_t g_hotplug_event_cb = NULL;

static void hotplug_wakeup_irq_handler(void *arg)
{
    if(!s_hotplug_ctx.initialized)
    {
        return;
    }

    liot_gpiolvl_e level = Liot_WakeupPadGetLevel(s_hotplug_ctx.config.wakeup_pad);

    hotplug_event_msg_t msg = {
        .type      = HOTPLUG_EVT_PIN_CHANGED,
        .pin_level = (uint8_t)level,
    };

    liot_rtos_queue_release_isr(s_hotplug_ctx.event_queue, sizeof(msg), (uint8 *)&msg);
}

static void hotplug_timer_callback(void *arg)
{
    if(!s_hotplug_ctx.initialized)
    {
        return;
    }

    hotplug_event_msg_t msg = {
        .type      = HOTPLUG_EVT_DEBOUNCE_TIMEOUT,
        .pin_level = 0,
    };

    liot_rtos_queue_release_isr(s_hotplug_ctx.event_queue, sizeof(msg), (uint8 *)&msg);
}

static void hotplug_handle_pin_changed(uint8_t pin_level)
{
    s_hotplug_ctx.last_pin_value = pin_level;

    if(s_hotplug_ctx.timer_initialized && s_hotplug_ctx.config.debounce_ms > 0)
    {
        Liot_TimerStop(SIMHOTPLUG_WAKEUP_TIMER_INSTANCE);
        Liot_TimerStart(SIMHOTPLUG_WAKEUP_TIMER_INSTANCE);
    }
    else if(pin_level != s_hotplug_ctx.last_reported_level)
    {
        s_hotplug_ctx.last_reported_level = pin_level;

        if(g_hotplug_event_cb)
        {
            liot_hotplug_event_e event = (pin_level == s_hotplug_ctx.config.insert_level)
                                         ? LIOT_HOTPLUG_EVENT_INSERT
                                         : LIOT_HOTPLUG_EVENT_REMOVE;
            g_hotplug_event_cb(event);
        }
    }
}

static void hotplug_handle_debounce_timeout(void)
{
    liot_gpiolvl_e current_level = Liot_WakeupPadGetLevel(s_hotplug_ctx.config.wakeup_pad);

    if(current_level == s_hotplug_ctx.last_pin_value
       && current_level != s_hotplug_ctx.last_reported_level)
    {
        s_hotplug_ctx.last_reported_level = (uint8_t)current_level;

        if(g_hotplug_event_cb)
        {
            liot_hotplug_event_e event = (current_level == s_hotplug_ctx.config.insert_level)
                                         ? LIOT_HOTPLUG_EVENT_INSERT
                                         : LIOT_HOTPLUG_EVENT_REMOVE;

            g_hotplug_event_cb(event);
        }
    }

    Liot_TimerStop(SIMHOTPLUG_WAKEUP_TIMER_INSTANCE);
}

static void hotplug_process_task(void *arg)
{
    hotplug_event_msg_t msg = {0};

    while(1)
    {
        if(liot_rtos_queue_wait(s_hotplug_ctx.event_queue, (uint8 *)&msg,
                                sizeof(msg), LIOT_WAIT_FOREVER) != LIOT_OSI_SUCCESS)
        {
            continue;
        }

        switch(msg.type)
        {
            case HOTPLUG_EVT_PIN_CHANGED:
                hotplug_handle_pin_changed(msg.pin_level);
                break;

            case HOTPLUG_EVT_DEBOUNCE_TIMEOUT:
                hotplug_handle_debounce_timeout();
                break;

            case HOTPLUG_EVT_EXIT:
                goto task_exit;

            default:
                break;
        }
    }

task_exit:
    liot_rtos_task_delete(NULL);
}

/* Wake the process task with an EXIT message so it deletes itself from its own
 * context, instead of being force-deleted externally while possibly mid-callback
 * or mid-wait on the queue that is about to be destroyed. */
static void hotplug_stop_process_task(void)
{
    if(!s_hotplug_ctx.process_task)
    {
        return;
    }

    hotplug_event_msg_t msg = {
        .type      = HOTPLUG_EVT_EXIT,
        .pin_level = 0,
    };

    liot_rtos_queue_release(s_hotplug_ctx.event_queue, sizeof(msg), (uint8 *)&msg, LIOT_NO_WAIT);

    s_hotplug_ctx.process_task = NULL;
}

void Liot_HotplugPsEventNotify(Liot_PsEvent_e eventId, void *param, UINT32 paramLen)
{
    (void)param;
    (void)paramLen;

    if(!s_hotplug_ctx.initialized || !s_hotplug_ctx.config.enable_ps_event_cb)
    {
        return;
    }

    switch(eventId)
    {
        case LIOT_PS_EVENT_SIM_REMOVED:
            liot_trace("SimHotPlug: PS event - SIM card removed");
            break;

        case LIOT_PS_EVENT_SIM_READY:
            liot_trace("SimHotPlug: PS event - SIM card ready");
            break;

        default:
            break;
    }
}

liot_hotplug_errcode_e Liot_HotplugEventCb(Liot_HotplugEventCallback_t callback)
{
    if(NULL == callback)
    {
        return LIOT_HOTPLUG_INVALID_PARAM_ERR;
    }

    g_hotplug_event_cb = callback;

    return LIOT_HOTPLUG_SUCCESS;
}

liot_hotplug_errcode_e Liot_HotplugInit(liot_hotplug_config_t *config)
{
    if(NULL == config)
    {
        return LIOT_HOTPLUG_INVALID_PARAM_ERR;
    }

    if(s_hotplug_ctx.initialized)
    {
        return LIOT_HOTPLUG_EXECUTE_ERR;
    }

    memset(&s_hotplug_ctx, 0, sizeof(liot_hotplug_ctx_t));
    memcpy(&s_hotplug_ctx.config, config, sizeof(liot_hotplug_config_t));

    LiotOSStatus_t queue_ret = liot_rtos_queue_create(&s_hotplug_ctx.event_queue,
                                                      sizeof(hotplug_event_msg_t),
                                                      HOTPLUG_EVENT_QUEUE_SIZE);
    if(LIOT_OSI_SUCCESS != queue_ret)
    {
        liot_trace("hotplug: failed to create event queue, ret=%d", queue_ret);
        return LIOT_HOTPLUG_EXECUTE_ERR;
    }

    LiotOSStatus_t task_ret = liot_rtos_task_create(&s_hotplug_ctx.process_task,
                                                    HOTPLUG_TASK_STACK_SIZE,
                                                    HOTPLUG_TASK_PRIORITY,
                                                    "hotplug_task",
                                                    hotplug_process_task,
                                                    NULL);
    if(LIOT_OSI_SUCCESS != task_ret)
    {
        liot_trace("hotplug: failed to create process task, ret=%d", task_ret);
        liot_rtos_queue_delete(s_hotplug_ctx.event_queue);
        s_hotplug_ctx.event_queue = NULL;
        return LIOT_HOTPLUG_EXECUTE_ERR;
    }

    if(s_hotplug_ctx.config.debounce_ms > 0)
    {
        Liot_TimerCfg_t timer_cfg = {
            .id       = SIMHOTPLUG_WAKEUP_TIMER_INSTANCE,
            .mode     = LIOT_TIMER_MODE_ONESHOT,
            .periodUs = s_hotplug_ctx.config.debounce_ms * 1000,
            .callback = hotplug_timer_callback,
            .arg      = NULL,
        };

        if(Liot_TimerInit(&timer_cfg) != LIOT_SUCCESS)
        {
            hotplug_stop_process_task();
            liot_rtos_queue_delete(s_hotplug_ctx.event_queue);
            memset(&s_hotplug_ctx, 0, sizeof(liot_hotplug_ctx_t));
            return LIOT_HOTPLUG_EXECUTE_ERR;
        }

        s_hotplug_ctx.timer_initialized = true;
    }

    liot_wakeup_cfg_t wakeup_cfg = {
        .wakeup_edge = config->trigger,
        .wakeup_pull = config->pull_mode
    };

    liot_gpioerr_e ret = Liot_WakeupIntInit(config->wakeup_pad, wakeup_cfg, hotplug_wakeup_irq_handler, NULL);
    if(L_GPIO_ERR_SUCCESS != ret)
    {
        if(s_hotplug_ctx.timer_initialized)
        {
            Liot_TimerDeInit(SIMHOTPLUG_WAKEUP_TIMER_INSTANCE);
            s_hotplug_ctx.timer_initialized = false;
        }

        hotplug_stop_process_task();
        liot_rtos_queue_delete(s_hotplug_ctx.event_queue);
        memset(&s_hotplug_ctx, 0, sizeof(liot_hotplug_ctx_t));

        return LIOT_HOTPLUG_EXECUTE_ERR;
    }

    s_hotplug_ctx.last_pin_value = Liot_WakeupPadGetLevel(config->wakeup_pad);
    s_hotplug_ctx.last_reported_level = s_hotplug_ctx.last_pin_value;

    s_hotplug_ctx.initialized = true;

    return LIOT_HOTPLUG_SUCCESS;
}

liot_hotplug_errcode_e Liot_HotplugDeinit(void)
{
    if(!s_hotplug_ctx.initialized)
    {
        return LIOT_HOTPLUG_NOT_INIT_ERR;
    }

    if(s_hotplug_ctx.timer_initialized)
    {
        Liot_TimerDeInit(SIMHOTPLUG_WAKEUP_TIMER_INSTANCE);
        s_hotplug_ctx.timer_initialized = false;
    }

    Liot_WakeupIntDeinit(s_hotplug_ctx.config.wakeup_pad);

    hotplug_stop_process_task();

    if(s_hotplug_ctx.event_queue)
    {
        liot_rtos_queue_delete(s_hotplug_ctx.event_queue);
        s_hotplug_ctx.event_queue = NULL;
    }

    memset(&s_hotplug_ctx, 0, sizeof(liot_hotplug_ctx_t));
    g_hotplug_event_cb = NULL;

    return LIOT_HOTPLUG_SUCCESS;
}

bool Liot_HotplugIsInserted(void)
{
    if(!s_hotplug_ctx.initialized)
    {
        return false;
    }

    liot_gpiolvl_e level = Liot_WakeupPadGetLevel(s_hotplug_ctx.config.wakeup_pad);
    return (level == s_hotplug_ctx.config.insert_level);
}
