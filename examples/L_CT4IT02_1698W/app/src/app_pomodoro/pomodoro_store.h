/*
 * pomodoro_store.h - the one place the Pomodoro page touches NVM.
 *
 * The record itself (16 bytes, layout and CRC) lives in the core, because that
 * is the part a host test can prove. This module only moves those bytes to and
 * from the named customer NVM file, so a corrupt or half-written record costs
 * one default timer instead of one broken boot.
 *
 * The named file is deliberate: the reserved NVRAM partition (2 KB, offsets
 * 0..2047) already has owners (the NVRAM demo pages, both limited to 0..512),
 * and writing a whole partition hard-resets the module. A named file has no
 * offset to own, which is the same reason the quiz app keeps its record in
 * "quiz.cfg" (app_quiz/quiz_ui.c:21-24).
 *
 * Default is off: a timer that silently remembers across power cycles is a
 * product decision, and the switch keeps it reversible in one build flag.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#ifndef POMODORO_STORE_H
#define POMODORO_STORE_H

#include <stdbool.h>
#include <stdint.h>

#include "pomodoro_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Build-time switch, defined by the project Makefile as 0 or 1. The default is
 * 0 so a page built without any switch keeps the v1 behaviour: reboot starts a
 * fresh 25:00. */
#ifndef POMODORO_PERSIST
#define POMODORO_PERSIST           (0)
#endif

#define POMODORO_STORE_FILE        "pomodoro.cfg"

/* Load a previously saved state into `state`.
 *
 * Returns true only when a complete, CRC-valid record was applied. false means
 * "keep whatever the caller initialised" - no record, a foreign record, a torn
 * write and a disabled switch all look the same to the caller on purpose. */
bool pomodoro_store_load(pomodoro_state_t *state);

/* Save `state`. `now_ms` is required because a running phase keeps its
 * remaining time in the deadline; the record stores PAUSED for that case.
 * A failed write is logged and never blocks the timer: losing the restoration
 * point is annoying, losing the running interval is not acceptable. */
void pomodoro_store_save(const pomodoro_state_t *state,
                              uint32_t now_ms);

#ifdef __cplusplus
}
#endif

#endif /* POMODORO_STORE_H */
