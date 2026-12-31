/*
 * pomodoro_store.c - see pomodoro_store.h.
 *
 * Two functions and no policy: the record format, the CRC and the "never come
 * back RUNNING" rule are all in the core, so this file cannot get them wrong.
 * When POMODORO_PERSIST is 0 the whole NVM path compiles out (the two
 * functions stay, as no-ops, so the page links either way).
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#include "pomodoro_store.h"

#if POMODORO_PERSIST

#include <stddef.h>

#include "liot_log.h"
#include "liot_nv.h"

#define POMODORO_STORE_LOG_PREFIX  "[pomodoro]"

bool pomodoro_store_load(pomodoro_state_t *state)
{
    uint8_t record[POMODORO_RECORD_BYTES];
    int got;

    if (state == 0) {
        return false;
    }

    got = liot_nvm_fread(POMODORO_STORE_FILE, record, sizeof(record), 1u);
    if (got != (int)sizeof(record)) {
        /* No record yet, or a short one. Both mean "start from defaults"; a
         * page that fails to boot because of a missing file would be absurd. */
        liot_trace("%s store empty got=%d\n", POMODORO_STORE_LOG_PREFIX, got);
        return false;
    }
    if (!pomodoro_record_unpack(state, record, sizeof(record))) {
        liot_trace("%s store rejected bytes=%u\n", POMODORO_STORE_LOG_PREFIX,
                   (unsigned int)sizeof(record));
        return false;
    }

    /* Four dynamic arguments is the liot_trace ceiling: prefix, phase, run,
     * remaining seconds. */
    liot_trace("%s restored phase=%s run=%s rem=%u\n", POMODORO_STORE_LOG_PREFIX,
               pomodoro_phase_label(state->phase),
               pomodoro_run_label(state->run),
               (unsigned int)(state->remain_ms / POMODORO_MS_TO_SEC));
    return true;
}

void pomodoro_store_save(const pomodoro_state_t *state, uint32_t now_ms)
{
    uint8_t record[POMODORO_RECORD_BYTES];
    unsigned int len;
    int wrote;

    if (state == 0) {
        return;
    }

    len = pomodoro_record_pack(state, now_ms, record, sizeof(record));
    if (len == 0u) {
        return;
    }

    wrote = liot_nvm_fwrite(POMODORO_STORE_FILE, record, (size_t)len, 1u);
    if (wrote != (int)len) {
        /* Logged, not fatal: the timer in RAM keeps running, and the next save
         * point gets another chance. */
        liot_trace("%s store write failed wrote=%d\n", POMODORO_STORE_LOG_PREFIX,
                   wrote);
    }
}

#else /* POMODORO_PERSIST */

bool pomodoro_store_load(pomodoro_state_t *state)
{
    (void)state;
    return false;
}

void pomodoro_store_save(const pomodoro_state_t *state, uint32_t now_ms)
{
    (void)state;
    (void)now_ms;
}

#endif /* POMODORO_PERSIST */
