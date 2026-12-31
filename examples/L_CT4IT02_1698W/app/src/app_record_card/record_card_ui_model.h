/**
 * @file record_card_ui_model.h
 * @brief Pure view/interaction decisions for the record-card page.
 *
 * No LVGL, audio or filesystem calls live here. The UI renders the view and
 * the host tests exercise every state and the two-step delete guard.
 */
#ifndef RECORD_CARD_UI_MODEL_H
#define RECORD_CARD_UI_MODEL_H

#include <stdbool.h>
#include <stdint.h>

#include "record_card_service.h"

#ifdef __cplusplus
extern "C" {
#endif

#define RC_UI_DELETE_WINDOW_MS 2500u

typedef enum {
    RC_UI_TONE_NORMAL = 0,
    RC_UI_TONE_ACCENT,
    RC_UI_TONE_ALT,
    RC_UI_TONE_ALERT
} record_card_ui_tone_t;

typedef enum {
    RC_UI_GLYPH_NONE = 0,
    RC_UI_GLYPH_DOT,
    RC_UI_GLYPH_SQUARE
} record_card_ui_main_glyph_t;

typedef struct {
    const char *status_text;
    const char *hint_text;
    const char *main_text;
    const char *mode_text;
    uint16_t ring_permille;
    uint8_t meter_visible;
    uint8_t meter_lit;
    uint8_t main_enabled;
    uint8_t show_secondary;
    record_card_ui_main_glyph_t main_glyph;
    record_card_ui_tone_t main_tone;
    record_card_ui_tone_t state_tone;
    record_card_ui_tone_t ring_tone;
} record_card_ui_view_t;

/** Pure state -> labels, ring value and tones. */
void record_card_ui_view_from_status(const record_card_status_t *status,
                                     record_card_ui_view_t *view);

/** Short user-facing text for a service error code. */
const char *record_card_ui_error_text(uint8_t error);

typedef struct {
    bool armed;
    uint32_t armed_ms;
} record_card_ui_delete_guard_t;

void record_card_ui_delete_guard_reset(record_card_ui_delete_guard_t *guard);

/** True while the 2.5 s confirmation window is still open. */
bool record_card_ui_delete_guard_active(record_card_ui_delete_guard_t *guard,
                                        uint32_t now_ms);

/**
 * Interpret a DELETE tap. The first tap arms and returns false; a second tap
 * inside the window consumes the confirmation and returns true. The caller
 * cancels the guard when any other control/background is used.
 */
bool record_card_ui_delete_guard_click(record_card_ui_delete_guard_t *guard,
                                       uint32_t now_ms);

/** Cancel an active confirmation; true when a confirmation was pending. */
bool record_card_ui_delete_guard_cancel(record_card_ui_delete_guard_t *guard,
                                        uint32_t now_ms);

/**
 * Sync the guard with the service state. A non-IDLE/no-data state cancels
 * the pending confirmation; the return value says whether it is active.
 */
bool record_card_ui_delete_guard_sync(record_card_ui_delete_guard_t *guard,
                                      uint32_t now_ms, bool allowed);

#ifdef __cplusplus
}
#endif

#endif /* RECORD_CARD_UI_MODEL_H */
