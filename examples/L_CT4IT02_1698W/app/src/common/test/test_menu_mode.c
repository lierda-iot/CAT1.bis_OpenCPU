#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "app_menu_mode.h"
#include "liot_nv.h"

#define CFG_NAME "menu_mode.cfg"

static uint8_t s_file[6];
static int s_file_len;
static int s_exists;
static int s_fail_read;
static int s_fail_write;
static int s_reads;
static int s_write_attempts;
static int s_writes;

static uint16_t ref_crc16(const uint8_t *data, size_t len)
{
    uint16_t crc = 0xFFFFu;
    size_t i;
    unsigned bit;

    for (i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (bit = 0; bit < 8u; ++bit) {
            crc = (crc & 0x8000u) ? (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u)
                                  : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

static void make_record(uint8_t rec[6], uint8_t mode)
{
    uint16_t crc;

    rec[0] = 0x4Du;
    rec[1] = 0x48u;
    rec[2] = 0x01u;
    rec[3] = mode;
    crc = ref_crc16(rec, 4u);
    rec[4] = (uint8_t)(crc & 0xFFu);
    rec[5] = (uint8_t)(crc >> 8);
}

int liot_nvm_fread(const char *name, void *buffer, size_t size, size_t num)
{
    int want = (int)(size * num);

    if (name == NULL || strcmp(name, CFG_NAME) != 0) return -99;
    ++s_reads;
    if (s_fail_read) return -1;
    if (!s_exists) return -2;
    if (want > s_file_len) want = s_file_len;
    if (want > 0) memcpy(buffer, s_file, (size_t)want);
    return want;
}

int liot_nvm_fwrite(const char *name, void *buffer, size_t size, size_t num)
{
    int len = (int)(size * num);

    if (name == NULL || strcmp(name, CFG_NAME) != 0) return -99;
    ++s_write_attempts;
    if (s_fail_write) return -3;
    if (len != 6) return -4;
    memcpy(s_file, buffer, 6u);
    s_file_len = len;
    s_exists = 1;
    ++s_writes;
    return len;
}

static int expect(int cond, const char *what)
{
    if (!cond) {
        fprintf(stderr, "FAIL: %s\n", what);
        return 1;
    }
    return 0;
}

static int run_scenario(const char *name)
{
    uint8_t rec[6];
    int failures = 0;

    /* Initial RAM mode in this build: APP_MENU_HOME_MAP=0 -> onecell. */
    failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                       "initial mode is onecell (build default)");

    if (strcmp(name, "save_load") == 0) {
        failures += expect(app_menu_home_mode_set(APP_MENU_HOME_MODE_MAP),
                           "set map accepted");
        failures += expect(s_writes == 1 && s_write_attempts == 1,
                           "map change writes once");
        make_record(rec, 1u);
        failures += expect(memcmp(s_file, rec, 6u) == 0,
                           "encoded bytes match 4D480101C644");
        failures += expect(app_menu_home_mode_set(APP_MENU_HOME_MODE_MAP),
                           "same map accepted");
        failures += expect(s_write_attempts == 1, "same value does not write");
        app_menu_home_mode_load();
        failures += expect(s_reads == 1, "load reads once");
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP,
                           "loaded mode is map");
        failures += expect(s_write_attempts == 1, "load does not write");
        s_exists = 0;
        app_menu_home_mode_load();
        failures += expect(s_reads == 1, "second load is idempotent");
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP,
                           "second load keeps runtime mode");
        failures += expect(app_menu_home_mode_set(APP_MENU_HOME_MODE_ONECELL),
                           "set onecell accepted");
        failures += expect(s_writes == 2, "change back writes once");
        make_record(rec, 0u);
        failures += expect(memcmp(s_file, rec, 6u) == 0,
                           "encoded onecell bytes match 4D480100E754");
    } else if (strcmp(name, "corrupt_crc") == 0) {
        make_record(rec, 1u);
        rec[4] ^= 1u;
        memcpy(s_file, rec, 6u);
        s_file_len = 6; s_exists = 1;
        app_menu_home_mode_load();
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                           "bad CRC falls back to build default");
        failures += expect(s_reads == 1 && s_write_attempts == 0,
                           "bad CRC load does not write");
        failures += expect(memcmp(s_file, rec, 6u) == 0,
                           "bad file is preserved");
        failures += expect(app_menu_home_mode_set(APP_MENU_HOME_MODE_ONECELL),
                           "same default mode accepted");
        failures += expect(s_write_attempts == 0, "same default does not write");
    } else if (strcmp(name, "invalid_version") == 0) {
        make_record(rec, 1u); rec[2] = 2u;
        { uint16_t crc = ref_crc16(rec, 4u); rec[4] = (uint8_t)crc; rec[5] = (uint8_t)(crc >> 8); }
        memcpy(s_file, rec, 6u); s_file_len = 6; s_exists = 1;
        app_menu_home_mode_load();
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                           "unknown version falls back");
        failures += expect(s_write_attempts == 0, "invalid version no write");
    } else if (strcmp(name, "invalid_magic") == 0) {
        make_record(rec, 1u); rec[0] = 0u;
        { uint16_t crc = ref_crc16(rec, 4u); rec[4] = (uint8_t)crc; rec[5] = (uint8_t)(crc >> 8); }
        memcpy(s_file, rec, 6u); s_file_len = 6; s_exists = 1;
        app_menu_home_mode_load();
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                           "bad magic falls back");
    } else if (strcmp(name, "invalid_mode") == 0) {
        make_record(rec, 2u);
        memcpy(s_file, rec, 6u); s_file_len = 6; s_exists = 1;
        app_menu_home_mode_load();
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                           "bad mode falls back");
        failures += expect(app_menu_home_mode_set((app_menu_home_mode_t)7) == false,
                           "unavailable/invalid set rejected");
        failures += expect(s_write_attempts == 0, "invalid set does not write");
    } else if (strcmp(name, "missing_or_short") == 0) {
        s_exists = 0;
        app_menu_home_mode_load();
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                           "missing file falls back");
        failures += expect(s_reads == 1 && s_write_attempts == 0,
                           "missing file no write");
    } else if (strcmp(name, "short_record") == 0) {
        make_record(rec, 1u);
        memcpy(s_file, rec, 6u); s_file_len = 5; s_exists = 1;
        app_menu_home_mode_load();
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                           "short file falls back");
        failures += expect(s_write_attempts == 0, "short file no write");
    } else if (strcmp(name, "write_failure") == 0) {
        s_fail_write = 1;
        failures += expect(app_menu_home_mode_set(APP_MENU_HOME_MODE_MAP),
                           "set accepted even if save fails");
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP,
                           "RAM keeps new mode after save failure");
        failures += expect(s_write_attempts == 1 && s_writes == 0,
                           "one failed save attempt, no retry");
    } else if (strcmp(name, "read_failure") == 0) {
        s_fail_read = 1; s_exists = 1;
        app_menu_home_mode_load();
        failures += expect(app_menu_home_mode_get() == APP_MENU_HOME_MODE_ONECELL,
                           "read error falls back");
        failures += expect(s_reads == 1 && s_write_attempts == 0,
                           "read error no write");
    } else {
        fprintf(stderr, "unknown scenario: %s\n", name);
        return 2;
    }
    if (failures == 0) printf("PASS %s\n", name);
    return failures ? 1 : 0;
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: %s <scenario>\n", argv[0]);
        return 2;
    }
    return run_scenario(argv[1]);
}
