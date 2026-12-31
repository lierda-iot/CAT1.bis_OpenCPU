/*
 * quiz_core.h - pure logic seam for the "one question a day" page.
 *
 * The page only proves that something is drawn; everything that can be decided
 * without a panel lives here: which card is current, what a tap means, how a
 * right or wrong answer moves the streak, and how the progress survives a
 * reboot. No LVGL, no SDK, no clock and no persistence calls: the caller hands
 * in events and, when it wants to, a serialized record.
 *
 * Product decisions encoded here, each with its reason:
 *
 *   - One tap answers. This board has no up/down keys, so the touch row a
 *     finger lands on *is* the choice. The key path keeps a two-step model
 *     (short press cycles, long press confirms) so the page still works
 *     without touch.
 *   - A wrong answer does not end the run and a right answer does not skip the
 *     explanation. The reveal stays until the player asks for the next card,
 *     because the one-line "aha" is the point of the play.
 *   - The bank loops. After the last card the next one returns to card 0 and
 *     the totals keep growing, so a long session never runs out of cards.
 *   - Accuracy is permille, not percent: 1/3 is 333, not a rounded 33 that
 *     hides which side of a third the player is on.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#ifndef QUIZ_CORE_H
#define QUIZ_CORE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define QUIZ_COUNT             (10u)
#define QUIZ_OPTIONS           (3u)
#define QUIZ_SERIAL_BYTES      (22u)

/* One card: the question, three options, the index of the right one and the
 * one-line explanation shown after the answer. Strings are static and UTF-8;
 * the page's own font covers the Chinese and the Montserrat fallback covers the
 * ASCII punctuation. */
typedef struct {
    const char *question;
    const char *options[QUIZ_OPTIONS];
    uint8_t answer;                 /* 0..2 */
    const char *explain;
} quiz_card_t;

typedef struct {
    uint16_t index;                 /* 0..QUIZ_COUNT-1 */
    uint8_t selected;               /* 0..2, the highlighted option */
    uint8_t revealed;               /* 0 = asking, 1 = answer shown */
    uint8_t last_ok;                /* result of the last reveal, 0/1 */
    uint16_t streak;                /* consecutive right answers */
    uint16_t best;                  /* best streak this device has seen */
    uint32_t answered;              /* cards answered since the first boot */
    uint32_t correct;               /* of those, how many were right */
} quiz_state_t;

/* First card, option 0, no history. Safe on NULL. */
void quiz_init(quiz_state_t *state);

/* The current card; never NULL for a state produced by this module. */
const quiz_card_t *quiz_card(const quiz_state_t *state);

/* Move the highlight to the next option (2 -> 0). Ignored once revealed:
 * changing the highlight after the answer is shown would imply the answer can
 * still be edited. Returns true when the selection moved. */
bool quiz_select_next(quiz_state_t *state);

/* Highlight a specific option (0..2). Out of range returns false and changes
 * nothing. Also ignored once revealed. */
bool quiz_select(quiz_state_t *state, unsigned option);

/* Reveal the current card and fold the result into the totals. Calling it a
 * second time on the same card is a no-op (returns false): the score must not
 * count one card twice. */
bool quiz_confirm(quiz_state_t *state);

/* Leave the revealed card for the next one, wrapping to 0 after the last.
 * Refused while the card is still asking, so a stray tap cannot skip a
 * question the player never answered. */
bool quiz_next(quiz_state_t *state);

/* correct / answered in permille (0..1000). 0 when nothing was answered. */
unsigned quiz_accuracy_permille(const quiz_state_t *state);

/* "3/10" into buf. Returns the character count, or 0 for a NULL/short buffer.
 * The page builds its own label around this so the wording stays in one file. */
unsigned quiz_progress_text(char *buf, unsigned size,
                                 const quiz_state_t *state);

/* Serialize to exactly QUIZ_SERIAL_BYTES little-endian bytes with a
 * trailing CRC16/CCITT. Returns the byte count written, or 0 when the buffer is
 * too small. */
unsigned quiz_serialize(const quiz_state_t *state, uint8_t *buf,
                             unsigned cap);

/* Parse a record produced by quiz_serialize(). A short buffer, a bad
 * magic/version/CRC or any out-of-range field leaves the state untouched and
 * returns false; the caller then starts from quiz_init(). */
bool quiz_deserialize(quiz_state_t *state, const uint8_t *buf,
                           unsigned len);

#ifdef __cplusplus
}
#endif

#endif /* QUIZ_CORE_H */
