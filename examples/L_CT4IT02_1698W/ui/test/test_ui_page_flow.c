/*
 * test_ui_page_flow.c - a whole page, on the host, without lvgl or the board.
 *
 * The page here is a fixture, not a copy of a demo: it draws through the same
 * widget API the real pages use and answers the same events through ui_page_*.
 * What it proves is the thing a device can only show you by looking:
 *
 *   - entering draws exactly the widgets the page intends, in order;
 *   - leaving frees every one of them (object count back to zero - the same
 *     property the board logs as "enter children=N");
 *   - SELECT moves the bar and flips it to complete at the end;
 *   - BACK at the root leaves the page with nothing left behind.
 *
 * Because the widget layer is faked (test/fake/ui_widgets.h), adding a page to
 * this harness costs one file, not a device.
 */
#include <string.h>

#include "unity.h"

#include "ui_nav.h"
#include "ui_page.h"
#include "ui_place.h"
#include "ui_widgets.h"

/* --- the fixture page ----------------------------------------------------- */

static lv_obj_t *g_bar;
static lv_obj_t *g_ring;
static int32_t g_value;
static int g_enter_count;
static int g_exit_count;

static void flow_reset(void)
{
    g_bar = NULL;
    g_ring = NULL;
    g_value = 0;
    g_enter_count = 0;
    g_exit_count = 0;
    fake_reset();
}

static void flow_enter(void)
{
    lv_obj_t *scr = ui_screen_begin();
    const ui_box_t card = ui_place_center(200, 120);
    const ui_box_t ring = ui_place_center(96, 96);
    const ui_box_t badge = ui_place_row(0, 3);
    const ui_box_t pill = ui_place_center((int32_t)UI_BAR_W, (int32_t)UI_BAR_H);

    ++g_enter_count;
    (void)ui_title(scr, "FLOW");
    (void)ui_page_index(scr, "1/3");
    (void)ui_card(scr, card);
    (void)ui_metric(scr, "0%");
    g_ring = ui_ring(scr, ring, 6);
    ui_ring_set(g_ring, 75);
    (void)ui_badge(scr, badge, "OK");
    (void)ui_pill(scr, pill);
    g_bar = ui_bar(scr, 100);
    (void)ui_hint(scr, "select to step");
    ui_bar_set(g_bar, g_value, g_value >= 100);
}

static void flow_exit(void)
{
    ++g_exit_count;
    (void)ui_screen_reset();
    g_bar = NULL;
    g_ring = NULL;
}

static bool flow_event(ui_event_t ev)
{
    if (ev != UI_EV_SELECT)
    {
        return false;
    }
    g_value += 10;
    if (g_value > 100)
    {
        g_value = 100;
    }
    ui_bar_set(g_bar, g_value, g_value >= 100);
    return true;
}

static void child_enter(void)
{
    ++g_enter_count;
}

static void child_exit(void)
{
    ++g_exit_count;
}

static bool child_event(ui_event_t ev)
{
    (void)ev;
    return false;
}

static const ui_page_t g_pages[] = {
    {"flow", flow_enter, flow_exit, flow_event},
    {"child", child_enter, child_exit, child_event},
};

static const ui_page_t *const g_table[UI_PAGE_COUNT_OF(g_pages)] = {
    &g_pages[0], &g_pages[1],
};

static ui_page_runtime_t g_host;

static void flow_boot(void)
{
    flow_reset();
    ui_page_bind(&g_host, g_table, UI_PAGE_COUNT_OF(g_pages));
    /* Starting shows the first page, so the caller knows to let it draw. */
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start(&g_host));
}

/* Unity hooks. */
void setUp(void)
{
}

void tearDown(void)
{
}

/* --- what entering draws -------------------------------------------------- */

void test_enter_draws_title_metric_bar_hint(void)
{
    const fake_obj *title;
    const fake_obj *metric;
    const fake_obj *bar;
    const fake_obj *hint;

    flow_boot();

    TEST_ASSERT_EQUAL_INT(1, g_enter_count);
    TEST_ASSERT_EQUAL_INT(9, fake_live_count());

    title = fake_find(FAKE_TITLE);
    metric = fake_find(FAKE_METRIC);
    bar = fake_find(FAKE_BAR);
    hint = fake_find(FAKE_HINT);
    TEST_ASSERT_NOT_NULL(title);
    TEST_ASSERT_NOT_NULL(metric);
    TEST_ASSERT_NOT_NULL(bar);
    TEST_ASSERT_NOT_NULL(hint);
    TEST_ASSERT_EQUAL_STRING("FLOW", fake_text(title));
    TEST_ASSERT_EQUAL_STRING("0%", fake_text(metric));
    TEST_ASSERT_EQUAL_INT(100, (int)fake_bar_max(bar));
    TEST_ASSERT_EQUAL_INT(0, (int)fake_bar_value(bar));
    TEST_ASSERT_FALSE(fake_bar_complete(bar));
}

void test_leaving_frees_every_widget(void)
{
    flow_boot();
    TEST_ASSERT_EQUAL_INT(9, fake_live_count());

    /* This page takes SELECT for itself ("first refusal"), so a page switch is
     * a swipe. The root must be cleaned before the child runs, which is the
     * order the device log reports as "enter children=0". */
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 1000u));
    TEST_ASSERT_EQUAL_INT(1, g_exit_count);
    TEST_ASSERT_EQUAL_INT(0, fake_live_count());
    TEST_ASSERT_EQUAL_INT(1, fake_reset_count());
}

void test_select_steps_the_bar_and_marks_complete(void)
{
    const fake_obj *bar;
    int step;

    flow_boot();
    bar = fake_find(FAKE_BAR);
    TEST_ASSERT_NOT_NULL(bar);

    for (step = 1; step <= 9; ++step)
    {
        (void)ui_page_handle(&g_host, UI_EV_SELECT, (uint32_t)(1000 + (step * 100)));
        TEST_ASSERT_EQUAL_INT(step * 10, (int)fake_bar_value(bar));
        TEST_ASSERT_FALSE(fake_bar_complete(bar));
    }
    (void)ui_page_handle(&g_host, UI_EV_SELECT, 3000u);
    TEST_ASSERT_EQUAL_INT(100, (int)fake_bar_value(bar));
    TEST_ASSERT_TRUE(fake_bar_complete(bar));
}

/* BACK at the root is "nothing to go back to"; leaving is the long press, and
 * either way the page has to clean up after itself. */
void test_long_back_at_root_leaves_the_page_clean(void)
{
    flow_boot();
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_handle(&g_host, UI_EV_BACK, 5000u));
    TEST_ASSERT_EQUAL_INT(9, fake_live_count());

    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, ui_page_handle(&g_host, UI_EV_LONG_BACK, 5500u));
    TEST_ASSERT_EQUAL_INT(1, g_exit_count);
    TEST_ASSERT_EQUAL_INT(0, fake_live_count());
}

void test_tap_reaches_the_page_and_changes_nothing(void)
{
    flow_boot();
    TEST_ASSERT_EQUAL_INT(9, fake_live_count());
    (void)ui_page_handle(&g_host, UI_EV_TAP, 7000u);
    TEST_ASSERT_EQUAL_INT(9, fake_live_count());
    TEST_ASSERT_EQUAL_INT(0, (int)fake_bar_value(fake_find(FAKE_BAR)));
}

/* Shapes reach the page's record with the geometry the page asked for, and the
 * ring keeps the value the page pushed into it. */
void test_shapes_keep_their_boxes_and_the_ring_its_value(void)
{
    const fake_obj *card;
    const fake_obj *ring;
    const fake_obj *badge;
    const fake_obj *pill;
    const ui_box_t expected_ring = ui_place_center(96, 96);

    flow_boot();

    card = fake_find(FAKE_CARD);
    ring = fake_find(FAKE_RING);
    badge = fake_find(FAKE_BADGE);
    pill = fake_find(FAKE_PILL);
    TEST_ASSERT_NOT_NULL(card);
    TEST_ASSERT_NOT_NULL(ring);
    TEST_ASSERT_NOT_NULL(badge);
    TEST_ASSERT_NOT_NULL(pill);

    TEST_ASSERT_EQUAL_INT(200, (int)fake_box(card).w);
    TEST_ASSERT_EQUAL_INT(120, (int)fake_box(card).h);

    TEST_ASSERT_EQUAL_INT((int)expected_ring.x, (int)fake_box(ring).x);
    TEST_ASSERT_EQUAL_INT(96, (int)fake_box(ring).w);
    TEST_ASSERT_EQUAL_INT(6, (int)fake_ring_thickness(ring));
    TEST_ASSERT_EQUAL_INT(75, (int)fake_ring_percent(ring));

    /* The badge rides the first row of a three-row stack. */
    TEST_ASSERT_EQUAL_INT((int)ui_place_row(0, 3).y, (int)fake_box(badge).y);
    TEST_ASSERT_EQUAL_STRING("OK", fake_text(badge));

    TEST_ASSERT_EQUAL_INT((int)UI_BAR_W, (int)fake_box(pill).w);
    TEST_ASSERT_EQUAL_INT((int)UI_BAR_H, (int)fake_box(pill).h);
    TEST_ASSERT_TRUE(ui_place_fits(fake_box(pill)));
}

/* The page index and the footer are different texts and must not share an
 * anchor: on the panel they printed on top of each other (2026-11-25). */
void test_index_and_footer_are_separate_labels(void)
{
    const fake_obj *index;
    const fake_obj *hint;

    flow_boot();

    index = fake_find(FAKE_INDEX);
    hint = fake_find(FAKE_HINT);
    TEST_ASSERT_NOT_NULL(index);
    TEST_ASSERT_NOT_NULL(hint);
    TEST_ASSERT_EQUAL_STRING("1/3", fake_text(index));
    TEST_ASSERT_EQUAL_STRING("select to step", fake_text(hint));
    TEST_ASSERT_TRUE(index != hint);
}

enum {
    ASYNC_OBJECT = 0,
    ASYNC_TIMER,
    ASYNC_TASK,
    ASYNC_RESOURCE_COUNT,
    ASYNC_PAGE_COUNT = 2,
    ASYNC_TIMEOUT_MS = 100,
    ASYNC_SWITCH_ROUNDS = 1000
};

typedef struct {
    uint32_t generation;
    uint32_t handles[ASYNC_RESOURCE_COUNT];
    int release_order[ASYNC_RESOURCE_COUNT];
    int release_count;
    int prepare_calls;
    int stop_calls;
    int reclaim_calls;
    int event_calls;
    int worker_reads;
    int post_failures;
    int fail_prepare_at;
    int fail_reclaim_at;
    bool reject_stop;
    bool stop_requested;
    bool worker_stopped;
    bool published;
    bool completion_pending;
    bool without_worker;
    bool try_reentry;
} async_fixture_t;

static async_fixture_t g_async[ASYNC_PAGE_COUNT];
static int g_async_live[ASYNC_RESOURCE_COUNT];
static bool g_queue_blocked;
static bool g_completion_queued;
static uint32_t g_queued_generation;
static int g_rejected_data;

static void async_assert_bind_rejected(void)
{
    const ui_page_runtime_t before = g_host;

    TEST_ASSERT_FALSE(ui_page_runtime_bind(&g_host, NULL, 0u));
    TEST_ASSERT_EQUAL_MEMORY(&before, &g_host, sizeof(before));
    if (g_host.in_callback)
    {
        ui_page_bind(&g_host, NULL, 0u);
        TEST_ASSERT_EQUAL_MEMORY(&before, &g_host, sizeof(before));
    }
}

static void async_try_reentry(async_fixture_t *fixture)
{
    ui_page_state_t state = g_host.state;
    uint32_t generation = g_host.generation;

    if (!fixture->try_reentry)
    {
        return;
    }
    async_assert_bind_rejected();
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(&g_host, 999u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_handle(&g_host, UI_EV_SELECT, 999u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(&g_host, 999u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_poll(&g_host, 999u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_stop_complete(&g_host, generation, 999u));
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, NULL, ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_INT(state, g_host.state);
    TEST_ASSERT_EQUAL_UINT32(generation, g_host.generation);
}

static bool async_prepare(void *context, uint32_t generation)
{
    async_fixture_t *fixture = context;
    int resource;

    TEST_ASSERT_NULL(ui_page_current(&g_host));
    TEST_ASSERT_FALSE(ui_page_generation_is_active(&g_host, generation));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STARTING, g_host.state);
    TEST_ASSERT_TRUE(g_host.in_callback);
    for (resource = 0; resource < ASYNC_RESOURCE_COUNT; resource++)
    {
        TEST_ASSERT_EQUAL_INT(0, g_async_live[resource]);
    }

    fixture->generation = generation;
    fixture->prepare_calls++;
    fixture->stop_requested = false;
    fixture->worker_stopped = false;
    fixture->published = false;
    fixture->release_count = 0;
    async_try_reentry(fixture);
    for (resource = 0; resource < ASYNC_RESOURCE_COUNT; resource++)
    {
        if (fixture->fail_prepare_at == resource + 1)
        {
            return false;
        }
        if ((resource == ASYNC_TASK) && fixture->without_worker)
        {
            continue;
        }
        TEST_ASSERT_EQUAL_UINT32(0u, fixture->handles[resource]);
        fixture->handles[resource] = generation;
        g_async_live[resource]++;
    }
    if (fixture->fail_prepare_at == ASYNC_RESOURCE_COUNT + 1)
    {
        return false;
    }
    fixture->published = true;
    return true;
}

static bool async_request_stop(void *context, uint32_t generation)
{
    async_fixture_t *fixture = context;

    TEST_ASSERT_EQUAL_UINT32(fixture->generation, generation);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_TRUE(g_host.in_callback);
    fixture->stop_calls++;
    async_try_reentry(fixture);
    if (fixture->reject_stop)
    {
        return false;
    }
    fixture->stop_requested = true;
    return true;
}

static bool async_reclaim(void *context, uint32_t generation)
{
    async_fixture_t *fixture = context;
    int resource;

    TEST_ASSERT_EQUAL_UINT32(fixture->generation, generation);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_TRUE(g_host.stop_confirmed);
    TEST_ASSERT_TRUE(g_host.in_callback);
    TEST_ASSERT_TRUE(fixture->worker_stopped ||
                     (fixture->handles[ASYNC_TASK] == 0u));
    fixture->reclaim_calls++;
    fixture->published = false;
    async_try_reentry(fixture);
    for (resource = ASYNC_RESOURCE_COUNT - 1; resource >= 0; resource--)
    {
        if (fixture->handles[resource] == 0u)
        {
            continue;
        }
        if (fixture->fail_reclaim_at == resource + 1)
        {
            return false;
        }
        fixture->handles[resource] = 0u;
        g_async_live[resource]--;
        TEST_ASSERT_TRUE(fixture->release_count < ASYNC_RESOURCE_COUNT);
        fixture->release_order[fixture->release_count++] = resource + 1;
    }
    return true;
}

static bool async_event(ui_event_t ev)
{
    (void)ev;
    TEST_ASSERT_EQUAL_INT(UI_PAGE_ACTIVE, g_host.state);
    TEST_ASSERT_TRUE(g_host.active < ASYNC_PAGE_COUNT);
    TEST_ASSERT_TRUE(g_host.in_callback);
    g_async[g_host.active].event_calls++;
    async_try_reentry(&g_async[g_host.active]);
    return false;
}

static void async_legacy_enter(void)
{
    async_assert_bind_rejected();
    TEST_ASSERT_NOT_NULL(ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_ACTIVE, g_host.state);
    child_enter();
}

static void async_legacy_exit(void)
{
    async_assert_bind_rejected();
    child_exit();
}

static const ui_page_t g_async_pages[] = {
    {"async-root", async_legacy_enter, async_legacy_exit, async_event},
    {"async-child", async_legacy_enter, async_legacy_exit, async_event},
};

static const ui_page_t *const g_async_table[] = {
    &g_async_pages[0], &g_async_pages[1],
};

static ui_page_lifecycle_t g_async_lifecycles[ASYNC_PAGE_COUNT];
static const ui_page_lifecycle_t *const g_async_adapters[] = {
    &g_async_lifecycles[0], &g_async_lifecycles[1],
};

static void async_reset(void)
{
    int index;

    flow_reset();
    memset(g_async, 0, sizeof(g_async));
    memset(g_async_live, 0, sizeof(g_async_live));
    g_queue_blocked = false;
    g_completion_queued = false;
    g_queued_generation = 0u;
    g_rejected_data = 0;
    for (index = 0; index < ASYNC_PAGE_COUNT; index++)
    {
        const ui_page_lifecycle_t lifecycle = {
            UI_PAGE_LIFECYCLE_VERSION, &g_async[index], async_prepare,
            async_request_stop, async_reclaim, ASYNC_TIMEOUT_MS
        };
        g_async_lifecycles[index] = lifecycle;
    }
    ui_page_bind(&g_host, g_async_table, UI_PAGE_COUNT_OF(g_async_table));
    TEST_ASSERT_TRUE(ui_page_set_lifecycles(&g_host, g_async_adapters,
                     ASYNC_PAGE_COUNT));
}

static void async_boot(void)
{
    async_reset();
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 100u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_ACTIVE, g_host.state);
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
}

static bool async_post_completion(async_fixture_t *fixture)
{
    if (!fixture->completion_pending)
    {
        return false;
    }
    if (g_queue_blocked || g_completion_queued)
    {
        fixture->post_failures++;
        return false;
    }
    g_queued_generation = fixture->generation;
    g_completion_queued = true;
    fixture->completion_pending = false;
    return true;
}

static bool async_worker_complete(async_fixture_t *fixture)
{
    TEST_ASSERT_TRUE(fixture->stop_requested);
    fixture->worker_stopped = true;
    fixture->completion_pending = true;
    return async_post_completion(fixture);
}

static ui_nav_action_t async_dispatch(uint32_t now_ms)
{
    uint32_t generation = g_queued_generation;

    TEST_ASSERT_TRUE(g_completion_queued);
    g_completion_queued = false;
    return ui_page_stop_complete(&g_host, generation, now_ms);
}

static void async_assert_live(int expected)
{
    int resource;

    for (resource = 0; resource < ASYNC_RESOURCE_COUNT; resource++)
    {
        TEST_ASSERT_EQUAL_INT(expected, g_async_live[resource]);
    }
}

static void async_deliver_data(uint32_t generation)
{
    if (!ui_page_generation_is_active(&g_host, generation))
    {
        g_rejected_data++;
        return;
    }
    TEST_ASSERT_EQUAL_UINT32(generation,
                             g_async[g_host.active].handles[ASYNC_OBJECT]);
    g_async[g_host.active].worker_reads++;
}

void test_async_stop_waits_for_owner_dispatch_before_reclaim(void)
{
    uint32_t generation;
    char label[8];

    async_boot();
    generation = g_host.generation;
    async_deliver_data(generation);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].worker_reads);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_EQUAL_PTR(&g_async_pages[0], ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.active);
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&g_host.nav));
    TEST_ASSERT_EQUAL_UINT(3u, ui_page_label(&g_host, label, sizeof(label)));
    TEST_ASSERT_EQUAL_STRING("1/2", label);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].stop_calls);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_INT(0, g_async[1].prepare_calls);
    TEST_ASSERT_FALSE(ui_page_generation_is_active(&g_host, generation));
    async_assert_live(1);
    TEST_ASSERT_EQUAL_UINT32(generation, g_async[0].handles[ASYNC_OBJECT]);

    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].reclaim_calls);
    async_assert_live(1);
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(201u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_ACTIVE, g_host.state);
    TEST_ASSERT_EQUAL_PTR(&g_async_pages[1], ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_UINT32(generation + 1u, g_host.generation);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[1].prepare_calls);
    TEST_ASSERT_EQUAL_INT(0, g_enter_count);
    TEST_ASSERT_EQUAL_INT(0, g_exit_count);
    async_assert_live(1);
}

void test_stopping_rejects_repeated_show_back_and_page_input(void)
{
    const ui_event_t events[] = {
        UI_EV_SELECT, UI_EV_BACK, UI_EV_LONG_BACK, UI_EV_TAP,
        UI_EV_SWIPE_LEFT, UI_EV_SWIPE_RIGHT
    };
    ui_nav_t nav;
    unsigned int index;

    async_boot();
    nav = g_host.nav;
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    for (index = 0u; index < sizeof(events) / sizeof(events[0]); index++)
    {
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                              ui_page_handle(&g_host, events[index], 201u));
    }
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(&g_host, 202u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(&g_host, 203u));
    TEST_ASSERT_EQUAL_MEMORY(&nav, &g_host.nav, sizeof(nav));
    TEST_ASSERT_EQUAL_UINT32(8u, g_host.rejected_inputs);
    TEST_ASSERT_EQUAL_UINT32(200u, g_host.last_input_ms);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].event_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].stop_calls);
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_index(&g_host.pending_nav));
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(204u));
    TEST_ASSERT_EQUAL_UINT8(1u, g_host.active);
}

void test_repeated_root_show_preserves_legacy_and_async_resources(void)
{
    uint32_t generation;

    flow_boot();
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(1, g_enter_count);
    TEST_ASSERT_EQUAL_INT(0, g_exit_count);
    TEST_ASSERT_EQUAL_INT(9, fake_live_count());

    async_boot();
    generation = g_host.generation;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(&g_host, 200u));
    TEST_ASSERT_EQUAL_UINT32(generation, g_host.generation);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].prepare_calls);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].stop_calls);
    async_assert_live(1);
}

void test_async_leave_is_reported_only_after_confirmation(void)
{
    uint32_t generation;

    async_boot();
    generation = g_host.generation;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_LONG_BACK, 200u));
    TEST_ASSERT_NOT_NULL(ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, g_host.pending_action);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, async_dispatch(201u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
    TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, g_host.owner);
    TEST_ASSERT_NULL(ui_page_current(&g_host));
    async_assert_live(0);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_SELECT, 202u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_UINT32(generation + 1u, g_host.generation);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_stop_complete(&g_host, generation, 203u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_ACTIVE, g_host.state);
    async_assert_live(1);
}

void test_async_back_and_start_commit_navigation_after_reclaim(void)
{
    char label[8];

    async_boot();
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(201u));
    TEST_ASSERT_EQUAL_UINT8(2u, ui_nav_depth(&g_host.nav));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_BACK, 210u));
    TEST_ASSERT_EQUAL_UINT8(1u, g_host.active);
    TEST_ASSERT_EQUAL_UINT8(2u, ui_nav_depth(&g_host.nav));
    TEST_ASSERT_EQUAL_UINT(3u, ui_page_label(&g_host, label, sizeof(label)));
    TEST_ASSERT_EQUAL_STRING("2/2", label);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[1]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(211u));
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.active);
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&g_host.nav));

    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 220u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(221u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(&g_host, 230u));
    TEST_ASSERT_EQUAL_UINT8(1u, g_host.active);
    TEST_ASSERT_EQUAL_UINT8(2u, ui_nav_depth(&g_host.nav));
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[1]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(231u));
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.active);
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&g_host.nav));
}

void test_stop_timeout_retains_ownership_and_retries_same_generation(void)
{
    uint32_t generation;

    async_boot();
    generation = g_host.generation;
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_poll(&g_host, 299u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_poll(&g_host, 300u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_STOP_TIMEOUT, g_host.failure);
    TEST_ASSERT_EQUAL_UINT32(1u, g_host.stop_timeouts);
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
    TEST_ASSERT_EQUAL_PTR(&g_async_pages[0], ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_INT(0, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_INT(0, g_async[1].prepare_calls);
    async_assert_live(1);
    (void)ui_page_poll(&g_host, 301u);
    TEST_ASSERT_EQUAL_UINT32(1u, g_host.stop_timeouts);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_BACK, 302u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(&g_host, 310u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_EQUAL_UINT32(generation, g_host.generation);
    TEST_ASSERT_EQUAL_INT(2, g_async[0].stop_calls);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(311u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_NONE, g_host.failure);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
}

void test_late_confirmation_requires_explicit_recovery(void)
{
    async_boot();
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(300u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
    TEST_ASSERT_TRUE(g_host.stop_confirmed);
    TEST_ASSERT_EQUAL_UINT32(1u, g_host.stop_timeouts);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_INT(0, g_async[1].prepare_calls);
    async_assert_live(1);
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_retry_stop(&g_host, 301u));
    TEST_ASSERT_EQUAL_INT(1, g_async[0].stop_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[1].prepare_calls);
}

void test_rejected_stop_request_is_counted_and_retryable(void)
{
    uint32_t generation;

    async_boot();
    generation = g_host.generation;
    g_async[0].reject_stop = true;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_STOP_REQUEST, g_host.failure);
    TEST_ASSERT_EQUAL_UINT32(1u, g_host.stop_request_failures);
    TEST_ASSERT_FALSE(g_async[0].stop_requested);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].reclaim_calls);
    async_assert_live(1);
    g_async[0].reject_stop = false;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(&g_host, 201u));
    TEST_ASSERT_EQUAL_UINT32(generation, g_host.generation);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(202u));
    TEST_ASSERT_EQUAL_INT(2, g_async[0].stop_calls);
}

void test_full_completion_queue_keeps_event_and_ownership_for_retry(void)
{
    async_boot();
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    g_completion_queued = true;
    g_queued_generation = 0u;
    TEST_ASSERT_FALSE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_TRUE(g_async[0].completion_pending);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].post_failures);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].reclaim_calls);
    async_assert_live(1);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_poll(&g_host, 300u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(301u));
    TEST_ASSERT_TRUE(async_post_completion(&g_async[0]));
    TEST_ASSERT_FALSE(g_async[0].completion_pending);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(302u));
    TEST_ASSERT_TRUE(g_host.stop_confirmed);
    TEST_ASSERT_EQUAL_INT(0, g_async[1].prepare_calls);
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_retry_stop(&g_host, 303u));
    TEST_ASSERT_EQUAL_INT(1, g_async[0].stop_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
}

void test_stale_and_duplicate_confirmations_cannot_stop_next_generation(void)
{
    uint32_t first;
    uint32_t second;

    async_boot();
    first = g_host.generation;
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_stop_complete(&g_host, 0u, 201u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_stop_complete(&g_host, first + 1u, 201u));
    TEST_ASSERT_EQUAL_INT(0, g_async[0].reclaim_calls);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(202u));
    second = g_host.generation;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_stop_complete(&g_host, first, 203u));
    async_deliver_data(first);
    async_deliver_data(second);
    TEST_ASSERT_EQUAL_INT(1, g_rejected_data);
    TEST_ASSERT_EQUAL_INT(1, g_async[1].worker_reads);
    (void)ui_page_handle(&g_host, UI_EV_BACK, 210u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_stop_complete(&g_host, first, 211u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_EQUAL_UINT8(1u, g_host.owner);
    TEST_ASSERT_EQUAL_INT(0, g_async[1].reclaim_calls);
    async_deliver_data(second);
    TEST_ASSERT_EQUAL_INT(2, g_rejected_data);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[1]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(212u));
    TEST_ASSERT_EQUAL_UINT32(second + 1u, g_host.generation);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_stop_complete(&g_host, second, 213u));
    TEST_ASSERT_EQUAL_UINT32(5u, g_host.stale_confirmations);
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.active);
    async_assert_live(1);
}

void test_prepare_failure_at_every_acquisition_rolls_back_before_retry(void)
{
    int failure;
    int resource;

    for (failure = 1; failure <= ASYNC_RESOURCE_COUNT + 1; failure++)
    {
        async_reset();
        g_async[0].fail_prepare_at = failure;
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(&g_host, 200u));
        TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
        TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_INIT, g_host.failure);
        TEST_ASSERT_TRUE(g_host.init_failed);
        TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, g_host.active);
        TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
        TEST_ASSERT_NULL(ui_page_current(&g_host));
        TEST_ASSERT_FALSE(g_async[0].published);
        TEST_ASSERT_FALSE(ui_page_generation_is_active(&g_host, g_host.generation));
        TEST_ASSERT_EQUAL_INT(0, g_async[1].prepare_calls);
        for (resource = 0; resource < ASYNC_RESOURCE_COUNT; resource++)
        {
            TEST_ASSERT_EQUAL_INT((resource + 1 < failure) ? 1 : 0,
                                  g_async_live[resource]);
        }
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(201u));
        TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
        TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_INIT, g_host.failure);
        TEST_ASSERT_NULL(ui_page_current(&g_host));
        TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, g_host.owner);
        async_assert_live(0);
        TEST_ASSERT_EQUAL_INT(failure - 1, g_async[0].release_count);
        for (resource = 0; resource < failure - 1; resource++)
        {
            TEST_ASSERT_EQUAL_INT(failure - 1 - resource,
                                  g_async[0].release_order[resource]);
        }

        g_async[0].fail_prepare_at = 0;
        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 300u));
        TEST_ASSERT_EQUAL_UINT32(2u, g_host.generation);
        TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_NONE, g_host.failure);
        TEST_ASSERT_TRUE(g_async[0].published);
        async_assert_live(1);
        (void)ui_page_handle(&g_host, UI_EV_LONG_BACK, 310u);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, async_dispatch(311u));
        async_assert_live(0);
    }
}

void test_failed_prepare_cleanup_failure_stays_unpublished_until_retry(void)
{
    async_reset();
    g_async[0].fail_prepare_at = ASYNC_RESOURCE_COUNT + 1;
    g_async[0].fail_reclaim_at = ASYNC_TIMER + 1;
    (void)ui_page_start_at(&g_host, 200u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(201u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_RECLAIM, g_host.failure);
    TEST_ASSERT_TRUE(g_host.stop_confirmed);
    TEST_ASSERT_TRUE(g_host.init_failed);
    TEST_ASSERT_NULL(ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
    TEST_ASSERT_EQUAL_INT(1, g_async_live[ASYNC_OBJECT]);
    TEST_ASSERT_EQUAL_INT(1, g_async_live[ASYNC_TIMER]);
    TEST_ASSERT_EQUAL_INT(0, g_async_live[ASYNC_TASK]);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(1, g_async[0].prepare_calls);
    g_async[0].fail_reclaim_at = 0;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(&g_host, 202u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_INIT, g_host.failure);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].stop_calls);
    TEST_ASSERT_EQUAL_INT(2, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_UINT32(1u, g_host.reclaim_failures);
    async_assert_live(0);
    g_async[0].fail_prepare_at = 0;
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 203u));
    TEST_ASSERT_TRUE(g_async[0].published);
}

void test_each_reclaim_failure_retains_destination_and_retries_cleanup_only(void)
{
    int failure;
    int resource;

    for (failure = 1; failure <= ASYNC_RESOURCE_COUNT; failure++)
    {
        async_boot();
        g_async[0].fail_reclaim_at = failure;
        (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(201u));
        TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
        TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_RECLAIM, g_host.failure);
        TEST_ASSERT_TRUE(g_host.stop_confirmed);
        TEST_ASSERT_EQUAL_UINT8(0u, g_host.active);
        TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
        TEST_ASSERT_EQUAL_UINT8(0u, ui_nav_index(&g_host.nav));
        TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_index(&g_host.pending_nav));
        TEST_ASSERT_EQUAL_INT(0, g_async[1].prepare_calls);
        TEST_ASSERT_FALSE(ui_page_generation_is_active(&g_host, g_host.generation));
        for (resource = 0; resource < ASYNC_RESOURCE_COUNT; resource++)
        {
            TEST_ASSERT_EQUAL_INT((resource + 1 <= failure) ? 1 : 0,
                                  g_async_live[resource]);
        }
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                              ui_page_stop_complete(&g_host, g_host.generation, 202u));
        TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
        g_async[0].fail_reclaim_at = 0;
        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_retry_stop(&g_host, 203u));
        TEST_ASSERT_EQUAL_INT(1, g_async[0].stop_calls);
        TEST_ASSERT_EQUAL_INT(2, g_async[0].reclaim_calls);
        TEST_ASSERT_EQUAL_INT(ASYNC_RESOURCE_COUNT, g_async[0].release_count);
        for (resource = 0; resource < ASYNC_RESOURCE_COUNT; resource++)
        {
            TEST_ASSERT_EQUAL_INT(ASYNC_RESOURCE_COUNT - resource,
                                  g_async[0].release_order[resource]);
        }
        TEST_ASSERT_EQUAL_UINT8(1u, g_host.active);
        async_assert_live(1);
    }
}

void test_failed_prepare_stop_timeout_keeps_partial_owner_for_recovery(void)
{
    async_reset();
    g_async[0].fail_prepare_at = ASYNC_TASK + 1;
    (void)ui_page_start_at(&g_host, 200u);
    (void)ui_page_poll(&g_host, 300u);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
    TEST_ASSERT_TRUE(g_host.init_failed);
    TEST_ASSERT_NULL(ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
    TEST_ASSERT_EQUAL_INT(1, g_async_live[ASYNC_OBJECT]);
    TEST_ASSERT_EQUAL_INT(1, g_async_live[ASYNC_TIMER]);
    TEST_ASSERT_EQUAL_INT(0, g_async_live[ASYNC_TASK]);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(&g_host, 301u));
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(302u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_INIT, g_host.failure);
    TEST_ASSERT_EQUAL_INT(0, g_async[1].prepare_calls);
    async_assert_live(0);
}

void test_fallible_sync_adapter_rolls_back_without_waiting_for_worker(void)
{
    async_reset();
    g_async[0].without_worker = true;
    g_async[0].fail_prepare_at = ASYNC_RESOURCE_COUNT + 1;
    g_async_lifecycles[0].request_stop = NULL;
    g_async_lifecycles[0].stop_timeout_ms = 0u;
    TEST_ASSERT_TRUE(ui_page_set_lifecycles(&g_host, g_async_adapters,
                     ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(&g_host, 200u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_INIT, g_host.failure);
    TEST_ASSERT_NULL(ui_page_current(&g_host));
    TEST_ASSERT_EQUAL_INT(0, g_async[0].stop_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_INT(2, g_async[0].release_count);
    TEST_ASSERT_EQUAL_INT(ASYNC_TIMER + 1, g_async[0].release_order[0]);
    TEST_ASSERT_EQUAL_INT(ASYNC_OBJECT + 1, g_async[0].release_order[1]);
    async_assert_live(0);
}

static bool legacy_request_stop(void *context, uint32_t generation)
{
    async_fixture_t *fixture = context;

    fixture->generation = generation;
    fixture->stop_calls++;
    fixture->stop_requested = true;
    return true;
}

void test_stop_only_adapter_defers_existing_exit_and_preserves_enter(void)
{
    async_reset();
    g_async_lifecycles[0].prepare = NULL;
    g_async_lifecycles[0].reclaim = NULL;
    g_async_lifecycles[0].request_stop = legacy_request_stop;
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 100u));
    TEST_ASSERT_EQUAL_INT(1, g_enter_count);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].prepare_calls);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u));
    TEST_ASSERT_EQUAL_INT(0, g_exit_count);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(201u));
    TEST_ASSERT_EQUAL_INT(1, g_exit_count);
    TEST_ASSERT_EQUAL_INT(1, g_async[1].prepare_calls);
}

void test_lifecycle_validation_is_atomic_and_rejects_active_reconfiguration(void)
{
    ui_page_lifecycle_t invalid;
    const ui_page_lifecycle_t *candidate[ASYNC_PAGE_COUNT];

    async_reset();
    invalid = g_async_lifecycles[1];
    candidate[0] = &g_async_lifecycles[0];
    candidate[1] = &invalid;
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, candidate, 1u));
    invalid.version++;
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, candidate, ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_PTR(g_async_adapters, g_host.lifecycles);
    invalid.version = UI_PAGE_LIFECYCLE_VERSION;
    invalid.stop_timeout_ms = 0u;
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, candidate, ASYNC_PAGE_COUNT));
    invalid.stop_timeout_ms = UI_PAGE_STOP_TIMEOUT_MAX_MS + 1u;
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, candidate, ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_PTR(g_async_adapters, g_host.lifecycles);
    TEST_ASSERT_TRUE(ui_page_set_lifecycles(&g_host, NULL, ASYNC_PAGE_COUNT));
    TEST_ASSERT_NULL(g_host.lifecycles);
    TEST_ASSERT_TRUE(ui_page_set_lifecycles(&g_host, g_async_adapters,
                     ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start(&g_host));
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, NULL, ASYNC_PAGE_COUNT));
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, NULL, ASYNC_PAGE_COUNT));
    (void)ui_page_poll(&g_host, 300u);
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, NULL, ASYNC_PAGE_COUNT));
}

void test_stop_timeout_survives_tick_wrap(void)
{
    async_reset();
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW,
                          ui_page_start_at(&g_host, UINT32_MAX - 50u));
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, UINT32_MAX - 40u);
    (void)ui_page_poll(&g_host, 58u);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    (void)ui_page_poll(&g_host, 59u);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOP_FAILED, g_host.state);
    TEST_ASSERT_EQUAL_UINT32(1u, g_host.stop_timeouts);
    (void)ui_page_retry_stop(&g_host, 60u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(61u));
}

void test_generation_exhaustion_cannot_alias_an_earlier_page(void)
{
    async_reset();
    g_host.generation = UINT32_MAX - 1u;
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 100u));
    TEST_ASSERT_EQUAL_UINT32(UINT32_MAX, g_host.generation);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_GENERATION_EXHAUSTED, g_host.failure);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_ACTIVE, g_host.state);
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.owner);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].stop_calls);
    (void)ui_page_handle(&g_host, UI_EV_LONG_BACK, 201u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, async_dispatch(202u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(&g_host, 203u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_GENERATION_EXHAUSTED, g_host.failure);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
    TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, g_host.owner);
    TEST_ASSERT_EQUAL_UINT32(UINT32_MAX, g_host.generation);
    async_assert_live(0);
    TEST_ASSERT_TRUE(ui_page_runtime_bind(&g_host, g_async_table, ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_UINT32(UINT32_MAX, g_host.generation);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_GENERATION_EXHAUSTED, g_host.failure);
}

void test_callback_reentry_cannot_duplicate_ownership(void)
{
    async_reset();
    g_async[0].try_reentry = true;
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 100u));
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(201u));
    TEST_ASSERT_EQUAL_UINT32(8u, g_host.rejected_inputs);
    TEST_ASSERT_EQUAL_UINT32(4u, g_host.stale_confirmations);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].prepare_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].stop_calls);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_UINT32(2u, g_host.generation);
    async_assert_live(1);
}

void test_null_hosts_and_missing_pages_do_not_publish_or_exit(void)
{
    const ui_page_t *const missing_root[] = {NULL, &g_async_pages[1]};
    const ui_page_t *const missing_next[] = {&g_async_pages[0], NULL};

    ui_page_bind(NULL, NULL, 0u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(NULL));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start_at(NULL, 100u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_handle(NULL, UI_EV_BACK, 100u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_poll(NULL, 100u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_stop_complete(NULL, 1u, 100u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(NULL, 100u));
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(NULL, NULL, 0u));
    TEST_ASSERT_FALSE(ui_page_generation_is_active(NULL, 1u));
    TEST_ASSERT_NULL(ui_page_current(NULL));
    async_reset();
    ui_page_bind(&g_host, NULL, 2u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    ui_page_bind(&g_host, missing_root, 2u);
    TEST_ASSERT_FALSE(ui_page_set_lifecycles(&g_host, g_async_adapters, 2u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_UINT32(0u, g_host.generation);
    TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, g_host.owner);
    ui_page_bind(&g_host, missing_next, 2u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u));
    TEST_ASSERT_EQUAL_UINT8(0u, g_host.active);
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&g_host.nav));
    TEST_ASSERT_EQUAL_INT(0, g_exit_count);
}

void test_target_prepare_failure_cancels_show_and_recovers_explicitly(void)
{
    int failure;
    uint32_t previous;

    for (failure = 1; failure <= ASYNC_RESOURCE_COUNT + 1; failure++)
    {
        async_boot();
        previous = g_host.generation;
        g_async[1].fail_prepare_at = failure;
        (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(201u));
        TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
        TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_INIT, g_host.failure);
        TEST_ASSERT_EQUAL_UINT8(1u, g_host.owner);
        TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, g_host.active);
        TEST_ASSERT_NULL(ui_page_current(&g_host));
        TEST_ASSERT_FALSE(g_async[1].published);
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, g_host.pending_action);
        TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
        TEST_ASSERT_EQUAL_INT(1, g_async[1].stop_calls);
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                              ui_page_stop_complete(&g_host, previous, 202u));
        TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[1]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(203u));
        TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
        TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_INIT, g_host.failure);
        async_assert_live(0);

        g_async[1].fail_prepare_at = 0;
        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 210u));
        (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 211u);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(212u));
        TEST_ASSERT_EQUAL_UINT8(1u, g_host.active);
        TEST_ASSERT_EQUAL_UINT32(4u, g_host.generation);
        TEST_ASSERT_TRUE(g_async[1].published);
        TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_NONE, g_host.failure);
        async_assert_live(1);
    }
}

void test_same_page_navigation_changes_stack_without_restarting_resources(void)
{
    uint32_t generation;

    async_reset();
    ui_page_bind(&g_host, g_async_table, 1u);
    TEST_ASSERT_TRUE(ui_page_set_lifecycles(&g_host, g_async_adapters, 1u));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, 100u));
    generation = g_host.generation;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_SELECT, 200u));
    TEST_ASSERT_EQUAL_UINT8(2u, ui_nav_depth(&g_host.nav));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_handle(&g_host, UI_EV_BACK, 201u));
    TEST_ASSERT_EQUAL_UINT8(1u, ui_nav_depth(&g_host.nav));
    TEST_ASSERT_EQUAL_UINT32(generation, g_host.generation);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].prepare_calls);
    TEST_ASSERT_EQUAL_INT(0, g_async[0].stop_calls);
    async_assert_live(1);
    (void)ui_page_handle(&g_host, UI_EV_LONG_BACK, 202u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, async_dispatch(203u));
    async_assert_live(0);
}

void test_nav_action_values_preserve_legacy_and_async_completion_results(void)
{
    TEST_ASSERT_EQUAL_INT(0, UI_NAV_NONE);
    TEST_ASSERT_EQUAL_INT(1, UI_NAV_SHOW);
    TEST_ASSERT_EQUAL_INT(2, UI_NAV_LEAVE);
    flow_boot();
    TEST_ASSERT_EQUAL_INT(0, ui_page_handle(&g_host, UI_EV_SELECT, 100u));
    TEST_ASSERT_EQUAL_INT(1, ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 101u));
    TEST_ASSERT_EQUAL_INT(1, ui_page_handle(&g_host, UI_EV_LONG_BACK, 102u));
    TEST_ASSERT_EQUAL_INT(2, ui_page_handle(&g_host, UI_EV_LONG_BACK, 103u));
    async_boot();
    TEST_ASSERT_EQUAL_INT(0, ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u));
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(1, async_dispatch(201u));
    TEST_ASSERT_EQUAL_INT(0, ui_page_handle(&g_host, UI_EV_LONG_BACK, 202u));
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[1]));
    TEST_ASSERT_EQUAL_INT(1, async_dispatch(203u));
    TEST_ASSERT_EQUAL_INT(0, ui_page_handle(&g_host, UI_EV_LONG_BACK, 204u));
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(2, async_dispatch(205u));
    async_assert_live(0);
}

void test_runtime_bind_rejects_every_state_that_still_owns_resources(void)
{
    async_boot();
    async_assert_bind_rejected();
    (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, 200u);
    async_assert_bind_rejected();
    (void)ui_page_poll(&g_host, 300u);
    async_assert_bind_rejected();
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, async_dispatch(301u));
    async_assert_bind_rejected();
    g_async[0].fail_reclaim_at = ASYNC_TIMER + 1;
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE, ui_page_retry_stop(&g_host, 302u));
    async_assert_bind_rejected();
    TEST_ASSERT_EQUAL_INT(UI_PAGE_FAILURE_RECLAIM, g_host.failure);
    g_async[0].fail_reclaim_at = 0;
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_retry_stop(&g_host, 303u));
    TEST_ASSERT_EQUAL_UINT8(1u, g_host.owner);
    async_assert_bind_rejected();
}

void test_idle_runtime_bind_preserves_generation_and_ignores_old_confirmations(void)
{
    uint32_t generation;

    async_boot();
    (void)ui_page_handle(&g_host, UI_EV_LONG_BACK, 200u);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, async_dispatch(201u));
    generation = g_host.generation;
    TEST_ASSERT_TRUE(ui_page_runtime_bind(&g_host, g_async_table, ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_UINT32(generation, g_host.generation);
    TEST_ASSERT_EQUAL_UINT32(201u, g_host.clock_ms);
    TEST_ASSERT_NULL(g_host.lifecycles);
    TEST_ASSERT_TRUE(ui_page_set_lifecycles(&g_host, g_async_adapters,
                     ASYNC_PAGE_COUNT));
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_UINT32(generation + 1u, g_host.generation);
    (void)ui_page_handle(&g_host, UI_EV_LONG_BACK, 202u);
    TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                          ui_page_stop_complete(&g_host, generation, 203u));
    TEST_ASSERT_EQUAL_INT(UI_PAGE_STOPPING, g_host.state);
    TEST_ASSERT_EQUAL_INT(1, g_async[0].reclaim_calls);
    TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, async_dispatch(204u));
    async_assert_live(0);
}

void test_legacy_bind_cannot_reset_runtime_inside_enter_or_exit(void)
{
    async_reset();
    ui_page_bind(&g_host, g_async_table, ASYNC_PAGE_COUNT);
    TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start(&g_host));
    TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE,
                          ui_page_handle(&g_host, UI_EV_LONG_BACK, 200u));
    TEST_ASSERT_EQUAL_INT(1, g_enter_count);
    TEST_ASSERT_EQUAL_INT(1, g_exit_count);
    TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
    TEST_ASSERT_TRUE(ui_page_runtime_bind(&g_host, g_async_table, ASYNC_PAGE_COUNT));
}

void test_one_thousand_async_round_trips_restore_all_fake_resources(void)
{
    uint32_t round;

    async_reset();
    for (round = 0u; round < ASYNC_SWITCH_ROUNDS; round++)
    {
        uint32_t now_ms = 100u + round * 10u;
        uint32_t first;

        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, ui_page_start_at(&g_host, now_ms));
        first = g_host.generation;
        (void)ui_page_handle(&g_host, UI_EV_SWIPE_LEFT, now_ms + 1u);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(now_ms + 2u));
        async_deliver_data(first);
        (void)ui_page_handle(&g_host, UI_EV_BACK, now_ms + 3u);
        TEST_ASSERT_EQUAL_INT(UI_NAV_NONE,
                              ui_page_stop_complete(&g_host, first, now_ms + 3u));
        TEST_ASSERT_EQUAL_UINT8(1u, g_host.owner);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[1]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_SHOW, async_dispatch(now_ms + 4u));
        (void)ui_page_handle(&g_host, UI_EV_LONG_BACK, now_ms + 5u);
        TEST_ASSERT_TRUE(async_worker_complete(&g_async[0]));
        TEST_ASSERT_EQUAL_INT(UI_NAV_LEAVE, async_dispatch(now_ms + 6u));
        TEST_ASSERT_EQUAL_INT(UI_PAGE_IDLE, g_host.state);
        TEST_ASSERT_NULL(ui_page_current(&g_host));
        TEST_ASSERT_EQUAL_UINT8(UI_PAGE_NONE, g_host.owner);
        TEST_ASSERT_FALSE(g_completion_queued);
        TEST_ASSERT_FALSE(g_async[0].completion_pending);
        TEST_ASSERT_FALSE(g_async[1].completion_pending);
        TEST_ASSERT_FALSE(g_async[0].published);
        TEST_ASSERT_FALSE(g_async[1].published);
        TEST_ASSERT_EQUAL_UINT32((round + 1u) * 3u, g_host.generation);
        async_assert_live(0);
    }
    TEST_ASSERT_EQUAL_INT(ASYNC_SWITCH_ROUNDS * 2, g_async[0].prepare_calls);
    TEST_ASSERT_EQUAL_INT(ASYNC_SWITCH_ROUNDS * 2, g_async[0].reclaim_calls);
    TEST_ASSERT_EQUAL_INT(ASYNC_SWITCH_ROUNDS, g_async[1].prepare_calls);
    TEST_ASSERT_EQUAL_INT(ASYNC_SWITCH_ROUNDS, g_async[1].reclaim_calls);
    TEST_ASSERT_EQUAL_UINT32(ASYNC_SWITCH_ROUNDS, g_host.stale_confirmations);
    TEST_ASSERT_EQUAL_INT(ASYNC_SWITCH_ROUNDS, g_rejected_data);
    TEST_ASSERT_EQUAL_UINT32(0u, g_host.stop_timeouts);
    TEST_ASSERT_EQUAL_UINT32(0u, g_host.reclaim_failures);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_enter_draws_title_metric_bar_hint);
    RUN_TEST(test_leaving_frees_every_widget);
    RUN_TEST(test_select_steps_the_bar_and_marks_complete);
    RUN_TEST(test_long_back_at_root_leaves_the_page_clean);
    RUN_TEST(test_tap_reaches_the_page_and_changes_nothing);
    RUN_TEST(test_shapes_keep_their_boxes_and_the_ring_its_value);
    RUN_TEST(test_index_and_footer_are_separate_labels);
    RUN_TEST(test_async_stop_waits_for_owner_dispatch_before_reclaim);
    RUN_TEST(test_stopping_rejects_repeated_show_back_and_page_input);
    RUN_TEST(test_repeated_root_show_preserves_legacy_and_async_resources);
    RUN_TEST(test_async_leave_is_reported_only_after_confirmation);
    RUN_TEST(test_async_back_and_start_commit_navigation_after_reclaim);
    RUN_TEST(test_stop_timeout_retains_ownership_and_retries_same_generation);
    RUN_TEST(test_late_confirmation_requires_explicit_recovery);
    RUN_TEST(test_rejected_stop_request_is_counted_and_retryable);
    RUN_TEST(test_full_completion_queue_keeps_event_and_ownership_for_retry);
    RUN_TEST(test_stale_and_duplicate_confirmations_cannot_stop_next_generation);
    RUN_TEST(test_prepare_failure_at_every_acquisition_rolls_back_before_retry);
    RUN_TEST(test_failed_prepare_cleanup_failure_stays_unpublished_until_retry);
    RUN_TEST(test_each_reclaim_failure_retains_destination_and_retries_cleanup_only);
    RUN_TEST(test_failed_prepare_stop_timeout_keeps_partial_owner_for_recovery);
    RUN_TEST(test_fallible_sync_adapter_rolls_back_without_waiting_for_worker);
    RUN_TEST(test_stop_only_adapter_defers_existing_exit_and_preserves_enter);
    RUN_TEST(test_lifecycle_validation_is_atomic_and_rejects_active_reconfiguration);
    RUN_TEST(test_stop_timeout_survives_tick_wrap);
    RUN_TEST(test_generation_exhaustion_cannot_alias_an_earlier_page);
    RUN_TEST(test_callback_reentry_cannot_duplicate_ownership);
    RUN_TEST(test_null_hosts_and_missing_pages_do_not_publish_or_exit);
    RUN_TEST(test_target_prepare_failure_cancels_show_and_recovers_explicitly);
    RUN_TEST(test_same_page_navigation_changes_stack_without_restarting_resources);
    RUN_TEST(test_nav_action_values_preserve_legacy_and_async_completion_results);
    RUN_TEST(test_runtime_bind_rejects_every_state_that_still_owns_resources);
    RUN_TEST(test_idle_runtime_bind_preserves_generation_and_ignores_old_confirmations);
    RUN_TEST(test_legacy_bind_cannot_reset_runtime_inside_enter_or_exit);
    RUN_TEST(test_one_thousand_async_round_trips_restore_all_fake_resources);
    return UNITY_END();
}
