/**
 * @file miss_platform.c
 * @brief Target platform adapter for the Miss LVGL page.
 *
 * Ownership stays split: the SDK owns the page, Bond state machine and
 * storage records; this file only supplies target time/identity hooks and the
 * target app-shell callbacks.
 */

#include "miss_platform.h"

#include "app_time.h"
#include "bond_identity.h"
#include "bond_store.h"
#include "liot_rtc.h"
#include "liot_sms_mqtt_bond_ui.h"
#include "miss_config.h"

#include <stdint.h>
#include <string.h>

static uint8_t s_handle_context;
static bool s_page_started;

void *miss_platform_handle(void) { return &s_handle_context; }

void miss_platform_set_page_started(bool started) {
  s_page_started = started;
}

static liot_err_t miss_identity_resolve(
    void *ctx, const char *configured_id,
    char device_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U],
    char client_id[LIOT_SMS_MQTT_BOND_IDENTITY_CLIENT_ID_CAP]) {
  (void)ctx;
  return bond_identity_resolve(configured_id, device_id, client_id);
}

static const liot_sms_mqtt_bond_store_ops_t *miss_store_ops(void *ctx) {
  (void)ctx;
  return bond_store_ops();
}

static liot_err_t miss_profile_load(void *ctx, const char *device_id,
                                    liot_bond_profile_t *out) {
  (void)ctx;
  return bond_store_name_load(device_id, out);
}

static liot_err_t miss_profile_save(void *ctx, const char *device_id,
                                    const liot_bond_profile_t *profile) {
  (void)ctx;
  return bond_store_name_save(device_id, profile);
}

static bool miss_get_local_time(void *ctx,
                                liot_sms_mqtt_bond_ui_time_t *out) {
  liot_rtc_time_s local;

  (void)ctx;
  if (out == NULL || !app_time_get_rtc_display(&local)) return false;
  out->year = (uint16_t)local.tm_year;
  out->month = (uint8_t)local.tm_mon;
  out->day = (uint8_t)local.tm_mday;
  out->hour = (uint8_t)local.tm_hour;
  out->minute = (uint8_t)local.tm_min;
  return true;
}

/* The target does not provide system notifications. Returning an error keeps
 * that unsupported feature honest; the visible page still receives events. */
static liot_err_t miss_show_notification(
    void *ctx, liot_sms_mqtt_bond_ui_handle_t handle,
    const liot_sms_mqtt_bond_ui_notification_t *notification) {
  (void)ctx;
  (void)handle;
  (void)notification;
  return LIOT_ERR_NOT_SUPPORTED;
}

/* The target menu owns the only exit gesture: swipe-up -> go_home -> leave.
 * The page's right swipe must not navigate or start a second shutdown. */
static liot_err_t miss_home_request_close(
    void *ctx, liot_sms_mqtt_bond_ui_handle_t handle) {
  (void)ctx;
  (void)handle;
  return LIOT_OK;
}

static bool miss_is_default_handle(
    void *ctx, liot_sms_mqtt_bond_ui_handle_t handle) {
  (void)ctx;
  return handle == &s_handle_context;
}

static bool miss_is_started(void *ctx,
                            liot_sms_mqtt_bond_ui_handle_t handle) {
  (void)ctx;
  return handle == &s_handle_context && s_page_started;
}

/* liot_rtc_get_time() is UTC. The target watch face adds eight hours for its
 * local display, but notification timestamps and DND comparisons need epoch
 * seconds, so convert the raw UTC fields here without touching the shared
 * app_time helper. */
static bool miss_utc_to_epoch(const liot_rtc_time_s *tm, uint32_t *out) {
  int64_t days;
  int64_t secs;
  int64_t shifted_year;
  int64_t shifted_month;
  int64_t era;
  int64_t yoe;
  int64_t doy;
  int64_t doe;

  if (tm == NULL || out == NULL || tm->tm_year < 1970 ||
      tm->tm_year > 2100 || tm->tm_mon < 1 || tm->tm_mon > 12 ||
      tm->tm_mday < 1 || tm->tm_mday > 31 || tm->tm_hour < 0 ||
      tm->tm_hour > 23 || tm->tm_min < 0 || tm->tm_min > 59 ||
      tm->tm_sec < 0 || tm->tm_sec > 59) {
    return false;
  }

  shifted_year = (int64_t)tm->tm_year - (tm->tm_mon <= 2 ? 1 : 0);
  shifted_month = (int64_t)tm->tm_mon + (tm->tm_mon <= 2 ? 12 : 0);
  era = (shifted_year >= 0 ? shifted_year : shifted_year - 399) / 400;
  yoe = shifted_year - era * 400;
  doy = (153 * (shifted_month - 3) + 2) / 5 + tm->tm_mday - 1;
  doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  days = era * 146097 + doe - 719468;
  secs = days * 86400 +
         (int64_t)tm->tm_hour * 3600 +
         (int64_t)tm->tm_min * 60 +
         (int64_t)tm->tm_sec;
  if (secs < 0 || secs > (int64_t)UINT32_MAX) return false;
  *out = (uint32_t)secs;
  return true;
}

static uint32_t miss_get_now_epoch(
    void *ctx, liot_sms_mqtt_bond_ui_handle_t handle) {
  liot_rtc_time_s utc;
  uint32_t epoch = 0U;

  (void)ctx;
  (void)handle;
  if (liot_rtc_get_time(&utc) != LIOT_RTC_SUCCESS) return 0U;
  if (!miss_utc_to_epoch(&utc, &epoch)) return 0U;
  return epoch;
}

bool liot_sms_mqtt_bond_ui_platform_config(
    liot_sms_mqtt_bond_ui_cfg_t *cfg) {
  if (cfg == NULL) return false;
  memset(cfg, 0, sizeof(*cfg));
  cfg->broker_host = APP_MISS_BROKER_HOST;
  cfg->broker_port = (uint16_t)APP_MISS_BROKER_PORT;
  cfg->username = APP_MISS_MQTT_USERNAME;
  cfg->password = APP_MISS_MQTT_PASSWORD;
  cfg->device_id = APP_MISS_DEVICE_ID;
  cfg->relationship_start_epoch =
      (uint64_t)APP_MISS_RELATIONSHIP_START_EPOCH;
  cfg->shared_session = false;
  cfg->identity_resolve = miss_identity_resolve;
  cfg->store_ops = miss_store_ops;
  cfg->profile_load = miss_profile_load;
  cfg->profile_save = miss_profile_save;
  cfg->get_local_time = miss_get_local_time;
  cfg->show_notification = miss_show_notification;
  cfg->home_request_close = miss_home_request_close;
  cfg->is_default_handle = miss_is_default_handle;
  cfg->is_started = miss_is_started;
  cfg->get_now_epoch = miss_get_now_epoch;
  return true;
}
