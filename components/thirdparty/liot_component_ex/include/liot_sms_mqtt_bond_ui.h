#pragma once

/* Shared Bond LVGL page integration.
 *
 * The component owns the page, theme, copy and LVGL assets. Platform code
 * supplies product configuration and small platform callbacks for storage,
 * identity, time, Album sessions and voice replay. The page depends on LVGL
 * and the opaque platform handle; the UI watch-shell coupling lives behind the
 * component's UI backend port, while the SMS core and non-UI builds do not. */

#include <stdbool.h>
#include <stdint.h>

#include "liot_error.h"
#include "lvgl.h"
#include "liot_sms_mqtt.h"
#include "liot_sms_mqtt_bond.h"
#include "liot_sms_mqtt_bond_identity.h"
#include "liot_sms_mqtt_bond_store.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Opaque platform/page handle. The liot_lvgl and target-LVGL backends may use
 * different concrete objects behind it; the page only forwards it to platform
 * callbacks and never dereferences it. */
typedef void *liot_sms_mqtt_bond_ui_handle_t;

typedef struct {
    uint16_t year;
    uint8_t month;
    uint8_t day;
    uint8_t hour;
    uint8_t minute;
} liot_sms_mqtt_bond_ui_time_t;

/* Portable notification payload; the platform maps it to its watch shell's
 * notification API (the EC718 adapter uses liot_lvgl_ui_watch). */
typedef struct {
    char source[24];
    char title[40];
    char body[64];
    uint32_t timestamp;
} liot_sms_mqtt_bond_ui_notification_t;

typedef struct {
    const char *broker_host;
    uint16_t broker_port;
    const char *username;
    const char *password;
    const char *device_id; /**< Explicit id or LIOT_SMS_MQTT_BOND_IDENTITY_AUTO. */
    uint64_t relationship_start_epoch;
    bool shared_session;

    /* Required platform hooks. */
    liot_err_t (*identity_resolve)(
        void *ctx, const char *configured_id,
        char device_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U],
        char client_id[LIOT_SMS_MQTT_BOND_IDENTITY_CLIENT_ID_CAP]);
    const liot_sms_mqtt_bond_store_ops_t *(*store_ops)(void *ctx);
    liot_err_t (*profile_load)(void *ctx, const char *device_id,
                               liot_bond_profile_t *out);
    liot_err_t (*profile_save)(void *ctx, const char *device_id,
                               const liot_bond_profile_t *profile);

    /* Optional platform hooks; no callback means the related feature is
     * unavailable, not an error, except where a runtime feature needs it. */
    bool (*get_local_time)(void *ctx, liot_sms_mqtt_bond_ui_time_t *out);
    liot_cloud_mqtt_session_t *(*album_acquire)(void *ctx, const char *host,
                                                 uint16_t port);
    void (*album_release)(void *ctx, liot_cloud_mqtt_session_t *session);

    /* Platform hooks required by the page's notification, home-close and
     * lifecycle paths. The page owns its LVGL content and app registry entry;
     * platform code owns the shell behavior behind these callbacks. */
    liot_err_t (*show_notification)(
        void *ctx, liot_sms_mqtt_bond_ui_handle_t handle,
        const liot_sms_mqtt_bond_ui_notification_t *notification);
    liot_err_t (*home_request_close)(void *ctx,
                                     liot_sms_mqtt_bond_ui_handle_t handle);
    bool (*is_default_handle)(void *ctx,
                              liot_sms_mqtt_bond_ui_handle_t handle);
    bool (*is_started)(void *ctx, liot_sms_mqtt_bond_ui_handle_t handle);
    uint32_t (*get_now_epoch)(void *ctx,
                              liot_sms_mqtt_bond_ui_handle_t handle);

#if defined(LIOT_BOND_VOICE_ENABLE) && LIOT_BOND_VOICE_ENABLE
    liot_err_t (*audio_handoff)(void *ctx);
    liot_err_t (*audio_resume)(void *ctx);
    liot_err_t (*voice_replay_load)(void *ctx, const char *device_id,
                                    const char *peer_id,
                                    liot_bond_voice_replay_t *out);
    bool (*voice_replay_contains)(void *ctx,
                                  const liot_bond_voice_replay_t *replay,
                                  uint32_t clip_id);
    liot_err_t (*voice_replay_record)(void *ctx, const char *device_id,
                                      liot_bond_voice_replay_t *replay,
                                      uint32_t clip_id);
#endif
    void *ctx;
} liot_sms_mqtt_bond_ui_cfg_t;

/* Platform port: fill the product configuration and platform hooks. Return
 * false when required identity/storage/profile hooks are unavailable. The
 * component calls this from the page open path; the lifetime of the strings
 * and callbacks must cover the lifetime of the opened page. */
bool liot_sms_mqtt_bond_ui_platform_config(
    liot_sms_mqtt_bond_ui_cfg_t *cfg);

liot_err_t liot_sms_mqtt_bond_ui_open(liot_sms_mqtt_bond_ui_handle_t handle,
                                     lv_obj_t **screen_out);
liot_err_t liot_sms_mqtt_bond_ui_shutdown(void);
void liot_sms_mqtt_bond_ui_force_link(void);

/* Compatibility aliases used by the EC718 watch shell and live simulator.
 * New platforms should use the liot_sms_mqtt_bond_ui_* names above. */
void app_bond_ui_force_link(void);
liot_err_t app_bond_ui_open(liot_sms_mqtt_bond_ui_handle_t handle,
                            lv_obj_t **screen_out);
liot_err_t app_bond_ui_shutdown(void);

#ifdef __cplusplus
}
#endif
