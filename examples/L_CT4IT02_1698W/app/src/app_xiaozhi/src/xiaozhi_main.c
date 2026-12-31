#include "xiaozhi_core.h"

#include <string.h>

#include "app_owner.h"
#include "liot_log.h"
#include "liot_os.h"

/* Below this the page and audio bring-up are not worth risking an OOM. */
#define XZ_LOW_HEAP_LIMIT (200u * 1024u)

static liot_task_t g_xz_task = NULL;
static volatile bool g_xz_session_active;

static void xiaozhi_ws_idle(void)
{
    liot_trace("[xiaozhi] ws idle; connect on next press\n");
}

/* Keep the activation page authoritative against the OTA check. The activate
 * POST can fail or stall, so every wait round starts from the OTA state. */
static void xiaozhi_wait_for_activation(xiaozhi_config_t *config)
{
    int ret;

    for (;;) {
        ret = xiaozhi_ota_check(config);
        liot_trace("[xiaozhi] OTA ret=%d activation=%d code=%s ws_url_len=%u token_len=%u\n",
                   ret, config->activation_required, config->activation_code,
                   (unsigned)strlen(config->websocket_url),
                   (unsigned)strlen(config->websocket_token));
        if (ret != 0) {
            liot_rtos_task_sleep_s(10);
            continue;
        }
        if (!config->activation_required) {
            xiaozhi_ui_activation_set(NULL);
            liot_trace("[xiaozhi] activated; websocket configuration ready\n");
            return;
        }
        liot_trace("[xiaozhi] activation code=%s message=%s\n",
                   config->activation_code, config->activation_message);
        xiaozhi_ui_activation_set(config->activation_code);
        ret = xiaozhi_ota_activate(config);
        liot_trace("[xiaozhi] activate result=%d\n", ret);
        if (ret == 1) liot_rtos_task_sleep_s(3);
        else if (ret < 0) liot_rtos_task_sleep_s(10);
    }
}

static void xiaozhi_main_thread(void *argument)
{
    xiaozhi_config_t config;
    int ret;
    int attempt;
    (void)argument;
    memset(&config, 0, sizeof(config));

    liot_trace("[xiaozhi] demo start\n");
    for (;;) {

        ret = xiaozhi_network_start();
        if (ret == 0) break;
        liot_trace("[xiaozhi] network startup failed ret=%d; retry in 10s\n", ret);
        liot_rtos_task_sleep_s(10);
    }
    for (;;) {

        ret = xiaozhi_identity_init(&config);
        if (ret == 0) break;
        liot_trace("[xiaozhi] identity startup failed ret=%d; retry in 3s\n", ret);
        liot_rtos_task_sleep_s(3);
    }

    ret = xiaozhi_audio_probe_init();
    liot_trace("[xiaozhi] audio probe result=%d\n", ret);
    ret = xiaozhi_opus_probe_init();
    liot_trace("[xiaozhi] opus probe result=%d\n", ret);
    xiaozhi_ui_init();

    xiaozhi_wait_for_activation(&config);

    for (;;) {

        ret = xiaozhi_ws_run(&config);
        liot_trace("[xiaozhi] websocket exited ret=%d\n", ret);

        if (ret != -21 && ret != 0) {
            liot_trace("[xiaozhi] websocket setup failed; reconnect in 5s\n");
            liot_rtos_task_sleep_s(5);
            if (xiaozhi_ota_check(&config) == 0 &&
                config.activation_required)
                xiaozhi_wait_for_activation(&config);
            continue;
        }
        /* Server closed the connection (idle timeout). No automatic
         * reconnect: wait for the next press to re-establish the WS. */
        xiaozhi_ws_idle();
        for (;;) {

            /* Use a finite wait as a safety backstop; press requests release
             * the semaphore from the UI/talk path to wake this loop. */
            if (xiaozhi_ws_wait_connect_request(60000) != LIOT_OSI_SUCCESS) {
                liot_trace("[xiaozhi] ws wait wake failed; retry in 1s\n");
                liot_rtos_task_sleep_s(1);
                continue;
            }
            if (xiaozhi_ota_check(&config) == 0 &&
                config.activation_required)
                xiaozhi_wait_for_activation(&config);
            attempt = 0;
            while (attempt < XZ_WS_RECONNECT_MAX) {
                ++attempt;
                liot_trace("[xiaozhi] press reconnect attempt=%d/%d\n",
                           attempt, XZ_WS_RECONNECT_MAX);
                ret = xiaozhi_ws_run(&config);
                liot_trace("[xiaozhi] websocket re-run ret=%d\n", ret);
                if (ret != -21 && ret != 0) {
                    if (attempt < XZ_WS_RECONNECT_MAX)
                        liot_rtos_task_sleep_ms(XZ_WS_RECONNECT_DELAY_MS);
                    continue;
                }
                if (ret == -21)
                    liot_trace("[xiaozhi] press reconnect closed again; wait for next press\n");
                break;
            }
            if (attempt >= XZ_WS_RECONNECT_MAX)
                liot_trace("[xiaozhi] press reconnect exhausted; wait for next press\n");
        }
    }
}

/* Spawn the protocol task and return. This is the only entry an app-mode caller
 * may use: the demo's liot_audio_es8375_demo_thread() is a *thread body* and ends
 * with liot_rtos_task_delete(NULL), so calling it from the menu (which runs on the
 * LVGL task) deleted LVGL itself - the page never appeared and every later
 * AT+SCRSHOT answered "capturing" with nothing behind it (2026-12-12). */
int xiaozhi_main_start(void)
{
    int ret;

    /* The protocol task lives for the image: the map exit only ends the voice
       session, and re-entry reuses the running task (the page is rebuilt and the
       socket reconnects on the next press). Stopping/restarting the task itself
       reset the module on 2026-12-14, see docs/board-map-exit-and-gesture-plan. */
    if (g_xz_task != NULL) {
        liot_trace("[xiaozhi] service already running; reuse\n");
        g_xz_session_active = true;
        /* If the server dropped the socket while the map was showing, the task
           is parked in its idle wait. Wake it so the normal reconnect path runs
           now, instead of waiting for the first talk press. */
        xiaozhi_ws_wake();
        liot_trace("[xiaozhi] warm reconnect requested\n");
        return 0;
    }
    if ((unsigned long)liot_xPortGetFreeHeapSize() < XZ_LOW_HEAP_LIMIT) {
        liot_trace("[xiaozhi] low heap %u; service not started\n",
                   (unsigned int)liot_xPortGetFreeHeapSize());
        return -1;
    }
    ret = liot_rtos_task_create(&g_xz_task, 32 * 1024, LIOT_APP_TASK_PRIORITY,
                                "xiaozhi_main", xiaozhi_main_thread, NULL);
    if (ret != 0) g_xz_task = NULL;
    g_xz_session_active = (ret == 0);
    liot_trace("[xiaozhi] main task create ret=%d handle=%p stack=32768\n",
               ret, g_xz_task);
    return ret;
}

/* Map-mode exit, session level. End the talking/capture/TTS activity and let the
 * page go; the protocol task and its websocket stay alive so the next entry does
 * not have to re-run network/audio bring-up (that restart path reset the module
 * twice in measurements on 2026-12-14). The socket is left to the server's idle
 * timeout, exactly as before this change. */
void xiaozhi_main_stop(void)
{
    liot_trace("[xiaozhi] session stop requested\n");
    g_xz_session_active = false;
    (void)xiaozhi_talk_set(false);
    xiaozhi_capture_end();
    xiaozhi_audio_tts_abort();
}

/* True while the assistant page owns the session. The websocket can stay
 * connected after the page is gone; TTS frames arriving then must be dropped,
 * or the assistant would talk to a map screen (and hold the codec). */
bool xiaozhi_session_active(void)
{
    return g_xz_session_active;
}

void liot_audio_es8375_demo_thread(void *argument)
{
    (void)argument;

    (void)xiaozhi_main_start();
    /* Demo images enter through this function as a task body; the task spawned
     * above owns the work, so this thread is finished. */
    liot_rtos_task_delete(NULL);
}
