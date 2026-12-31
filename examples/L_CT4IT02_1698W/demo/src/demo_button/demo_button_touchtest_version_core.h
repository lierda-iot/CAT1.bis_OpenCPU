/**
 * @file demo_button_touchtest_version_core.h
 * @brief Pure compare/format helpers for the Touch Test chip version log
 *
 * @details
 * No LVGL, platform or driver headers. The expected version is supplied by the
 * caller; this seam never hard-codes a second copy of bl_fw.h metadata and has
 * no I2C/flash side effects.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-20
 * @version 1.0
 */

#ifndef DEMO_BUTTON_TOUCHTEST_VERSION_CORE_H
#define DEMO_BUTTON_TOUCHTEST_VERSION_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DEMO_BUTTON_TOUCHTEST_VERSION_LINE_MAX (64u)

typedef struct {
    bool valid;
    bool builtin_valid;
    uint8_t fw_main;
    uint8_t fw_argu;
    uint8_t prj_id;
    uint8_t expected_main;
    uint8_t expected_argu;
    uint8_t expected_prj;
} demo_button_touchtest_version_t;

typedef enum {
    DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN = 0,
    DEMO_BUTTON_TOUCHTEST_FW_LATEST,
    DEMO_BUTTON_TOUCHTEST_FW_MISMATCH,
} demo_button_touchtest_fw_verdict_t;

static inline demo_button_touchtest_fw_verdict_t
demo_button_touchtest_fw_compare(const demo_button_touchtest_version_t *v)
{
    if ((v == NULL) || !v->valid || !v->builtin_valid) {
        return DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN;
    }
    if ((v->fw_main == v->expected_main) &&
        (v->fw_argu == v->expected_argu) &&
        (v->prj_id == v->expected_prj)) {
        return DEMO_BUTTON_TOUCHTEST_FW_LATEST;
    }
    return DEMO_BUTTON_TOUCHTEST_FW_MISMATCH;
}

static inline const char *demo_button_touchtest_fw_verdict_name(
    demo_button_touchtest_fw_verdict_t verdict)
{
    switch (verdict) {
    case DEMO_BUTTON_TOUCHTEST_FW_LATEST:
        return "yes";
    case DEMO_BUTTON_TOUCHTEST_FW_MISMATCH:
        return "no";
    default:
        return "unavailable";
    }
}

/* Format "tp fw_main=1 fw_argu=4 prj_id=1". Returns false when the input is
 * not valid or the output buffer cannot hold the whole line. */
static inline bool demo_button_touchtest_fmt_version(
    const demo_button_touchtest_version_t *v, char *out, size_t cap)
{
    int written;

    if ((v == NULL) || !v->valid || (out == NULL) || (cap == 0u)) {
        return false;
    }
    written = snprintf(out, cap, "tp fw_main=%u fw_argu=%u prj_id=%u",
                       (unsigned)v->fw_main,
                       (unsigned)v->fw_argu,
                       (unsigned)v->prj_id);
    return (written > 0) && ((size_t)written < cap);
}

/* Format the verdict line while keeping the expected tuple from the caller.
 * The actual tuple is already on the version line, so it is not repeated here. */
static inline bool demo_button_touchtest_fmt_latest(
    const demo_button_touchtest_version_t *v,
    demo_button_touchtest_fw_verdict_t verdict, char *out, size_t cap)
{
    int written;

    if ((v == NULL) || (out == NULL) || (cap == 0u)) {
        return false;
    }
    if (verdict == DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN) {
        written = snprintf(out, cap, "tp latest=unavailable expected=unknown");
    } else if (v->valid && v->builtin_valid) {
        written = snprintf(out, cap, "tp latest=%s expected=%u.%u/%u",
                           demo_button_touchtest_fw_verdict_name(verdict),
                           (unsigned)v->expected_main,
                           (unsigned)v->expected_argu,
                           (unsigned)v->expected_prj);
    } else {
        return false;
    }
    return (written > 0) && ((size_t)written < cap);
}

#ifdef __cplusplus
}
#endif

#endif /* DEMO_BUTTON_TOUCHTEST_VERSION_CORE_H */
