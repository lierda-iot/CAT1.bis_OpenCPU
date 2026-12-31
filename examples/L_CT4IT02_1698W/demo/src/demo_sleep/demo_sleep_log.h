/**
 * @file demo_sleep_log.h
 * @brief Log prefix and trace macro shared by every demo_sleep translation unit.
 *
 * The prefix lives in one header instead of being copied into each .c so that
 * `grep "[demo-sleep]"` keeps matching every line of this demo, and so the AT
 * smoke spec can ignore exactly these lines (see specs/sleep_smoke.json).
 *
 * Log rule, checked by the L0 case `l0_sleep_log_budget`: at most four dynamic
 * arguments per line and a trailing "\r\n" on the format string.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-09
 * @version 1.1
 */

#ifndef DEMO_SLEEP_LOG_H
#define DEMO_SLEEP_LOG_H

#include "liot_log.h"

/** Log prefix: every line of this demo carries it, so `grep "[demo-sleep]"` works on boot logs */
#define DEMO_SLEEP_LOG_PREFIX "[demo-sleep]"

#define DEMO_SLEEP_TRACE(fmt, ...) \
    liot_trace(DEMO_SLEEP_LOG_PREFIX " " fmt, ##__VA_ARGS__)

#endif /* DEMO_SLEEP_LOG_H */
