#ifndef XIAOZHI_CORE_H
#define XIAOZHI_CORE_H

#include <stdbool.h>
#include <stdint.h>

#define XZ_OTA_URL "https://api.tenclass.net/xiaozhi/ota/"
#define XZ_DEVICE_ID_SIZE 18
#define XZ_CLIENT_ID_SIZE 37
#define XZ_WS_URL_SIZE 256
#define XZ_WS_TOKEN_SIZE 512
#define XZ_WS_RECONNECT_MAX      3
#define XZ_WS_RECONNECT_DELAY_MS 2000
#define XZ_ACTIVATION_CODE_SIZE 16

typedef struct {
    char device_id[XZ_DEVICE_ID_SIZE];
    char client_id[XZ_CLIENT_ID_SIZE];
    char websocket_url[XZ_WS_URL_SIZE];
    char websocket_token[XZ_WS_TOKEN_SIZE];
    int websocket_version;
    char activation_code[XZ_ACTIVATION_CODE_SIZE];
    char activation_message[128];
    char activation_challenge[96];
    bool activation_required;
} xiaozhi_config_t;

int xiaozhi_identity_init(xiaozhi_config_t *config);
int xiaozhi_network_start(void);
int xiaozhi_ota_check(xiaozhi_config_t *config);
int xiaozhi_ota_activate(const xiaozhi_config_t *config);
int xiaozhi_ws_run(const xiaozhi_config_t *config);
int xiaozhi_ws_wait_connect_request(uint32_t timeout_ms);
int xiaozhi_audio_init(void);
int xiaozhi_audio_probe_init(void);
int xiaozhi_opus_probe_init(void);
int xiaozhi_audio_capture_opus(uint8_t *opus_data, int capacity);
int xiaozhi_audio_capture_flush_opus(uint8_t *opus_data, int capacity);
int xiaozhi_audio_capture_discard(void);
void xiaozhi_audio_capture_session_begin(void);
void xiaozhi_audio_capture_session_end(void);
int xiaozhi_capture_init(void);
void xiaozhi_capture_begin(void);
void xiaozhi_capture_end(void);
int xiaozhi_capture_read(uint8_t *pcm, int len, uint32_t timeout);
int xiaozhi_capture_read_nowait(uint8_t *pcm, int len);
int xiaozhi_audio_decode_append(const uint8_t *opus_data, int length);
void xiaozhi_audio_tts_reset(void);
void xiaozhi_audio_tts_abort(void);
int xiaozhi_audio_tts_play(void);
void xiaozhi_ui_init(void);

/* Spawn the protocol task and return. Safe from any task; unlike the demo's
 * liot_audio_es8375_demo_thread(), it never deletes the caller. Calling it again
 * after a stop resumes the parked service instead of spawning a second task. */
int xiaozhi_main_start(void);

/* Map-exit hook: ends the talking/capture/TTS session. The protocol task and its
 * websocket stay alive (restarting them reset the module on 2026-12-14). */
void xiaozhi_main_stop(void);

/* True while the assistant page owns the session; TTS arriving while it is
 * false is dropped so a background socket cannot talk over the map. */
bool xiaozhi_session_active(void);

/* Wake the idle reconnect wait so a warm entry can re-open the socket without
 * restarting the task (the same signal a talk press uses). */
void xiaozhi_ws_wake(void);

/* App build: create and show the page only. The shell already initialised the
 * panel and LVGL, so this must not call lvgl_init(). Safe to call twice. */
void xiaozhi_ui_attach(void);
void xiaozhi_ui_status(const char *status);
/* Publish the activation code to the assistant page; NULL or "" hides it.
 * Called from the protocol task, the UI work is deferred to the LVGL task. */
void xiaozhi_ui_activation_set(const char *code);
bool xiaozhi_talk_set(bool pressed);

/* Stop the talk state when the page leaves the screen without the assistant
 * ending: the board map's back gesture calls this. The page object is released
 * too, and the protocol task stays parked until the next entry resumes it. */
void xiaozhi_ui_stop(void);

#endif
