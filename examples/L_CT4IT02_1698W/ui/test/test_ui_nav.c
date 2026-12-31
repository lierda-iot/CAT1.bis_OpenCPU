/*
 * test_ui_nav.c - host tests for the page stack.
 *
 * The questions here are the ones a device answers slowly and ambiguously:
 * does BACK return to the page I came from, does the fifth SELECT stop growing
 * the stack, does the idle timer survive a tick rollover, and does the host
 * really call exit() before enter() (the reason the object count comes back).
 *
 * No LVGL: ui_nav.c and ui_page.c include no lvgl.h, which is what makes this
 * file possible.
 */
#include <stdio.h>
#include <string.h>

#include "unity.h"

#include "ui_disc.h"
#include "ui_place.h"
#include "ui_scrshot.h"
#include "ui_nav.h"
#include "ui_page.h"
#include "ui_swipe.h"

/* --- recording fake pages ------------------------------------------------- */

static int g_events[16];
static int g_event_count;
static int g_enter_count;
static int g_exit_count;
static const char *g_last_enter;

static void fake_reset(void)
{
    g_event_count = 0;
    g_enter_count = 0;
    g_exit_count = 0;
    g_last_enter = NULL;
}

static void record(const char *what)
{
    if (g_event_count < (int)(sizeof(g_events) / sizeof(g_events[0])))
    {
        g_events[g_event_count] = (int)what[0];
        g_event_count++;
    }
}

static void page_a_enter(void) { g_enter_count++; g_last_enter = "a"; record("enter-a"); }
static void page_a_exit(void) { g_exit_count++; record("exit-a"); }
static bool page_a_event(ui_event_t ev) { (void)ev; return false; }

static void page_b_enter(void) { g_enter_count++; g_last_enter = "b"; record("enter-b"); }
static void page_b_exit(void) { g_exit_count++; record("exit-b"); }
static bool page_b_event(ui_event_t ev) { (void)ev; return false; }

static bool g_c_consumes_select;

static void page_c_enter(void) { g_enter_count++; g_last_enter = "c"; record("enter-c"); }
static void page_c_exit(void) { g_exit_count++; record("exit-c"); }
static bool page_c_event(ui_event_t ev) { return (ev == UI_EV_SELECT) && g_c_consumes_select; }

static const ui_page_t g_pages[] = {
    {"a", page_a_enter, page_a_exit, page_a_event},
    {"b", page_b_enter, page_b_exit, page_b_event},
    {"c", page_c_enter, page_c_exit, page_c_event},
};

static const ui_page_t *const g_table[UI_PAGE_COUNT_OF(g_pages)] = {
    &g_pages[0], &g_pages[1], &g_pages[2],
};

/* Unity hooks. These tests keep their state in file scope, and only the
 * first-refusal test flips a flag, which it restores itself. */
void setUp(void)
{
}

void tearDown(void)
{
}

/* --- nav arithmetic ------------------------------------------------------- */

void test_init_puts_root_on_screen(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 3u);
    TEST_ASSERT_EQUAL_UINT8(0u, ui_nav_index(&nav));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&nav));
}

void test_empty_table_is_not_a_page(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 0u);
    TEST_ASSERT_EQUAL_UINT8(0u, ui_nav_depth(&nav));
    TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, ui_nav_peek_next(&nav));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_nav_handle(&nav, UI_EV_SELECT));
}

void test_select_advances_and_pushes(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 3u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_nav_handle(&nav, UI_EV_SELECT));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_index(&nav));
    TEST_ASSERT_EQUAL_UINT8(2u, ui_nav_depth(&nav));
}

void test_swipe_left_is_select(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 3u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_nav_handle(&nav, UI_EV_SWIPE_LEFT));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_index(&nav));
}

void test_select_wraps_on_a_round_screen(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 3u);
    (void)ui_nav_handle(&nav, UI_EV_SELECT);
    (void)ui_nav_handle(&nav, UI_EV_SELECT);
    TEST_ASSERT_EQUAL_UINT8(2u, ui_nav_index(&nav));
    (void)ui_nav_handle(&nav, UI_EV_SELECT);
    TEST_ASSERT_EQUAL_UINT8(0u, ui_nav_index(&nav));
}

void test_back_returns_to_the_page_we_came_from(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 3u);
    (void)ui_nav_handle(&nav, UI_EV_SELECT);   /* b */
    (void)ui_nav_handle(&nav, UI_EV_SELECT);   /* c */
    TEST_ASSERT_EQUAL_UINT8(2u, ui_nav_index(&nav));

    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_nav_handle(&nav, UI_EV_BACK));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_index(&nav));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_nav_handle(&nav, UI_EV_BACK));
    TEST_ASSERT_EQUAL_UINT8(0u, ui_nav_index(&nav));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&nav));
}

void test_back_at_root_does_nothing(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 3u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_nav_handle(&nav, UI_EV_BACK));
    TEST_ASSERT_EQUAL_UINT8(0u, ui_nav_index(&nav));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&nav));
}

void test_stack_cap_switches_in_place(void)
{
    ui_nav_t nav;
    uint8_t i;

    ui_nav_init(&nav, 3u);
    for (i = 0u; i < (uint8_t)(UI_NAV_STACK_MAX + 3u); i++)
    {
        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_nav_handle(&nav, UI_EV_SELECT));
        TEST_ASSERT_TRUE(ui_nav_depth(&nav) <= (uint8_t)UI_NAV_STACK_MAX);
    }
    /* the cap did not grow, and BACK still goes to the previous page */
    TEST_ASSERT_EQUAL_UINT8((uint8_t)UI_NAV_STACK_MAX, ui_nav_depth(&nav));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_nav_handle(&nav, UI_EV_BACK));
}

void test_long_back_pops_to_root_then_leaves(void)
{
    ui_nav_t nav;

    ui_nav_init(&nav, 3u);
    (void)ui_nav_handle(&nav, UI_EV_SELECT);
    (void)ui_nav_handle(&nav, UI_EV_SELECT);

    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_nav_handle(&nav, UI_EV_LONG_BACK));
    TEST_ASSERT_EQUAL_UINT8(0u, ui_nav_index(&nav));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&nav));

    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, ui_nav_handle(&nav, UI_EV_LONG_BACK));
}

void test_label_reports_position(void)
{
    ui_nav_t nav;
    char label[8];

    ui_nav_init(&nav, 3u);
    (void)ui_nav_handle(&nav, UI_EV_SELECT);
    TEST_ASSERT_EQUAL_UINT(3u, ui_nav_label(&nav, label, sizeof(label)));
    TEST_ASSERT_EQUAL_STRING("2/3", label);

    /* too small: the caller gets 0 and simply does not draw a label */
    TEST_ASSERT_EQUAL_UINT(0u, ui_nav_label(&nav, label, 3u));
    TEST_ASSERT_EQUAL_STRING("", label);
}

void test_idle_is_wrap_safe(void)
{
    TEST_ASSERT_FALSE(ui_nav_idle_due(1000u, 1500u, 10000u));
    TEST_ASSERT_TRUE(ui_nav_idle_due(1000u, 11000u, 10000u));

    /* the tick rolled over between the two samples: 0xFFFFF000 -> 0x00002000
     * is 12288 ms of elapsed time, not a negative number */
    TEST_ASSERT_TRUE(ui_nav_idle_due(0xFFFFF000u, 0x00002000u, 10000u));
    TEST_ASSERT_FALSE(ui_nav_idle_due(0xFFFFF000u, 0x00001000u, 10000u));
}

/* --- host: ordering, first-refusal, leave -------------------------------- */

void test_host_calls_exit_before_enter(void)
{
    ui_page_runtime_t host;

    fake_reset();
    ui_page_bind(&host, g_table, UI_PAGE_COUNT_OF(g_pages));
    (void)ui_page_start(&host);
    TEST_ASSERT_EQUAL_INT(1, g_enter_count);
    TEST_ASSERT_EQUAL_INT(0, g_exit_count);

    (void)ui_page_handle(&host, UI_EV_SELECT, 10u);
    TEST_ASSERT_EQUAL_INT(2, g_enter_count);
    TEST_ASSERT_EQUAL_INT(1, g_exit_count);
    TEST_ASSERT_EQUAL_INT((int)'e', g_events[1]);   /* exit came second */
    TEST_ASSERT_EQUAL_STRING("b", g_last_enter);
}

void test_page_takes_first_refusal(void)
{
    ui_page_runtime_t host;

    fake_reset();
    g_c_consumes_select = true;
    ui_page_bind(&host, g_table, UI_PAGE_COUNT_OF(g_pages));
    (void)ui_page_start(&host);
    (void)ui_page_handle(&host, UI_EV_SELECT, 10u);   /* -> b */
    (void)ui_page_handle(&host, UI_EV_SELECT, 20u);   /* -> c */

    /* c swallows SELECT: the stack must not move */
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_handle(&host, UI_EV_SELECT, 30u));
    TEST_ASSERT_EQUAL_STRING("c", ui_page_current(&host)->name);
    g_c_consumes_select = false;
}

void test_leave_exits_the_visible_page(void)
{
    ui_page_runtime_t host;

    fake_reset();
    ui_page_bind(&host, g_table, UI_PAGE_COUNT_OF(g_pages));
    (void)ui_page_start(&host);

    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, ui_page_handle(&host, UI_EV_LONG_BACK, 5u));
    TEST_ASSERT_EQUAL_INT(1, g_exit_count);
    TEST_ASSERT_NULL(ui_page_current(&host));
}

void test_idle_reads_the_last_input(void)
{
    ui_page_runtime_t host;

    fake_reset();
    ui_page_bind(&host, g_table, UI_PAGE_COUNT_OF(g_pages));
    (void)ui_page_start(&host);

    (void)ui_page_handle(&host, UI_EV_SELECT, 1000u);
    TEST_ASSERT_FALSE(ui_page_idle_due(&host, 2000u, 10000u));
    TEST_ASSERT_TRUE(ui_page_idle_due(&host, 11000u, 10000u));
}


/* --- swipe rule ----------------------------------------------------------- */

static ui_event_t swipe_left(ui_swipe_t *sw)
{
    (void)ui_swipe_feed(sw, true, 300, 180, 0u);
    (void)ui_swipe_feed(sw, true, 280, 180, 20u);
    return ui_swipe_feed(sw, true, 250, 182, 40u);
}

void test_swipe_left_fires_at_the_threshold(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    TEST_ASSERT_EQUAL_INT(UI_EV_SWIPE_LEFT, swipe_left(&sw));
}

/* --- injection shapes ----------------------------------------------------- */

/* AT+UI emits exactly these sequences (ui_control_at.c). If the shape drifts
 * from what ui_swipe.c expects, a scripted tap becomes a swipe - or nothing at
 * all - and every device-side check afterwards silently tests the wrong thing. */

void test_injected_tap_is_down_then_up(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, true, 180, 180, 0u));
    TEST_ASSERT_EQUAL_INT(UI_EV_TAP, ui_swipe_feed(&sw, false, 180, 180, 10u));
}

void test_injected_slide_needs_the_move_sample(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    /* down, move: the move sample is what crosses the 40 px threshold. */
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, true, 300, 150, 0u));
    TEST_ASSERT_EQUAL_INT(UI_EV_SWIPE_LEFT,
                          ui_swipe_feed(&sw, true, 60, 150, 40u));
    /* A release after a consumed swipe is silence, not a second event. */
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, false, 60, 150, 45u));
}

void test_injected_down_then_up_is_not_a_swipe(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    /* The two-point shape a naive injector would emit: 240 px of travel but no
     * pressed sample in between, so only the release branch runs and the tap
     * slop rejects it. This is the negative case AT+UI=slide exists to avoid. */
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, true, 300, 150, 0u));
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, false, 60, 150, 40u));
}

void test_injected_slide_beyond_the_window_is_ignored(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, true, 300, 150, 0u));
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE,
                          ui_swipe_feed(&sw, true, 60, 150,
                                        UI_SWIPE_MAX_MS + 1u));
}

void test_swipe_right_fires_at_the_threshold(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    (void)ui_swipe_feed(&sw, true, 100, 180, 0u);
    (void)ui_swipe_feed(&sw, true, 130, 180, 20u);
    TEST_ASSERT_EQUAL_INT(UI_EV_SWIPE_RIGHT,
                          ui_swipe_feed(&sw, true, 160, 180, 40u));
}

void test_short_travel_is_a_tap_not_a_swipe(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    (void)ui_swipe_feed(&sw, true, 180, 180, 0u);
    (void)ui_swipe_feed(&sw, true, 186, 184, 30u);
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, true, 188, 186, 60u));
    TEST_ASSERT_EQUAL_INT(UI_EV_TAP, ui_swipe_feed(&sw, false, 188, 186, 90u));
}

void test_slow_drag_is_not_a_swipe(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    (void)ui_swipe_feed(&sw, true, 300, 180, 0u);
    /* 120 px of travel, but over 1.2 s: scrolling, not a page turn */
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE,
                          ui_swipe_feed(&sw, true, 180, 180, 1200u));
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE,
                          ui_swipe_feed(&sw, false, 180, 180, 1250u));
}

void test_vertical_drag_is_not_a_swipe(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    (void)ui_swipe_feed(&sw, true, 180, 300, 0u);
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE,
                          ui_swipe_feed(&sw, true, 182, 200, 100u));
}

void test_one_swipe_per_press(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    TEST_ASSERT_EQUAL_INT(UI_EV_SWIPE_LEFT, swipe_left(&sw));
    /* the finger keeps moving in the same press: no second event */
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE,
                          ui_swipe_feed(&sw, true, 200, 180, 60u));
    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE,
                          ui_swipe_feed(&sw, false, 200, 180, 80u));
}

void test_release_without_press_is_ignored(void)
{
    ui_swipe_t sw = UI_SWIPE_INIT;

    TEST_ASSERT_EQUAL_INT(UI_SWIPE_NONE, ui_swipe_feed(&sw, false, 10, 10, 5u));
}

/* --- round panel geometry ------------------------------------------------- */

/* The flush path uses the optimized row span; every other caller asks the
 * per-pixel predicate. They have to agree on all 129,600 pixels, otherwise the
 * edge gets drawn by one rule and masked by another. */
void test_disc_span_matches_every_pixel(void)
{
    int32_t mismatches = 0;
    int32_t y;

    for (y = 0; y < (int32_t)UI_SCREEN_H; ++y)
    {
        int32_t first = -1;
        int32_t last = -1;
        int32_t x;

        TEST_ASSERT_TRUE(ui_disc_span(y, &first, &last));
        for (x = 0; x < (int32_t)UI_SCREEN_W; ++x)
        {
            const bool in_span = (x >= first) && (x <= last);

            if (in_span != ui_disc_within(x, y))
            {
                ++mismatches;
            }
        }
    }
    TEST_ASSERT_EQUAL_INT(0, mismatches);
}

/* The device prints "mask clipped=N" after the first full repaint; pinning the
 * number here is what makes that log checkable instead of decorative. */
void test_disc_hides_exactly_the_corners(void)
{
    int32_t hidden = 0;
    int32_t y;

    for (y = 0; y < (int32_t)UI_SCREEN_H; ++y)
    {
        int32_t x;

        for (x = 0; x < (int32_t)UI_SCREEN_W; ++x)
        {
            if (!ui_disc_within(x, y))
            {
                ++hidden;
            }
        }
    }
    /* 360*360 minus the 101,780 pixels whose centre is inside the circle. */
    TEST_ASSERT_EQUAL_INT(27820, hidden);
}

void test_disc_span_is_symmetric(void)
{
    int32_t y;

    for (y = 0; y < (int32_t)UI_SCREEN_H; ++y)
    {
        int32_t first = -1;
        int32_t last = -1;

        TEST_ASSERT_TRUE(ui_disc_span(y, &first, &last));
        TEST_ASSERT_EQUAL_INT(((int32_t)UI_SCREEN_W - 1) - last, first);
    }
}

void test_disc_inset_square_is_fully_visible(void)
{
    const int32_t inset = ui_disc_inset();

    TEST_ASSERT_EQUAL_INT(53, inset);
    TEST_ASSERT_TRUE(ui_disc_within(inset, inset));
    TEST_ASSERT_TRUE(ui_disc_within((int32_t)UI_SCREEN_W - 1 - inset, inset));
    TEST_ASSERT_TRUE(ui_disc_within(inset, (int32_t)UI_SCREEN_H - 1 - inset));
    TEST_ASSERT_TRUE(ui_disc_within((int32_t)UI_SCREEN_W - 1 - inset,
                                    (int32_t)UI_SCREEN_H - 1 - inset));
}

void test_disc_rejects_off_panel_coordinates(void)
{
    int32_t first = -1;
    int32_t last = -1;

    TEST_ASSERT_FALSE(ui_disc_within(-1, 0));
    TEST_ASSERT_FALSE(ui_disc_within(0, -1));
    TEST_ASSERT_FALSE(ui_disc_within((int32_t)UI_SCREEN_W, 0));
    TEST_ASSERT_FALSE(ui_disc_within(0, (int32_t)UI_SCREEN_H));
    TEST_ASSERT_FALSE(ui_disc_span(-1, &first, &last));
    TEST_ASSERT_FALSE(ui_disc_span((int32_t)UI_SCREEN_H, &first, &last));
    TEST_ASSERT_FALSE(ui_disc_span(0, NULL, &last));
    TEST_ASSERT_FALSE(ui_disc_span(0, &first, NULL));
    TEST_ASSERT_EQUAL_INT(-1, first);
}

/* --- screen capture ------------------------------------------------------- */

/* The encoder takes the panel size as an argument, so these tests use 64x40
 * instead of the real screen: same code paths, one thousandth of the buffer. */
#define SHOT_W  64
#define SHOT_H  40

/* The sink keeps every emitted line, so the test reads the format back the way
 * the host tool does. Flat fills keep this small: a detailed image produces one
 * run per pixel and would blow any buffer worth putting on the stack. */
static char g_shot_text[8192];
static size_t g_shot_len;

static void shot_sink(void *ctx, const char *line)
{
    const size_t len = strlen(line);

    (void)ctx;
    if ((g_shot_len + len + 2u) < sizeof(g_shot_text))
    {
        memcpy(&g_shot_text[g_shot_len], line, len);
        g_shot_len += len;
        g_shot_text[g_shot_len++] = '\n';
        g_shot_text[g_shot_len] = '\0';
    }
}

/* Paint the whole test panel through ui_scrshot_feed() the way the flush path does:
 * blocks of rows, the same shape as a draw buffer. */
static uint16_t g_shot_block[SHOT_H * SHOT_W];

static void shot_paint(uint16_t left, uint16_t right)
{
    int32_t y;

    for (y = 0; y < SHOT_H; ++y)
    {
        int32_t x;

        for (x = 0; x < SHOT_W; ++x)
        {
            g_shot_block[(y * SHOT_W) + x] = (x < (SHOT_W / 2)) ? left : right;
        }
    }
    ui_scrshot_feed(0, 0, SHOT_W - 1, SHOT_H - 1, g_shot_block,
                 SHOT_W * (int32_t)sizeof(uint16_t));
}

/* A block that starts on an odd column is what a 4-lane QSPI panel turns into a
 * colour bar, so the watchdog counts exactly those and nothing else. */
void test_shot_watch_counts_odd_blocks(void)
{
    ui_scrshot_watch_reset();
    TEST_ASSERT_EQUAL_UINT32(0u, ui_scrshot_odd_blocks());

    ui_scrshot_watch_block(0);
    ui_scrshot_watch_block(2);
    ui_scrshot_watch_block(358);
    TEST_ASSERT_EQUAL_UINT32(0u, ui_scrshot_odd_blocks());

    ui_scrshot_watch_block(1);
    TEST_ASSERT_EQUAL_UINT32(1u, ui_scrshot_odd_blocks());

    ui_scrshot_watch_block(359);
    TEST_ASSERT_EQUAL_UINT32(2u, ui_scrshot_odd_blocks());

    /* The count follows the frame, not the sampling: reset is how a caller says
     * "this frame starts here", and it works with no capture armed. */
    ui_scrshot_watch_reset();
    TEST_ASSERT_EQUAL_UINT32(0u, ui_scrshot_odd_blocks());
}

void test_shot_refuses_an_impossible_panel(void)
{    TEST_ASSERT_FALSE(ui_scrshot_begin(0, SHOT_H));
    TEST_ASSERT_FALSE(ui_scrshot_begin(SHOT_W, 0));
    TEST_ASSERT_FALSE(ui_scrshot_begin(-1, SHOT_H));
    TEST_ASSERT_FALSE(ui_scrshot_begin(5000, SHOT_H));
    TEST_ASSERT_FALSE(ui_scrshot_armed());
}

void test_shot_needs_a_full_panel(void)
{
    memset(g_shot_block, 0, sizeof(g_shot_block));
    TEST_ASSERT_TRUE(ui_scrshot_begin(SHOT_W, SHOT_H));
    TEST_ASSERT_TRUE(ui_scrshot_armed());

    /* Half the panel: not an image. */
    ui_scrshot_feed(0, 0, SHOT_W - 1, (SHOT_H / 2) - 1, g_shot_block,
                 SHOT_W * (int32_t)sizeof(uint16_t));
    TEST_ASSERT_EQUAL_INT((SHOT_W * SHOT_H) / 2, (int)ui_scrshot_written());
    TEST_ASSERT_FALSE(ui_scrshot_finish());
    TEST_ASSERT_FALSE(ui_scrshot_armed());
}

void test_shot_emit_round_trips(void)
{
    int chars;
    const char *cursor;
    int rows_seen = 0;
    int header_scale = 0;
    int header_rows = 0;
    int header_cols = 0;
    unsigned int runs_seen = 0u;
    const int cols = SHOT_W / 2;

    TEST_ASSERT_TRUE(ui_scrshot_begin(SHOT_W, SHOT_H));
    shot_paint(0x1234u, 0x1234u);
    TEST_ASSERT_TRUE(ui_scrshot_finish());

    g_shot_len = 0u;
    g_shot_text[0] = '\0';
    ui_scrshot_attach(shot_sink, NULL);
    chars = ui_scrshot_emit(2);

    /* Half scale, and the header says so. */
    TEST_ASSERT_TRUE(chars > 0);
    TEST_ASSERT_EQUAL_INT(3, sscanf(g_shot_text, "SHOT v1 %d %d %d",
                                    &header_scale, &header_rows, &header_cols));
    TEST_ASSERT_EQUAL_INT(2, header_scale);
    TEST_ASSERT_EQUAL_INT(SHOT_H / 2, header_rows);
    TEST_ASSERT_EQUAL_INT(cols, header_cols);

    /* Every row line carries its own checksum; rebuilding the row from its runs
     * and re-adding the colours has to reproduce it, or the host tool would
     * decode a different image than the panel showed. */
    cursor = strstr(g_shot_text, "SHOT 0 ");
    TEST_ASSERT_NOT_NULL(cursor);
    while (cursor != NULL)
    {
        int row = -1;
        unsigned int runs = 0u;
        unsigned int sum = 0u;
        int consumed = 0;
        int i;
        const char *walk;

        /* The trailer starts with "SHOT " too, so the walk has to stop on it. */
        if (strncmp(cursor, "SHOT END", 8) == 0)
        {
            break;
        }

        /* %n does not count as an assignment: three fields, return 3. */
        TEST_ASSERT_EQUAL_INT(3, sscanf(cursor, "SHOT %d %u %x %n",
                                        &row, &runs, &sum, &consumed));
        /* A row longer than UI_SCRESHOT_RUNS_PER_LINE continues on the next line and
         * repeats its index, so a line either starts the next row or extends the
         * current one. */
        TEST_ASSERT_TRUE(row == rows_seen || row == (rows_seen - 1));
        runs_seen += runs;
        walk = cursor + consumed;
        {
            unsigned int rebuilt_sum = 0u;
            unsigned int rebuilt_px = 0u;

            for (i = 0; i < (int)runs; ++i)
            {
                unsigned int count = 0u;
                unsigned int color = 0u;

                TEST_ASSERT_EQUAL_INT(2, sscanf(walk, "%2x%4x", &count, &color));
                TEST_ASSERT_TRUE(count >= 1u);
                rebuilt_sum += color;
                rebuilt_px += count;
                walk += 6;
            }
            /* One line carries a slice of the row, not necessarily all of it. */
            TEST_ASSERT_TRUE((int)rebuilt_px <= cols);
            TEST_ASSERT_TRUE((int)rebuilt_px > 0);
            TEST_ASSERT_EQUAL_INT((int)(sum & 0xffffu),
                                  (int)(rebuilt_sum & 0xffffu));
        }
        cursor = strstr(cursor + 1, "\nSHOT ");
        if (cursor != NULL)
        {
            cursor += 1;
        }
        ++rows_seen;
    }
    /* Exactly one line per row on a two-colour image: no row needs chunking. */
    TEST_ASSERT_EQUAL_INT(SHOT_H / 2, rows_seen);
    TEST_ASSERT_TRUE(runs_seen > 0u);
    TEST_ASSERT_NOT_NULL(strstr(g_shot_text, "SHOT END 20"));

    /* Emit released the frame: the next capture has to start from scratch. */
    TEST_ASSERT_FALSE(ui_scrshot_armed());
    TEST_ASSERT_EQUAL_INT(0, (int)ui_scrshot_written());
}

/* A detailed row (one run per pixel) is longer than one log line can carry, so
 * the encoder splits it. What matters is that the slices cover the row exactly
 * once: a lost or duplicated run would shift every pixel to its right. */
void test_shot_chunks_a_long_row(void)
{
    static uint16_t wide[4 * 200];
    const char *cursor;
    int lines = 0;
    int runs_total = 0;
    int px_total = 0;
    int32_t y;
    int32_t x;

    for (y = 0; y < 4; ++y)
    {
        for (x = 0; x < 200; ++x)
        {
            wide[(y * 200) + x] = (uint16_t)(0x0800u + (uint16_t)x);
        }
    }

    TEST_ASSERT_TRUE(ui_scrshot_begin(200, 4));
    ui_scrshot_feed(0, 0, 199, 3, wide, 200 * (int32_t)sizeof(uint16_t));
    TEST_ASSERT_TRUE(ui_scrshot_finish());

    g_shot_len = 0u;
    g_shot_text[0] = '\0';
    ui_scrshot_attach(shot_sink, NULL);
    TEST_ASSERT_TRUE(ui_scrshot_emit(1) > 0);

    cursor = strstr(g_shot_text, "SHOT 0 ");
    TEST_ASSERT_NOT_NULL(cursor);
    while ((cursor != NULL) && (strncmp(cursor, "SHOT END", 8) != 0))
    {
        int row = -1;
        unsigned int runs = 0u;
        unsigned int sum = 0u;
        int consumed = 0;
        unsigned int i;
        const char *walk;
        unsigned int rebuilt_px = 0u;

        TEST_ASSERT_EQUAL_INT(3, sscanf(cursor, "SHOT %d %u %x %n",
                                        &row, &runs, &sum, &consumed));
        if (row != 0)
        {
            /* Row 0 is done; the rest of the panel is not this test's business. */
            break;
        }
        /* Never more than the cap, and never zero. */
        TEST_ASSERT_TRUE(runs > 0u);
        TEST_ASSERT_TRUE(runs <= UI_SCRESHOT_RUNS_PER_LINE);
        walk = cursor + consumed;
        for (i = 0u; i < runs; ++i)
        {
            unsigned int count = 0u;
            unsigned int color = 0u;

            TEST_ASSERT_EQUAL_INT(2, sscanf(walk, "%2x%4x", &count, &color));
            rebuilt_px += count;
            walk += 6;
        }
        px_total += (int)rebuilt_px;
        runs_total += (int)runs;
        ++lines;
        cursor = strstr(cursor + 1, "\nSHOT ");
        if (cursor != NULL)
        {
            cursor += 1;
        }
    }

    /* One run per pixel, so the whole row is 200 runs over at least three lines,
     * and the slices add back up to exactly one row. */
    TEST_ASSERT_EQUAL_INT(200, px_total);
    TEST_ASSERT_EQUAL_INT(200, runs_total);
    TEST_ASSERT_TRUE(lines >= 3);
}

void test_shot_splits_runs_where_the_colour_changes(void)
{
    const char *cursor;
    int row = -1;
    unsigned int runs = 0u;
    unsigned int sum = 0u;
    int consumed = 0;

    TEST_ASSERT_TRUE(ui_scrshot_begin(SHOT_W, SHOT_H));
    shot_paint(0x0000u, 0xffffu);
    TEST_ASSERT_TRUE(ui_scrshot_finish());

    g_shot_len = 0u;
    g_shot_text[0] = '\0';
    ui_scrshot_attach(shot_sink, NULL);
    TEST_ASSERT_TRUE(ui_scrshot_emit(2) > 0);

    cursor = strstr(g_shot_text, "SHOT 0 ");
    TEST_ASSERT_NOT_NULL(cursor);
    TEST_ASSERT_EQUAL_INT(3, sscanf(cursor, "SHOT %d %u %x %n",
                                    &row, &runs, &sum, &consumed));
    /* Two halves, two runs, and the second half is the brighter one. */
    TEST_ASSERT_EQUAL_INT(0, row);
    TEST_ASSERT_EQUAL_INT(2, (int)runs);
    TEST_ASSERT_EQUAL_INT(0x0000 + 0xffff, (int)sum);
    TEST_ASSERT_EQUAL_INT(0, strncmp("10000010ffff", cursor + consumed, 12));
}

/* --- layout arithmetic ---------------------------------------------------- */

/* A stack of rows is the shape every list page has, and the only thing that
 * makes it correct is that the rows are evenly spaced, centred, and inside the
 * circle. Those are three numbers, so they are asserted three ways. */
void test_place_row_fills_the_circle_square(void)
{
    int32_t count;
    int32_t index;

    for (count = 1; count <= UI_PLACE_ROW_MAX; ++count)
    {
        const int32_t stack = (count * (int32_t)UI_LIST_ROW_H)
            + ((count - 1) * (int32_t)UI_SPACE_SM);

        for (index = 0; index < count; ++index)
        {
            const ui_box_t box = ui_place_row(index, count);

            TEST_ASSERT_TRUE(ui_place_fits(box));
            TEST_ASSERT_EQUAL_INT((int32_t)UI_SAFE_DIAMETER, box.w);
            TEST_ASSERT_EQUAL_INT((int32_t)UI_LIST_ROW_H, box.h);

            /* Evenly spaced: row i sits i steps below the first one. */
            if (index > 0)
            {
                const ui_box_t previous = ui_place_row(index - 1, count);

                TEST_ASSERT_EQUAL_INT(
                    (int32_t)UI_LIST_ROW_H + (int32_t)UI_SPACE_SM,
                    box.y - previous.y);
            }
        }

        /* Centred: the stack's middle is the panel's middle. */
        {
            const ui_box_t first = ui_place_row(0, count);
            const ui_box_t last = ui_place_row(count - 1, count);
            const int32_t stack_top = first.y;
            const int32_t stack_bottom = last.y + last.h - 1;
            /* Pixel span [top..bottom] is centred on 180 when top+bottom+1 is
             * 360: an even-height stack cannot sit exactly on the middle. */
            const int32_t centre = (stack_top + stack_bottom + 1) / 2;

            TEST_ASSERT_EQUAL_INT((int32_t)UI_SCREEN_H / 2, centre);
            TEST_ASSERT_EQUAL_INT(stack, stack_bottom - stack_top + 1);
        }
    }
}

void test_place_row_refuses_a_sixth_row(void)
{
    const ui_box_t six = ui_place_row(0, UI_PLACE_ROW_MAX + 1);

    TEST_ASSERT_FALSE(ui_place_fits(six));
    TEST_ASSERT_EQUAL_INT(0, (int)six.w);
    TEST_ASSERT_EQUAL_INT(0, (int)six.h);

    /* Out of range in the other direction, too. */
    TEST_ASSERT_FALSE(ui_place_fits(ui_place_row(-1, 3)));
    TEST_ASSERT_FALSE(ui_place_fits(ui_place_row(3, 3)));
    TEST_ASSERT_FALSE(ui_place_fits(ui_place_row(0, 0)));
}

void test_place_center_is_centred_and_fits(void)
{
    const ui_box_t bar = ui_place_center((int32_t)UI_BAR_W, (int32_t)UI_BAR_H);

    TEST_ASSERT_TRUE(ui_place_fits(bar));
    TEST_ASSERT_EQUAL_INT((int32_t)UI_SCREEN_W / 2,
                          (bar.x + bar.w / 2));
    TEST_ASSERT_EQUAL_INT((int32_t)UI_SCREEN_H / 2,
                          (bar.y + bar.h / 2));

    /* A box wider than the panel has no centre to be in. */
    TEST_ASSERT_FALSE(ui_place_fits(ui_place_center(400, 20)));
    TEST_ASSERT_FALSE(ui_place_fits(ui_place_center(0, 20)));
}

/* A pill's ends are half-circles; a ring needs a hole. Both are geometry, so a
 * page cannot get them wrong by passing a silly number - it gets the clamped
 * answer instead. */
void test_place_pill_radius_is_half_the_height(void)
{
    TEST_ASSERT_EQUAL_INT(22, (int)ui_place_pill_radius((int32_t)UI_LIST_ROW_H));
    TEST_ASSERT_EQUAL_INT(14, (int)ui_place_pill_radius((int32_t)UI_BAR_H));
    TEST_ASSERT_EQUAL_INT(0, (int)ui_place_pill_radius(0));
    TEST_ASSERT_EQUAL_INT(0, (int)ui_place_pill_radius(-8));
}

void test_place_ring_width_keeps_a_hole(void)
{
    const ui_box_t ring = ui_place_center(120, 120);

    TEST_ASSERT_EQUAL_INT(8, (int)ui_place_ring_width(ring, 8));
    /* Asking for walls that meet in the middle is clamped to one pixel of hole. */
    TEST_ASSERT_EQUAL_INT(59, (int)ui_place_ring_width(ring, 200));
    TEST_ASSERT_EQUAL_INT(0, (int)ui_place_ring_width(ring, 0));
    TEST_ASSERT_EQUAL_INT(0, (int)ui_place_ring_width(ui_place_center(2, 2), 1));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_init_puts_root_on_screen);
    RUN_TEST(test_empty_table_is_not_a_page);
    RUN_TEST(test_select_advances_and_pushes);
    RUN_TEST(test_swipe_left_is_select);
    RUN_TEST(test_select_wraps_on_a_round_screen);
    RUN_TEST(test_back_returns_to_the_page_we_came_from);
    RUN_TEST(test_back_at_root_does_nothing);
    RUN_TEST(test_stack_cap_switches_in_place);
    RUN_TEST(test_long_back_pops_to_root_then_leaves);
    RUN_TEST(test_label_reports_position);
    RUN_TEST(test_idle_is_wrap_safe);
    RUN_TEST(test_host_calls_exit_before_enter);
    RUN_TEST(test_page_takes_first_refusal);
    RUN_TEST(test_leave_exits_the_visible_page);
    RUN_TEST(test_idle_reads_the_last_input);
    RUN_TEST(test_swipe_left_fires_at_the_threshold);
    RUN_TEST(test_swipe_right_fires_at_the_threshold);
    RUN_TEST(test_short_travel_is_a_tap_not_a_swipe);
    RUN_TEST(test_slow_drag_is_not_a_swipe);
    RUN_TEST(test_vertical_drag_is_not_a_swipe);
    RUN_TEST(test_one_swipe_per_press);
    RUN_TEST(test_release_without_press_is_ignored);
    RUN_TEST(test_disc_span_matches_every_pixel);
    RUN_TEST(test_disc_hides_exactly_the_corners);
    RUN_TEST(test_disc_span_is_symmetric);
    RUN_TEST(test_disc_inset_square_is_fully_visible);
    RUN_TEST(test_disc_rejects_off_panel_coordinates);
    RUN_TEST(test_shot_refuses_an_impossible_panel);
    RUN_TEST(test_shot_watch_counts_odd_blocks);
    RUN_TEST(test_shot_needs_a_full_panel);
    RUN_TEST(test_shot_emit_round_trips);
    RUN_TEST(test_shot_chunks_a_long_row);
    RUN_TEST(test_shot_splits_runs_where_the_colour_changes);
    RUN_TEST(test_place_row_fills_the_circle_square);
    RUN_TEST(test_place_row_refuses_a_sixth_row);
    RUN_TEST(test_place_center_is_centred_and_fits);
    RUN_TEST(test_place_pill_radius_is_half_the_height);
    RUN_TEST(test_place_ring_width_keeps_a_hole);
    RUN_TEST(test_injected_tap_is_down_then_up);
    RUN_TEST(test_injected_slide_needs_the_move_sample);
    RUN_TEST(test_injected_down_then_up_is_not_a_swipe);
    RUN_TEST(test_injected_slide_beyond_the_window_is_ignored);
    return UNITY_END();
}
