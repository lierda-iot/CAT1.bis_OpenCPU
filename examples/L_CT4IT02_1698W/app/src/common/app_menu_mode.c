/**
 * @file app_menu_mode.c
 * @brief Runtime choice, plus optional small NVM preference, for the home mode.
 */
#include "app_menu_mode.h"

#include <stddef.h>
#include <stdint.h>

#if APP_MENU_HOME_PERSIST_EFFECTIVE
#include "liot_log.h"
#include "liot_nv.h"

#define MENU_MODE_CFG_NAME       "menu_mode.cfg"
#define MENU_MODE_CFG_SIZE       6u
#define MENU_MODE_CFG_MAGIC0     0x4Du
#define MENU_MODE_CFG_MAGIC1     0x48u
#define MENU_MODE_CFG_VERSION    0x01u
#define MENU_MODE_CFG_MODE_OFF   3u
#define MENU_MODE_CFG_CRC_OFF    4u
#define MENU_MODE_CRC_POLY       0x1021u
#define MENU_MODE_CRC_INIT       0xFFFFu

static bool s_mode_loaded;

static uint16_t app_menu_mode_crc16(const uint8_t *data, size_t length)
{
  uint16_t crc = MENU_MODE_CRC_INIT;
  size_t i;
  unsigned int bit;

  for (i = 0; i < length; ++i) {
    crc ^= (uint16_t)((uint16_t)data[i] << 8);
    for (bit = 0; bit < 8u; ++bit) {
      if ((crc & 0x8000u) != 0u) {
        crc = (uint16_t)((uint16_t)(crc << 1) ^ MENU_MODE_CRC_POLY);
      } else {
        crc = (uint16_t)(crc << 1);
      }
    }
  }
  return crc;
}

static void app_menu_mode_encode(uint8_t record[MENU_MODE_CFG_SIZE],
                                 app_menu_home_mode_t mode)
{
  uint16_t crc;

  record[0] = MENU_MODE_CFG_MAGIC0;
  record[1] = MENU_MODE_CFG_MAGIC1;
  record[2] = MENU_MODE_CFG_VERSION;
  record[MENU_MODE_CFG_MODE_OFF] = (mode == APP_MENU_HOME_MODE_MAP) ? 1u : 0u;
  crc = app_menu_mode_crc16(record, MENU_MODE_CFG_CRC_OFF);
  record[MENU_MODE_CFG_CRC_OFF] = (uint8_t)(crc & 0xFFu);
  record[MENU_MODE_CFG_CRC_OFF + 1u] = (uint8_t)((crc >> 8) & 0xFFu);
}

static bool app_menu_mode_decode(const uint8_t record[MENU_MODE_CFG_SIZE],
                                 app_menu_home_mode_t *mode)
{
  uint16_t crc;
  uint8_t encoded;

  if (record[0] != MENU_MODE_CFG_MAGIC0 ||
      record[1] != MENU_MODE_CFG_MAGIC1 ||
      record[2] != MENU_MODE_CFG_VERSION) {
    return false;
  }
  crc = app_menu_mode_crc16(record, MENU_MODE_CFG_CRC_OFF);
  if (record[MENU_MODE_CFG_CRC_OFF] != (uint8_t)(crc & 0xFFu) ||
      record[MENU_MODE_CFG_CRC_OFF + 1u] != (uint8_t)((crc >> 8) & 0xFFu)) {
    return false;
  }
  encoded = record[MENU_MODE_CFG_MODE_OFF];
  if (encoded == 0u) {
    *mode = APP_MENU_HOME_MODE_ONECELL;
    return true;
  }
  if (encoded == 1u) {
    *mode = APP_MENU_HOME_MODE_MAP;
    return true;
  }
  return false;
}
#endif /* APP_MENU_HOME_PERSIST_EFFECTIVE */

#if APP_MENU_HOME_MAP
static app_menu_home_mode_t s_home_mode = APP_MENU_HOME_MODE_MAP;
#else
static app_menu_home_mode_t s_home_mode = APP_MENU_HOME_MODE_ONECELL;
#endif

app_menu_home_mode_t app_menu_home_mode_get(void)
{
  return s_home_mode;
}

bool app_menu_home_mode_available(app_menu_home_mode_t mode)
{
  switch (mode) {
  case APP_MENU_HOME_MODE_ONECELL:
    return APP_MENU_DRAWER_COMPILED != 0;
  case APP_MENU_HOME_MODE_MAP:
    return APP_MENU_MAP_COMPILED != 0;
  default:
    return false;
  }
}

void app_menu_home_mode_load(void)
{
#if APP_MENU_HOME_PERSIST_EFFECTIVE
  uint8_t record[MENU_MODE_CFG_SIZE];
  app_menu_home_mode_t mode;
  int ret;

  if (s_mode_loaded) return;
  s_mode_loaded = true;

  ret = liot_nvm_fread(MENU_MODE_CFG_NAME, record, sizeof(record), 1u);
  if (ret != (int)sizeof(record)) {
    liot_trace("[menu_mode] load fallback ret=%d", ret);
    return;
  }
  if (!app_menu_mode_decode(record, &mode) ||
      !app_menu_home_mode_available(mode)) {
    liot_trace("[menu_mode] load fallback invalid");
    return;
  }
  s_home_mode = mode;
  liot_trace("[menu_mode] load mode=%s",
             mode == APP_MENU_HOME_MODE_MAP ? "map" : "onecell");
#endif
}

bool app_menu_home_mode_set(app_menu_home_mode_t mode)
{
  if (!app_menu_home_mode_available(mode)) {
    return false;
  }
  if (s_home_mode == mode) {
    return true;
  }
  s_home_mode = mode;
#if APP_MENU_HOME_PERSIST_EFFECTIVE
  {
    uint8_t record[MENU_MODE_CFG_SIZE];
    int ret;

    app_menu_mode_encode(record, mode);
    ret = liot_nvm_fwrite(MENU_MODE_CFG_NAME, record, sizeof(record), 1u);
    if (ret == (int)sizeof(record)) {
      liot_trace("[menu_mode] saved=%s",
                 mode == APP_MENU_HOME_MODE_MAP ? "map" : "onecell");
    } else {
      liot_trace("[menu_mode] save fail ret=%d", ret);
    }
  }
#endif
  return true;
}
