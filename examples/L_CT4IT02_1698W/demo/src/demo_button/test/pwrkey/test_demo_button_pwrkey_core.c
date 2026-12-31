/**
 * @file test_demo_button_pwrkey_core.c
 * @brief Host unit tests (Unity) for demo_button_pwrkey_core.h
 *
 * @details
 * Every case feeds platform events into the state machine and asserts the
 * action that comes out. No hardware, no liot_* header, no RTOS: the whole
 * decision table of the demo is covered here, which is why the firmware glue
 * only has to translate events and act on the result.
 *
 * The event order used by the cases is the one the base package produces
 * (measured 2026-11-23): PRESS -> [LONGPRESS -> REPEAT ...] -> RELEASE.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#include "unity.h"

#include "demo_button_pwrkey_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

/* Convenience wrapper so the assertions below read as "feeding an event". */
static demo_button_pwrkey_act_t feed(demo_button_pwrkey_sm_t *sm, demo_button_pwrkey_ev_t ev)
{
    return demo_button_pwrkey_sm_feed(sm, ev);
}

/* -------------------------------------------------------------------------
 * Short press
 * ------------------------------------------------------------------------- */

static void test_short_press(void)
{
    demo_button_pwrkey_sm_t sm;

    /* Unit was already running: the first press is a real gesture. */
    demo_button_pwrkey_sm_init(&sm, false);

    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));

    /* Back to idle: the next cycle reports again. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
}

/* -------------------------------------------------------------------------
 * Long press
 * ------------------------------------------------------------------------- */

static void test_long_press(void)
{
    demo_button_pwrkey_sm_t sm;

    demo_button_pwrkey_sm_init(&sm, false);

    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));

    /* The threshold is reported once, not on every later event. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));
}

static void test_release_after_long_silent(void)
{
    demo_button_pwrkey_sm_t sm;

    demo_button_pwrkey_sm_init(&sm, false);

    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));

    /* A long press must never degrade into a short press on release. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));

    /* ... and the machine is usable again afterwards. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
}

/* -------------------------------------------------------------------------
 * REPEAT
 * ------------------------------------------------------------------------- */

static void test_repeat_ignored(void)
{
    demo_button_pwrkey_sm_t sm;

    demo_button_pwrkey_sm_init(&sm, false);

    /* REPEAT before the threshold cannot happen, but must not arm anything. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_REPEAT));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_REPEAT));

    /* The short press is still reported: REPEAT did not consume the cycle. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));

    /* Held after the threshold: every REPEAT is silent, release too. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_REPEAT));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_REPEAT));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
}

/* -------------------------------------------------------------------------
 * Boot hold: the unit was switched on by holding the key
 * ------------------------------------------------------------------------- */

static void test_boot_hold_ignores_all(void)
{
    demo_button_pwrkey_sm_t sm;

    demo_button_pwrkey_sm_init(&sm, true);

    /* The user keeps holding the key across start-up: no action at all, in
     * particular no long press, or a key-started unit would power off by
     * itself the moment the threshold passes. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_REPEAT));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));
}

static void test_boot_hold_release_arms(void)
{
    demo_button_pwrkey_sm_t sm;

    demo_button_pwrkey_sm_init(&sm, true);

    /* Letting go ends the boot cycle and arms the key for the next press. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));

    /* And a long press works again as well. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));
}

/* -------------------------------------------------------------------------
 * Stray input and contract of the API itself
 * ------------------------------------------------------------------------- */

static void test_stray_and_unknown(void)
{
    demo_button_pwrkey_sm_t sm;

    demo_button_pwrkey_sm_init(&sm, false);

    /* Events that do not fit the sequence: never an action, never a lock-up. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_LONGPRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_REPEAT));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, (demo_button_pwrkey_ev_t)9));

    /* After a stray LONGPRESS the machine still reports a real short press. */
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
}

static void test_null_and_reset(void)
{
    demo_button_pwrkey_sm_t sm;

    /* NULL is ignored instead of crashing a demo task. */
    demo_button_pwrkey_sm_init(NULL, true);
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, demo_button_pwrkey_sm_feed(NULL, DEMO_BUTTON_PWRKEY_EV_PRESS));

    /* sm_init is a full reset: a press that was in flight is forgotten, so its
     * later RELEASE cannot be reported as a short press. */
    demo_button_pwrkey_sm_init(&sm, false);
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    demo_button_pwrkey_sm_init(&sm, false);
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_NONE, feed(&sm, DEMO_BUTTON_PWRKEY_EV_PRESS));
    TEST_ASSERT_EQUAL_INT(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS, feed(&sm, DEMO_BUTTON_PWRKEY_EV_RELEASE));
}

/* -------------------------------------------------------------------------
 * Black box ring (demo_button_pwrkey_ring_*)
 *
 * The ring is the post-mortem: after a miss, the question is "what arrived and
 * what did we judge". These cases pin the three properties the AT dump relies
 * on: the newest N survive, order is by age, and the lifetime counter is not
 * reset by a full ring or by a clear.
 * ------------------------------------------------------------------------- */

static void test_ring_keeps_newest(void)
{
    demo_button_pwrkey_ring_t ring;
    demo_button_pwrkey_rec_t rec;
    uint16_t i;

    demo_button_pwrkey_ring_init(&ring);
    TEST_ASSERT_EQUAL_UINT16(0u, demo_button_pwrkey_ring_count(&ring));

    /* 40 judged events into a 32-slot ring: the oldest 8 must fall out. */
    for (i = 0u; i < 40u; ++i)
    {
        demo_button_pwrkey_ring_record(&ring, DEMO_BUTTON_PWRKEY_EV_PRESS, DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS,
                                (uint32_t)i);
    }

    TEST_ASSERT_EQUAL_UINT16(DEMO_BUTTON_PWRKEY_RING_CAP, demo_button_pwrkey_ring_count(&ring));
    TEST_ASSERT_EQUAL_UINT32(40u, demo_button_pwrkey_ring_total(&ring));

    /* Index 0 is the oldest still readable entry: event 8, not event 0. */
    TEST_ASSERT_TRUE(demo_button_pwrkey_ring_peek(&ring, 0u, &rec));
    TEST_ASSERT_EQUAL_UINT16(8u, rec.seq);
    TEST_ASSERT_EQUAL_UINT16(8u, rec.uptime_ms);

    TEST_ASSERT_TRUE(demo_button_pwrkey_ring_peek(&ring,
        (uint16_t)(DEMO_BUTTON_PWRKEY_RING_CAP - 1u), &rec));
    TEST_ASSERT_EQUAL_UINT16(39u, rec.seq);
    TEST_ASSERT_EQUAL_UINT16(39u, rec.uptime_ms);

    /* Past the end is a miss, not a wrap. */
    TEST_ASSERT_FALSE(demo_button_pwrkey_ring_peek(&ring, DEMO_BUTTON_PWRKEY_RING_CAP, &rec));
}

static void test_ring_wraps_and_clears(void)
{
    demo_button_pwrkey_ring_t ring;
    demo_button_pwrkey_rec_t rec;

    demo_button_pwrkey_ring_init(&ring);
    demo_button_pwrkey_ring_record(&ring, DEMO_BUTTON_PWRKEY_EV_RELEASE, DEMO_BUTTON_PWRKEY_ACT_NONE, 0u);

    /* clear empties the readable window but keeps "how many since reset". */
    demo_button_pwrkey_ring_clear(&ring);
    TEST_ASSERT_EQUAL_UINT16(0u, demo_button_pwrkey_ring_count(&ring));
    TEST_ASSERT_EQUAL_UINT32(1u, demo_button_pwrkey_ring_total(&ring));
    TEST_ASSERT_FALSE(demo_button_pwrkey_ring_peek(&ring, 0u, &rec));

    /* seq keeps counting from the lifetime total, so two dumps taken after a
     * clear still line up. */
    demo_button_pwrkey_ring_record(&ring, DEMO_BUTTON_PWRKEY_EV_PRESS, DEMO_BUTTON_PWRKEY_ACT_NONE, 7u);
    TEST_ASSERT_TRUE(demo_button_pwrkey_ring_peek(&ring, 0u, &rec));
    TEST_ASSERT_EQUAL_UINT16(1u, rec.seq);
    TEST_ASSERT_EQUAL_UINT16(7u, rec.uptime_ms);
}

static void test_ring_null_safe(void)
{
    demo_button_pwrkey_rec_t rec;

    /* The AT task and the demo task both touch the ring; neither may crash on
     * a not-yet-initialised pointer. */
    demo_button_pwrkey_ring_init(NULL);
    demo_button_pwrkey_ring_record(NULL, DEMO_BUTTON_PWRKEY_EV_PRESS, DEMO_BUTTON_PWRKEY_ACT_NONE, 0u);
    demo_button_pwrkey_ring_clear(NULL);
    TEST_ASSERT_EQUAL_UINT16(0u, demo_button_pwrkey_ring_count(NULL));
    TEST_ASSERT_EQUAL_UINT32(0u, demo_button_pwrkey_ring_total(NULL));
    TEST_ASSERT_FALSE(demo_button_pwrkey_ring_peek(NULL, 0u, &rec));
}

/* -------------------------------------------------------------------------
 * Names and injection parsing
 * ------------------------------------------------------------------------- */

static void test_event_names_round_trip(void)
{
    demo_button_pwrkey_ev_t ev;
    uint8_t i;

    /* Every event has a distinct name, and the name parses back to the same
     * event: the AT dump and AT+PWRKEY=<ev> share this table, so a drift here
     * would make the black box unreadable. */
    for (i = 0u; i <= (uint8_t)DEMO_BUTTON_PWRKEY_EV_REPEAT; ++i)
    {
        TEST_ASSERT_TRUE(demo_button_pwrkey_ev_parse(demo_button_pwrkey_ev_name(i), &ev));
        TEST_ASSERT_EQUAL_UINT8(i, (uint8_t)ev);
    }

    TEST_ASSERT_TRUE(demo_button_pwrkey_ev_parse("longpress", &ev));
    TEST_ASSERT_EQUAL_UINT8((uint8_t)DEMO_BUTTON_PWRKEY_EV_LONGPRESS, (uint8_t)ev);

    TEST_ASSERT_FALSE(demo_button_pwrkey_ev_parse("bogus", &ev));
    TEST_ASSERT_FALSE(demo_button_pwrkey_ev_parse("", &ev));
    TEST_ASSERT_FALSE(demo_button_pwrkey_ev_parse(NULL, &ev));
    TEST_ASSERT_FALSE(demo_button_pwrkey_ev_parse("press", NULL));

    TEST_ASSERT_EQUAL_STRING("short", demo_button_pwrkey_act_name(DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS));
    TEST_ASSERT_EQUAL_STRING("long", demo_button_pwrkey_act_name(DEMO_BUTTON_PWRKEY_ACT_LONG_PRESS));
    TEST_ASSERT_EQUAL_STRING("none", demo_button_pwrkey_act_name(DEMO_BUTTON_PWRKEY_ACT_NONE));
    TEST_ASSERT_EQUAL_STRING("?", demo_button_pwrkey_act_name(99u));
}

int main(int argc, char **argv)
{
    (void)UnityParseOptions(argc, argv);
    UNITY_BEGIN();
    RUN_TEST(test_short_press);
    RUN_TEST(test_long_press);
    RUN_TEST(test_release_after_long_silent);
    RUN_TEST(test_repeat_ignored);
    RUN_TEST(test_boot_hold_ignores_all);
    RUN_TEST(test_boot_hold_release_arms);
    RUN_TEST(test_stray_and_unknown);
    RUN_TEST(test_null_and_reset);
    RUN_TEST(test_ring_keeps_newest);
    RUN_TEST(test_ring_wraps_and_clears);
    RUN_TEST(test_ring_null_safe);
    RUN_TEST(test_event_names_round_trip);
    return UNITY_END();
}
