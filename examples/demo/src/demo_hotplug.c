/**
 * @File Name: demo_hotplug.c
 * @brief  Hotplug driver demo application
 * @Author : Lierda IoT
 * @Email : ciot_iot_support@lierda.com
 * @Version : 1.0
 * @Creat Date : 2024-01-01
 *
 * @copyright Copyright (c) 2024 Lierda Science & Technology Group Co., Ltd.
 *
 */

#include "lierda_app_main.h"
#include "hotplug.h"
#include "liot_datacall.h"

#define SIMHOTPLUG_DEBOUNCE_MS  (20)

static void demo_hotplug_event_handler(liot_hotplug_event_e event)
{
    if(LIOT_HOTPLUG_EVENT_INSERT == event)
    {
        liot_trace("hotplug: device inserted");
    }
    else
    {
        liot_trace("hotplug: device removed");
    }
}

/* Liot_PsEventCb() is a single global callback slot shared across the firmware.
 * The application owns registering it and forwards events of interest to hotplug. */
static void demo_ps_event_handler(Liot_PsEvent_e eventId, void *param, UINT32 paramLen)
{
    Liot_HotplugPsEventNotify(eventId, param, paramLen);
}

void liot_hotplug_demo_thread(void *argv)
{
    liot_rtos_task_sleep_ms(5000);
    liot_trace("hotplug demo start");

    liot_hotplug_config_t cfg = {
#if defined (CHIP_EC716)
        .wakeup_pad        = L_WAKEUPAD_1,
#elif defined (CHIP_EC718)
        .wakeup_pad        = L_WAKEUPAD_2,
#endif
        .insert_level      = L_IO_HIGH,
        .trigger           = L_INT_EDGE_BOTH,
        .pull_mode         = LIOT_FORCE_PULL_UP,
        .debounce_ms       = SIMHOTPLUG_DEBOUNCE_MS,
        .enable_ps_event_cb = true,
    };

    if(LIOT_HOTPLUG_SUCCESS != Liot_HotplugEventCb(demo_hotplug_event_handler))
    {
        liot_trace("hotplug: register callback failed");
        return;
    }

    if(LIOT_HOTPLUG_SUCCESS != Liot_HotplugInit(&cfg))
    {
        liot_trace("hotplug: init failed");
        return;
    }

    if(LIOT_DATACALL_SUCCESS != Liot_PsEventCb(demo_ps_event_handler))
    {
        liot_trace("hotplug: Liot_PsEventCb register failed");
    }

    liot_trace("hotplug: init done, current state: %s",
               Liot_HotplugIsInserted() ? "inserted" : "removed");

    while(1)
    {
        liot_rtos_task_sleep_ms(5000);
        liot_trace("hotplug: polling state: %s",
                   Liot_HotplugIsInserted() ? "inserted" : "removed");
    }
}
