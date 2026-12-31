/**
 * @file demo_button_pwrkey.h
 * @brief Runtime surface of the button demo: black box, injection, threshold
 *
 * @details
 * `demo_button_pwrkey_core.h` is the decision table and runs on the host. This header
 * is what the device side and the AT layer need on top of it:
 *
 *  - `demo_button_pwrkey_log_*`     read back the last judged events (the black box);
 *  - `demo_button_pwrkey_inject`    push a synthetic event into the same queue the
 *                            platform callback feeds, so injection and a real
 *                            press take the identical path;
 *  - `demo_button_pwrkey_longpress_*` move the long-press threshold at run time.
 *
 * Ownership: the ring is written by the demo thread (it is the only task that
 * judges events) and read by the AT task. Both sides bracket their access with
 * `liot_rtos_enter_critical()`; sections are a handful of instructions long and
 * never call into the platform.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-27
 * @version 1.0
 */

#ifndef DEMO_BUTTON_PWRKEY_H
#define DEMO_BUTTON_PWRKEY_H

#include "demo_button_pwrkey_core.h"

/**
 * @brief Queue one synthetic event, exactly like the platform callback does.
 *
 * Used by `AT+PWRKEY=<ev>` so a page wired to this demo can be driven by a command
 * instead of a finger. A real press and an injected event differ in one field
 * only: the record's `uptime_s` is sampled at judgement time for both.
 *
 * @param ev Event to feed.
 *
 * @return true when the event was queued; false when the demo thread has not
 *         created its queue yet (or the queue is full).
 */
bool demo_button_pwrkey_inject(demo_button_pwrkey_ev_t ev);

/**
 * @brief Number of entries readable through demo_button_pwrkey_log_peek.
 *
 * @return 0..DEMO_BUTTON_PWRKEY_RING_CAP.
 */
uint16_t demo_button_pwrkey_log_count(void);

/**
 * @brief Total judged events since the thread started (not capacity-limited).
 *
 * @return Monotonic counter.
 */
uint32_t demo_button_pwrkey_log_total(void);

/**
 * @brief Copy one entry by age.
 *
 * @param index 0 = oldest readable entry.
 * @param out   Destination; must not be NULL.
 *
 * @return true when the index was in range.
 */
bool demo_button_pwrkey_log_peek(uint16_t index, demo_button_pwrkey_rec_t *out);

/**
 * @brief Empty the black box without resetting its lifetime counter.
 */
void demo_button_pwrkey_log_clear(void);

/**
 * @brief Move the long-press threshold at run time.
 *
 * @param ms Threshold in milliseconds, 1..32767 (the base package keeps it in
 *           a signed 16-bit field; anything else is rejected, not clamped).
 *
 * @return 0 on success, -1 when the value was rejected or the platform refused.
 */
int demo_button_pwrkey_longpress_ms_set(uint32_t ms);

/**
 * @brief Current long-press threshold.
 *
 * @return Milliseconds; the compile-time default until changed.
 */
uint32_t demo_button_pwrkey_longpress_ms_get(void);

#endif /* DEMO_BUTTON_PWRKEY_H */
