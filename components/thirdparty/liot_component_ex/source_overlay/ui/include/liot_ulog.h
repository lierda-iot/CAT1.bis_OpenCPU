#pragma once

#include <stdarg.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    LIOT_ULOG_LEVEL_ERROR = 0,
    LIOT_ULOG_LEVEL_WARN,
    LIOT_ULOG_LEVEL_INFO,
    LIOT_ULOG_LEVEL_DEBUG,
    LIOT_ULOG_LEVEL_VERBOSE,
} liot_ulog_level_t;

#if defined(__GNUC__) || defined(__clang__)
#define LIOT_ULOG_PRINTF_LIKE(fmt_index, first_arg) __attribute__((format(printf, fmt_index, first_arg)))
#else
#define LIOT_ULOG_PRINTF_LIKE(fmt_index, first_arg)
#endif

void liot_ulog_vwrite(liot_ulog_level_t level, const char* tag, const char* fmt, va_list args);
void liot_ulog_write(liot_ulog_level_t level, const char* tag, const char* fmt, ...) LIOT_ULOG_PRINTF_LIKE(3, 4);

/*
 * Runtime verbosity control (lightweight, non-ESP ports only).
 *
 * This is the dynamically adjustable log level requested for EC718, where the
 * platform otherwise offers only compile-time control. The runtime level is a
 * single integer and carries no heap allocation or locking on the read path.
 *
 * Semantics (see the LIOT_ULOG_FILTERED gate below):
 *   - ERROR and WARN are never suppressed by the runtime level.
 *   - INFO/DEBUG/VERBOSE print only when their level is within BOTH the
 *     compile-time ceiling (LIOT_ULOG_LOCAL_LEVEL) AND the runtime level.
 *   - The compile-time ceiling is a HARD upper bound: liot_ulog_set_level()
 *     clamps the stored value to LIOT_ULOG_LOCAL_LEVEL, so a build compiled
 *     "quiet" can never be made verbose at runtime. The runtime level can only
 *     tighten output below the ceiling, never above it.
 *
 * The runtime level starts at the compile-time ceiling, so before any call to
 * liot_ulog_set_level() the behaviour is byte-for-byte identical to builds
 * without this API. Values passed to liot_ulog_set_level() are clamped into
 * [LIOT_ULOG_LEVEL_ERROR, LIOT_ULOG_LOCAL_LEVEL].
 *
 * On ESP_PLATFORM the macros map straight to ESP_LOGx and use esp_log_level_set
 * instead; these functions still link but do not affect the ESP log path.
 */
void liot_ulog_set_level(liot_ulog_level_t level);
liot_ulog_level_t liot_ulog_get_level(void);

/*
 * Optional one-time initialisation. Creates the active port's output mutex so
 * that the first concurrent log calls do not race on lazy creation. Call it
 * once during single-threaded startup; it is idempotent and never required for
 * correctness of a single-threaded or already-warmed logger. No-op on the ESP
 * port (ESP-IDF owns its own log lock).
 */
void liot_ulog_init(void);

#ifdef __cplusplus
}
#endif

#if defined(ESP_PLATFORM)
#include "esp_log.h"

#ifndef LIOT_ULOGE
#define LIOT_ULOGE ESP_LOGE
#define LIOT_ULOGW ESP_LOGW
#define LIOT_ULOGI ESP_LOGI
#define LIOT_ULOGD ESP_LOGD
#define LIOT_ULOGV ESP_LOGV
#endif
#else
/* Whole-layer silence for release images.  1 turns every level, including
 * ERROR/WARN, into a compile-time no-op.  Keep the macros well-formed and keep
 * -Wformat checking: `if (0) { ... }` is the same pattern the Mongoose header
 * uses for MG_ENABLE_LOG=0, so the format string is still validated while the
 * arguments are never evaluated and no call is emitted. */
#ifndef LIOT_ULOG_DISABLE_OUTPUT
#if defined(CONFIG_LIOT_UI_WATCH_SERIAL_LOG_SILENCE)
#define LIOT_ULOG_DISABLE_OUTPUT CONFIG_LIOT_UI_WATCH_SERIAL_LOG_SILENCE
#else
#define LIOT_ULOG_DISABLE_OUTPUT 0
#endif
#endif
#if LIOT_ULOG_DISABLE_OUTPUT
#define LIOT_ULOG_FILTERED(level, tag, fmt, ...) do { \
    if (0) { \
        liot_ulog_write(level, tag, fmt, ##__VA_ARGS__); \
    } \
} while (0)
#ifndef LIOT_ULOGE
#define LIOT_ULOGE(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_ERROR, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGW(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_WARN, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGI(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_INFO, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGD(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_DEBUG, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGV(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_VERBOSE, tag, fmt, ##__VA_ARGS__)
#endif
#else
#ifndef LIOT_ULOG_MAX_LEVEL
/* Preserve existing output unless the consuming application opts in. */
#define LIOT_ULOG_MAX_LEVEL 4
#endif
#ifndef LIOT_ULOG_LOCAL_LEVEL
#define LIOT_ULOG_LOCAL_LEVEL LIOT_ULOG_MAX_LEVEL
#endif
/* Keep format checking, but skip argument evaluation and port locking for
 * disabled messages. Error/warning output cannot be disabled by this filter.
 *
 * Gate order (all evaluated at the call site, short-circuited left to right):
 *   1. ERROR/WARN always pass.
 *   2. Otherwise the message passes only when its level is within BOTH the
 *      compile-time ceiling LIOT_ULOG_LOCAL_LEVEL AND the runtime level. The
 *      compile-time ceiling is the hard upper bound: liot_ulog_set_level() is
 *      clamped to it (see liot_ulog.c), so raising the runtime level can never
 *      re-enable a level the build chose to suppress. The runtime level starts
 *      at the compile-time ceiling, so until a caller lowers it the gate is
 *      identical to the previous compile-time-only behaviour (no regression). */
#define LIOT_ULOG_FILTERED(level, tag, fmt, ...) do { \
    if ((level) <= LIOT_ULOG_LEVEL_WARN \
        || ((level) <= LIOT_ULOG_LOCAL_LEVEL && (level) <= liot_ulog_get_level())) { \
        liot_ulog_write(level, tag, fmt, ##__VA_ARGS__); \
    } \
} while (0)
#ifndef LIOT_ULOGE
#define LIOT_ULOGE(tag, fmt, ...) liot_ulog_write(LIOT_ULOG_LEVEL_ERROR, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGW(tag, fmt, ...) liot_ulog_write(LIOT_ULOG_LEVEL_WARN, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGI(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_INFO, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGD(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_DEBUG, tag, fmt, ##__VA_ARGS__)
#define LIOT_ULOGV(tag, fmt, ...) LIOT_ULOG_FILTERED(LIOT_ULOG_LEVEL_VERBOSE, tag, fmt, ##__VA_ARGS__)
#endif
#endif /* LIOT_ULOG_DISABLE_OUTPUT */

#if !defined(ESP_PLATFORM) && !defined(ESP_LOGE)
#define ESP_LOGE(tag, fmt, ...) LIOT_ULOGE(tag, fmt, ##__VA_ARGS__)
#endif

#if !defined(ESP_PLATFORM) && !defined(ESP_LOGW)
#define ESP_LOGW(tag, fmt, ...) LIOT_ULOGW(tag, fmt, ##__VA_ARGS__)
#endif

#if !defined(ESP_PLATFORM) && !defined(ESP_LOGI)
#define ESP_LOGI(tag, fmt, ...) LIOT_ULOGI(tag, fmt, ##__VA_ARGS__)
#endif

#if !defined(ESP_PLATFORM) && !defined(ESP_LOGD)
#define ESP_LOGD(tag, fmt, ...) LIOT_ULOGD(tag, fmt, ##__VA_ARGS__)
#endif

#if !defined(ESP_PLATFORM) && !defined(ESP_LOGV)
#define ESP_LOGV(tag, fmt, ...) LIOT_ULOGV(tag, fmt, ##__VA_ARGS__)
#endif
#endif
