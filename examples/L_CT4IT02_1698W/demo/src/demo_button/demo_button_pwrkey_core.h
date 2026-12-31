/**
 * @file demo_button_pwrkey_core.h
 * @brief Pure button state machine for demo_button (header-only, host-testable)
 *
 * @details
 * This file turns the base package's power-key event stream into two actions:
 * a short press (released before the long-press threshold) and a long press
 * (held until the threshold). It contains no liot_* call, no timer and no log,
 * so the whole decision table runs on the host in microseconds (test/).
 *
 * Firmware-side facts this design relies on (measured on
 * components/basePkg/F9D_A/ap_lierda_app.elf, 2026-11-23):
 *
 *  1. The event order is fixed: PRESS -> [LONGPRESS -> REPEAT every 500 ms] ->
 *     RELEASE. RELEASE always arrives last, even after a long press, so a
 *     short press is simply "PRESS without a preceding LONGPRESS in this
 *     cycle" and no timer is needed here.
 *  2. REPEAT carries no information the caller needs, so it is dropped here
 *     as well as in the glue layer.
 *  3. Events can be stray (a queued RELEASE arriving after the cycle already
 *     ended). Every event that does not fit the table returns NONE and leaves
 *     the machine usable, because a spurious power-off is far worse than a
 *     missed edge.
 *
 * boot_hold exists for one case: a unit that was switched on by holding the
 * key. The user keeps the key down well past the threshold while the firmware
 * boots, so the first complete press cycle is not a gesture at all. The glue
 * samples the key level once at registration time and passes it in here; the
 * machine then ignores that cycle entirely and arms on its RELEASE.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#ifndef DEMO_BUTTON_PWRKEY_CORE_H
#define DEMO_BUTTON_PWRKEY_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* =========================================================================
 * Event and action types
 * ========================================================================= */

/**
 * @brief Key events the glue layer feeds in.
 *
 * The values mirror liot_pwrkey_statusmode_e one to one so the glue can pass
 * the platform value through without a lookup table. demo_button_pwrkey.c asserts the
 * mapping at compile time.
 */
typedef enum
{
    DEMO_BUTTON_PWRKEY_EV_RELEASE = 0,   /**< Key released */
    DEMO_BUTTON_PWRKEY_EV_PRESS = 1,     /**< Key pressed */
    DEMO_BUTTON_PWRKEY_EV_LONGPRESS = 2, /**< Held longer than the threshold */
    DEMO_BUTTON_PWRKEY_EV_REPEAT = 3,    /**< Still held after LONGPRESS */
} demo_button_pwrkey_ev_t;

/**
 * @brief What one event made happen.
 *
 * At most one action per event; a press cycle never produces both.
 */
typedef enum
{
    DEMO_BUTTON_PWRKEY_ACT_NONE = 0,  /**< Nothing to do */
    DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, /**< Key was released before the threshold */
    DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS,  /**< Threshold reached */
} demo_button_pwrkey_act_t;

/**
 * @brief Press-cycle state.
 */
typedef enum
{
    DEMO_BUTTON_PWRKEY_ST_IDLE = 0,  /**< Waiting for the next PRESS */
    DEMO_BUTTON_PWRKEY_ST_PRESSED,   /**< PRESS seen, no LONGPRESS yet */
    DEMO_BUTTON_PWRKEY_ST_LONG_FIRED /**< LONGPRESS reported, waiting for RELEASE */
} demo_button_pwrkey_state_t;

/**
 * @brief State machine instance.
 */
typedef struct
{
    demo_button_pwrkey_state_t state; /**< Current press cycle */
    bool boot_hold;            /**< Ignore this cycle: the key came up pressed */
} demo_button_pwrkey_sm_t;

/* =========================================================================
 * State machine
 * ========================================================================= */

/**
 * @brief Reset the machine and arm (or hold) the first cycle.
 *
 * @param sm                 Machine to initialise; NULL is ignored.
 * @param pressed_at_register True when the key was already down when the
 *                            callback was registered, i.e. the unit was
 *                            switched on by holding it.
 */
static inline void demo_button_pwrkey_sm_init(demo_button_pwrkey_sm_t *sm, bool pressed_at_register)
{
    if (sm == NULL)
    {
        return;
    }

    sm->state = DEMO_BUTTON_PWRKEY_ST_IDLE;
    sm->boot_hold = pressed_at_register;
}

/**
 * @brief Feed one platform event and get back the action it implies.
 *
 * @param sm Machine; NULL returns NONE.
 * @param ev Platform event, see demo_button_pwrkey_ev_t.
 *
 * @return DEMO_BUTTON_PWRKEY_ACT_NONE / SHORT_PRESS / LONG_PRESS.
 */
static inline demo_button_pwrkey_act_t demo_button_pwrkey_sm_feed(demo_button_pwrkey_sm_t *sm, demo_button_pwrkey_ev_t ev)
{
    if (sm == NULL)
    {
        return DEMO_BUTTON_PWRKEY_ACT_NONE;
    }

    /* Boot-hold cycle: swallow everything until the key finally comes up. */
    if (sm->boot_hold)
    {
        if (ev == DEMO_BUTTON_PWRKEY_EV_RELEASE)
        {
            sm->boot_hold = false;
            sm->state = DEMO_BUTTON_PWRKEY_ST_IDLE;
        }
        return DEMO_BUTTON_PWRKEY_ACT_NONE;
    }

    switch (ev)
    {
        case DEMO_BUTTON_PWRKEY_EV_PRESS:
            sm->state = DEMO_BUTTON_PWRKEY_ST_PRESSED;
            return DEMO_BUTTON_PWRKEY_ACT_NONE;

        case DEMO_BUTTON_PWRKEY_EV_RELEASE:
            if (sm->state == DEMO_BUTTON_PWRKEY_ST_PRESSED)
            {
                sm->state = DEMO_BUTTON_PWRKEY_ST_IDLE;
                return DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS;
            }
            /* Stray RELEASE, or the end of a long press: nothing to report. */
            sm->state = DEMO_BUTTON_PWRKEY_ST_IDLE;
            return DEMO_BUTTON_PWRKEY_ACT_NONE;

        case DEMO_BUTTON_PWRKEY_EV_LONGPRESS:
            if (sm->state == DEMO_BUTTON_PWRKEY_ST_PRESSED)
            {
                sm->state = DEMO_BUTTON_PWRKEY_ST_LONG_FIRED;
                return DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS;
            }
            /* LONGPRESS without PRESS cannot happen on this platform; drop it
             * rather than assuming a press. */
            return DEMO_BUTTON_PWRKEY_ACT_NONE;

        case DEMO_BUTTON_PWRKEY_EV_REPEAT:
        default:
            return DEMO_BUTTON_PWRKEY_ACT_NONE;
    }
}

/* =========================================================================
 * Event black box
 *
 * Why a ring and not a log line: the interesting question after a miss is
 * "what did the key actually send, and what did we judge it to be", and by
 * the time someone asks it the event is gone. A fixed ring of the last N
 * judged events answers it in one AT dump, at a cost of 32 * 6 bytes of
 * static storage and no allocation.
 *
 * The same shape as the reference lesson it comes from (record the raw event,
 * the decision and the time, then read it back after the fact); the fields
 * here are the ones this board actually has - one key, four events, two
 * decisions - not the ESP32 board's ADC window values.
 * ========================================================================= */

/** Ring capacity. Two full press cycles are 6 events; 32 leaves room for a
 *  burst of stray edges while keeping the dump one screen long. */
#define DEMO_BUTTON_PWRKEY_RING_CAP 32u

/** One judged event, 8 bytes so the whole ring is 256 bytes.
 *
 *  `uptime_ms` is full 32-bit on purpose. A 16-bit field looked harmless
 *  until the bench: liot_rtos_get_running_time() advances 1000 per second
 *  on this base package (measured 2026-11-27, see docs), so a 16-bit
 *  field wrapped every 65.5 s and the dump read like noise.
 */
typedef struct
{
    uint32_t uptime_ms; /**< Platform uptime counter, milliseconds */
    uint16_t seq;       /**< Monotonic index since boot, wraps at 65536 */
    uint8_t ev;         /**< demo_button_pwrkey_ev_t as received */
    uint8_t act;        /**< demo_button_pwrkey_act_t the table returned */
} demo_button_pwrkey_rec_t;

/** Fixed ring; `head` is the next write slot, `total` never wraps to 0 by
 *  itself so "how many events since boot" survives a full ring. */
typedef struct
{
    demo_button_pwrkey_rec_t rec[DEMO_BUTTON_PWRKEY_RING_CAP];
    uint16_t head;  /**< Next write index */
    uint16_t count; /**< Valid entries, 0..DEMO_BUTTON_PWRKEY_RING_CAP */
    uint32_t total; /**< Events recorded since reset */
} demo_button_pwrkey_ring_t;

/**
 * @brief Reset a ring to empty.
 *
 * @param ring Ring; NULL is ignored.
 */
static inline void demo_button_pwrkey_ring_init(demo_button_pwrkey_ring_t *ring)
{
    uint16_t i;

    if (ring == NULL)
    {
        return;
    }

    for (i = 0u; i < (uint16_t)DEMO_BUTTON_PWRKEY_RING_CAP; ++i)
    {
        ring->rec[i].seq = 0u;
        ring->rec[i].uptime_ms = 0u;
        ring->rec[i].ev = 0u;
        ring->rec[i].act = 0u;
    }
    ring->head = 0u;
    ring->count = 0u;
    ring->total = 0u;
}

/**
 * @brief Record one judged event, overwriting the oldest when full.
 *
 * @param ring      Ring; NULL is ignored.
 * @param ev        Event as received.
 * @param act       Action the table returned.
 * @param uptime_ms Platform uptime counter in milliseconds; 0 is valid.
 */
static inline void demo_button_pwrkey_ring_record(demo_button_pwrkey_ring_t *ring,
                                           demo_button_pwrkey_ev_t ev,
                                           demo_button_pwrkey_act_t act,
                                           uint32_t uptime_ms)
{
    demo_button_pwrkey_rec_t *slot;

    if (ring == NULL)
    {
        return;
    }

    slot = &ring->rec[ring->head];
    slot->seq = (uint16_t)(ring->total & 0xFFFFu);
    slot->uptime_ms = uptime_ms;
    slot->ev = (uint8_t)ev;
    slot->act = (uint8_t)act;

    ring->head = (uint16_t)((ring->head + 1u) % (uint16_t)DEMO_BUTTON_PWRKEY_RING_CAP);
    if (ring->count < (uint16_t)DEMO_BUTTON_PWRKEY_RING_CAP)
    {
        ring->count++;
    }
    ring->total++;
}

/**
 * @brief Number of entries currently readable.
 *
 * @param ring Ring; NULL returns 0.
 *
 * @return Count in 0..DEMO_BUTTON_PWRKEY_RING_CAP.
 */
static inline uint16_t demo_button_pwrkey_ring_count(const demo_button_pwrkey_ring_t *ring)
{
    return (ring == NULL) ? 0u : ring->count;
}

/**
 * @brief Total events recorded since reset (not limited by capacity).
 *
 * @param ring Ring; NULL returns 0.
 *
 * @return Monotonic counter.
 */
static inline uint32_t demo_button_pwrkey_ring_total(const demo_button_pwrkey_ring_t *ring)
{
    return (ring == NULL) ? 0u : ring->total;
}

/**
 * @brief Read one entry by age.
 *
 * @param ring  Ring; NULL returns false.
 * @param index 0 is the oldest readable entry, count-1 the newest.
 * @param out   Destination; NULL returns false.
 *
 * @return true when the index was in range and `out` was filled.
 */
static inline bool demo_button_pwrkey_ring_peek(const demo_button_pwrkey_ring_t *ring,
                                         uint16_t index,
                                         demo_button_pwrkey_rec_t *out)
{
    uint16_t start;

    if ((ring == NULL) || (out == NULL) || (index >= ring->count))
    {
        return false;
    }

    start = (uint16_t)((ring->head + (uint16_t)DEMO_BUTTON_PWRKEY_RING_CAP - ring->count)
                       % (uint16_t)DEMO_BUTTON_PWRKEY_RING_CAP);
    *out = ring->rec[(start + index) % (uint16_t)DEMO_BUTTON_PWRKEY_RING_CAP];
    return true;
}

/**
 * @brief Empty the ring without touching its lifetime counter.
 *
 * @param ring Ring; NULL is ignored.
 */
static inline void demo_button_pwrkey_ring_clear(demo_button_pwrkey_ring_t *ring)
{
    if (ring == NULL)
    {
        return;
    }

    ring->head = 0u;
    ring->count = 0u;
}

/**
 * @brief Stable name for an event, for the AT dump.
 *
 * @param ev Event value.
 *
 * @return Lowercase name, never NULL.
 */
static inline const char *demo_button_pwrkey_ev_name(uint8_t ev)
{
    switch (ev)
    {
        case (uint8_t)DEMO_BUTTON_PWRKEY_EV_RELEASE:
            return "release";
        case (uint8_t)DEMO_BUTTON_PWRKEY_EV_PRESS:
            return "press";
        case (uint8_t)DEMO_BUTTON_PWRKEY_EV_LONGPRESS:
            return "long";
        case (uint8_t)DEMO_BUTTON_PWRKEY_EV_REPEAT:
            return "repeat";
        default:
            return "?";
    }
}

/**
 * @brief Stable name for an action, for the AT dump.
 *
 * @param act Action value.
 *
 * @return Lowercase name, never NULL.
 */
static inline const char *demo_button_pwrkey_act_name(uint8_t act)
{
    switch (act)
    {
        case (uint8_t)DEMO_BUTTON_PWRKEY_ACT_NONE:
            return "none";
        case (uint8_t)DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS:
            return "short";
        case (uint8_t)DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS:
            return "long";
        default:
            return "?";
    }
}

/**
 * @brief Parse an event name for injection.
 *
 * Accepts the driver spelling (`press`, `release`, `long`, `repeat`) and the
 * AT-friendly `longpress` alias.
 *
 * @param text NUL-terminated name; NULL returns false.
 * @param out  Receives the event; NULL returns false.
 *
 * @return true when the name was recognised.
 */
static inline bool demo_button_pwrkey_ev_parse(const char *text, demo_button_pwrkey_ev_t *out)
{
    if ((text == NULL) || (out == NULL))
    {
        return false;
    }

    if ((text[0] == 'p') && (text[1] == 'r') && (text[2] == 'e') && (text[3] == 's')
        && (text[4] == 's') && (text[5] == '\0'))
    {
        *out = DEMO_BUTTON_PWRKEY_EV_PRESS;
        return true;
    }
    if ((text[0] == 'r') && (text[1] == 'e') && (text[2] == 'l') && (text[3] == 'e')
        && (text[4] == 'a') && (text[5] == 's') && (text[6] == 'e') && (text[7] == '\0'))
    {
        *out = DEMO_BUTTON_PWRKEY_EV_RELEASE;
        return true;
    }
    if ((text[0] == 'r') && (text[1] == 'e') && (text[2] == 'p') && (text[3] == 'e')
        && (text[4] == 'a') && (text[5] == 't') && (text[6] == '\0'))
    {
        *out = DEMO_BUTTON_PWRKEY_EV_REPEAT;
        return true;
    }
    if ((text[0] == 'l') && (text[1] == 'o') && (text[2] == 'n') && (text[3] == 'g')
        && ((text[4] == '\0')
            || ((text[4] == 'p') && (text[5] == 'r') && (text[6] == 'e') && (text[7] == 's')
                && (text[8] == 's') && (text[9] == '\0'))))
    {
        *out = DEMO_BUTTON_PWRKEY_EV_LONGPRESS;
        return true;
    }

    return false;
}

#endif /* DEMO_BUTTON_PWRKEY_CORE_H */
