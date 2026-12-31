/**
 * @file record_card_ui_model.c
 * @brief Pure UI mapping and two-step delete guard.
 */
#include "record_card_ui_model.h"

#include <stddef.h>

static const char *rc_status_text(record_card_state_t state, bool has_data)
{
    switch (state) {
    case RC_STATE_INIT:       return "Preparing";
    case RC_STATE_IDLE:       return has_data ? "Ready" : "Empty";
    case RC_STATE_RECORDING:  return "Recording";
    case RC_STATE_FINALIZING: return "Saving";
    case RC_STATE_PLAYING:    return "Playing";
    case RC_STATE_ERROR:
    default:                  return "Error";
    }
}

static const char *rc_hint_text(const record_card_status_t *status)
{
    switch (status->state) {
    case RC_STATE_INIT:       return "Starting audio";
    case RC_STATE_IDLE:       return status->has_data ? "Play last or record"
                                                      : "Tap to record";
    case RC_STATE_RECORDING:  return "Tap stop to save";
    case RC_STATE_FINALIZING: return "Saving to card";
    case RC_STATE_PLAYING:    return "Tap stop to end";
    case RC_STATE_ERROR:
    default: {
        const char *error = record_card_ui_error_text(status->last_error);
        return (error[0] != '\0') ? error : "Error";
    }
    }
}

static const char *rc_main_text(record_card_state_t state)
{
    switch (state) {
    case RC_STATE_INIT:       return "Wait";
    case RC_STATE_IDLE:       return "Record";
    case RC_STATE_RECORDING:
    case RC_STATE_PLAYING:    return "Stop";
    case RC_STATE_FINALIZING: return "Saving";
    case RC_STATE_ERROR:
    default:                  return "Retry";
    }
}

static uint16_t rc_progress_permille(uint32_t elapsed, uint32_t total)
{
    uint32_t value;

    if (total == 0u || elapsed == 0u) return 0u;
    if (elapsed >= total) return 1000u;
    value = (elapsed * 1000u) / total;
    return (value > 1000u) ? 1000u : (uint16_t)value;
}

static uint16_t rc_ring_permille(const record_card_status_t *status)
{
    switch (status->state) {
    case RC_STATE_RECORDING:
    case RC_STATE_FINALIZING:
        return rc_progress_permille(status->elapsed_ms, status->max_ms);
    case RC_STATE_PLAYING:
        return rc_progress_permille(status->elapsed_ms, status->total_ms);
    case RC_STATE_INIT:
    case RC_STATE_IDLE:
    case RC_STATE_ERROR:
    default:
        return 0u;
    }
}

static uint8_t rc_meter_lit(const record_card_status_t *status)
{
    uint32_t lit;

    if (status->state != RC_STATE_RECORDING) return 0u;
    lit = ((uint32_t)status->level * 10u + 50u) / 100u;
    return (lit > 10u) ? 10u : (uint8_t)lit;
}

void record_card_ui_view_from_status(const record_card_status_t *status,
                                     record_card_ui_view_t *view)
{
    if (status == NULL || view == NULL) return;

    view->mode_text = status->opus ? "OPUS 16K / 5M" : "PCM / 10S";
    view->status_text = rc_status_text(status->state, status->has_data);
    view->hint_text = rc_hint_text(status);
    view->main_text = rc_main_text(status->state);
    view->main_glyph = RC_UI_GLYPH_NONE;
    view->ring_permille = rc_ring_permille(status);
    view->meter_visible = (status->state == RC_STATE_RECORDING) ? 1u : 0u;
    view->meter_lit = rc_meter_lit(status);
    view->main_enabled = 1u;
    view->show_secondary = 0u;
    view->main_tone = RC_UI_TONE_ACCENT;
    view->state_tone = RC_UI_TONE_NORMAL;
    view->ring_tone = RC_UI_TONE_NORMAL;

    switch (status->state) {
    case RC_STATE_INIT:
        view->main_enabled = 0u;
        view->main_tone = RC_UI_TONE_NORMAL;
        break;
    case RC_STATE_IDLE:
        view->show_secondary = status->has_data ? 1u : 0u;
        view->main_tone = RC_UI_TONE_NORMAL;
        view->main_glyph = RC_UI_GLYPH_DOT;
        break;
    case RC_STATE_RECORDING:
        view->main_glyph = RC_UI_GLYPH_SQUARE;
        view->main_tone = RC_UI_TONE_ALERT;
        view->state_tone = RC_UI_TONE_ACCENT;
        view->ring_tone = RC_UI_TONE_ACCENT;
        break;
    case RC_STATE_FINALIZING:
        view->main_enabled = 0u;
        view->main_tone = RC_UI_TONE_NORMAL;
        view->state_tone = RC_UI_TONE_NORMAL;
        view->ring_tone = RC_UI_TONE_ACCENT;
        break;
    case RC_STATE_PLAYING:
        view->main_glyph = RC_UI_GLYPH_SQUARE;
        view->main_tone = RC_UI_TONE_ACCENT;
        view->state_tone = RC_UI_TONE_ACCENT;
        view->ring_tone = RC_UI_TONE_ALT;
        break;
    case RC_STATE_ERROR:
    default:
        view->main_tone = RC_UI_TONE_ALERT;
        view->state_tone = RC_UI_TONE_ALERT;
        view->ring_tone = RC_UI_TONE_ALERT;
        break;
    }
}

const char *record_card_ui_error_text(uint8_t error)
{
    switch (error) {
    case RC_ERR_NONE:       return "";
    case RC_ERR_AUDIO_BUSY: return "Mic busy";
    case RC_ERR_AUDIO_INIT: return "Mic not ready";
    case RC_ERR_ALLOC:      return "Out of memory";
    case RC_ERR_RECORD:     return "Record failed";
    case RC_ERR_ENCODE:     return "Encode failed";
    case RC_ERR_STORE:      return "Save failed";
    case RC_ERR_SPACE:      return "Low storage";
    case RC_ERR_FILE:       return "File damaged";
    case RC_ERR_PLAY:       return "Playback failed";
    case RC_ERR_CRC:        return "Checksum failed";
    case RC_ERR_EMPTY:      return "No recording";
    default:                return "Error";
    }
}

void record_card_ui_delete_guard_reset(record_card_ui_delete_guard_t *guard)
{
    if (guard == NULL) return;
    guard->armed = false;
    guard->armed_ms = 0u;
}

bool record_card_ui_delete_guard_active(record_card_ui_delete_guard_t *guard,
                                        uint32_t now_ms)
{
    if (guard == NULL || !guard->armed) return false;
    if ((int32_t)(now_ms - guard->armed_ms) >=
        (int32_t)RC_UI_DELETE_WINDOW_MS) {
        guard->armed = false;
        return false;
    }
    return true;
}

bool record_card_ui_delete_guard_click(record_card_ui_delete_guard_t *guard,
                                       uint32_t now_ms)
{
    if (guard == NULL) return false;
    if (record_card_ui_delete_guard_active(guard, now_ms)) {
        guard->armed = false;
        return true;
    }
    guard->armed = true;
    guard->armed_ms = now_ms;
    return false;
}

bool record_card_ui_delete_guard_cancel(record_card_ui_delete_guard_t *guard,
                                        uint32_t now_ms)
{
    if (!record_card_ui_delete_guard_active(guard, now_ms)) return false;
    guard->armed = false;
    return true;
}

bool record_card_ui_delete_guard_sync(record_card_ui_delete_guard_t *guard,
                                      uint32_t now_ms, bool allowed)
{
    if (guard == NULL) return false;
    if (!allowed) guard->armed = false;
    return record_card_ui_delete_guard_active(guard, now_ms);
}
