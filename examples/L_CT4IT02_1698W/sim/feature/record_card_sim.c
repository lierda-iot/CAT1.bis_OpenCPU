/**
 * @file record_card_sim.c
 * @brief Host-simulator stand-in for record_card_service.c.
 *
 * The real service owns ES8375, Opus and the internal filesystem, none of
 * which exists on the host. This branch keeps the page's button/status
 * contract deterministic so the simulator can render its idle, recording and
 * playing states without touching audio.
 */
#include "record_card_sim.h"

#include <string.h>

#include "liot_log.h"
#include "liot_os.h"
#include "lvgl.h"
#include "ui_touch.h"
#include "ui_widgets.h"

#include "record_card_service.h"
#include "record_card_ui.h"

#define RC_SIM_TAG  "[record-card-sim]"

static record_card_status_t s_status;

static void rc_sim_touch(ui_event_t event, int32_t x, int32_t y)
{
    (void)event;
    (void)x;
    (void)y;
}

bool record_card_service_enter(void)
{
    (void)memset(&s_status, 0, sizeof(s_status));
    s_status.state = RC_STATE_IDLE;
    s_status.has_data = true;
    s_status.opus = true;
    s_status.max_ms = (uint32_t)RC_OPUS_MAX_SECONDS_HARD * 1000u;
    s_status.total_ms = 5000u;
    return true;
}

void record_card_service_leave(void)
{
    s_status.state = RC_STATE_INIT;
}

void record_card_service_start(void)
{
    if (s_status.state != RC_STATE_IDLE) return;
    s_status.state = RC_STATE_RECORDING;
    s_status.elapsed_ms = 60000u;
    s_status.level = 55u;
}

void record_card_service_stop(void)
{
    if (s_status.state == RC_STATE_RECORDING) {
        s_status.state = RC_STATE_PLAYING;
        s_status.elapsed_ms = 2000u;
        s_status.total_ms = 5000u;
        s_status.has_data = true;
        s_status.level = 0u;
    } else if (s_status.state == RC_STATE_PLAYING) {
        s_status.state = RC_STATE_IDLE;
        s_status.elapsed_ms = s_status.total_ms;
    }
}

void record_card_service_replay(void)
{
    if (s_status.state != RC_STATE_IDLE || !s_status.has_data) return;
    s_status.state = RC_STATE_PLAYING;
    s_status.elapsed_ms = 2000u;
    s_status.level = 0u;
}

void record_card_service_delete(void)
{
    if (s_status.state != RC_STATE_IDLE) return;
    s_status.has_data = false;
    s_status.elapsed_ms = 0u;
    s_status.total_ms = 0u;
    s_status.level = 0u;
}

bool record_card_service_retry(void)
{
    s_status.state = RC_STATE_IDLE;
    return true;
}

void record_card_service_get_status(record_card_status_t *status)
{
    if (status != NULL) {
        *status = s_status;
    }
}

void record_card_service_thread(void *argv)
{
    (void)argv;
    if (ui_panel_begin(RC_SIM_TAG) != 0) {
        return;
    }
    (void)ui_touch_begin(RC_SIM_TAG, rc_sim_touch);
    (void)record_card_service_enter();
    if (!record_card_ui_sim_build()) {
        liot_trace(RC_SIM_TAG " page build failed\n");
        return;
    }
    for (;;) {
        lv_task_handler();
        liot_rtos_task_sleep_ms(5u);
    }
}
