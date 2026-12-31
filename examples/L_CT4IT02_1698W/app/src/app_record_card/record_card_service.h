/**
 * @file record_card_service.h
 * @brief Record card lifecycle, command queue and UI status seam.
 *
 * The LVGL page never calls the audio driver or the filesystem. It posts small
 * commands and reads this status snapshot; one worker owns the ES8375 path,
 * the PSRAM PCM buffer and the optional Opus file.
 */
#ifndef RECORD_CARD_SERVICE_H
#define RECORD_CARD_SERVICE_H

#include <stdbool.h>
#include <stdint.h>

#include "record_card_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    RC_ERR_NONE = 0,
    RC_ERR_AUDIO_BUSY,
    RC_ERR_AUDIO_INIT,
    RC_ERR_ALLOC,
    RC_ERR_RECORD,
    RC_ERR_ENCODE,
    RC_ERR_STORE,
    RC_ERR_SPACE,
    RC_ERR_FILE,
    RC_ERR_PLAY,
    RC_ERR_CRC,
    RC_ERR_EMPTY
} record_card_error_t;

typedef struct {
    record_card_state_t state;
    uint32_t elapsed_ms;
    uint32_t total_ms;
    uint32_t max_ms;
    uint32_t frames;
    int32_t free_bytes;
    bool has_data;
    bool opus;
    uint8_t last_error;
    uint8_t peak;
    uint8_t level;
} record_card_status_t;

/**
 * Claim the codec, start the worker on first use and ask it to initialize.
 * Returns false when another owner holds the codec; the caller must not show
 * the page in that case.
 */
bool record_card_service_enter(void);

/** Ask the worker to stop/finalize, release the codec and clean up. */
void record_card_service_leave(void);

void record_card_service_start(void);
void record_card_service_stop(void);
void record_card_service_replay(void);
void record_card_service_delete(void);

/** Retry initialization after an error; returns false when the codec is busy. */
bool record_card_service_retry(void);

void record_card_service_get_status(record_card_status_t *status);

#ifdef __cplusplus
}
#endif

#endif /* RECORD_CARD_SERVICE_H */
