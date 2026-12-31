/*
 * ui_page.c - event names and the page host (see ui_page.h and ui_nav.h).
 *
 * The host is the piece that turns "an event arrived" into "the visible page
 * was destroyed and another one was built". It exists so that no page has to
 * know about the page after it: a page answers its own events, and whatever it
 * declines is navigation.
 *
 * Still no LVGL here. The pages draw; the host only calls them in the right
 * order (exit before enter, exactly once per transition), which is the property
 * that keeps the object count from creeping up.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_page.h"

#include <stddef.h>
#include <string.h>

#include "ui_nav.h"

static unsigned int g_callback_depth;

static void ui_page_callback_begin(ui_page_runtime_t *host)
{
    g_callback_depth++;
    host->in_callback = true;
}

static void ui_page_callback_end(ui_page_runtime_t *host)
{
    host->in_callback = false;
    g_callback_depth--;
}

const char *ui_event_name(ui_event_t ev)
{
    switch (ev)
    {
        case UI_EV_SELECT:
            return "SELECT";
        case UI_EV_BACK:
            return "BACK";
        case UI_EV_LONG_BACK:
            return "LONG_BACK";
        case UI_EV_SWIPE_LEFT:
            return "SWIPE_LEFT";
        case UI_EV_SWIPE_RIGHT:
            return "SWIPE_RIGHT";
        case UI_EV_TAP:
            return "TAP";
        default:
            return "UNKNOWN";
    }
}

static const ui_page_t *ui_page_lookup(const ui_page_runtime_t *host,
                                       uint8_t index)
{
    if ((host == NULL) || (host->pages == NULL) || (index >= host->count))
    {
        return NULL;
    }
    return host->pages[index];
}

static const ui_page_lifecycle_t *ui_page_lifecycle(
    const ui_page_runtime_t *host, uint8_t index)
{
    return ((host->lifecycles == NULL) || (index >= host->count))
               ? NULL : host->lifecycles[index];
}

static bool ui_page_ready(ui_page_runtime_t *host)
{
    if (host == NULL)
    {
        return false;
    }
    if (host->in_callback || ((host->state != UI_PAGE_IDLE) &&
                              (host->state != UI_PAGE_ACTIVE)))
    {
        host->rejected_inputs++;
        return false;
    }
    return host->count != 0u;
}

static ui_nav_action_t ui_page_enter(ui_page_runtime_t *host, uint8_t index,
                                     uint32_t now_ms);
static ui_nav_action_t ui_page_request_stop(ui_page_runtime_t *host,
                                            uint32_t now_ms);

static ui_nav_action_t ui_page_finish_stop(ui_page_runtime_t *host,
                                           uint32_t now_ms)
{
    const ui_page_t *page = ui_page_lookup(host, host->owner);
    const ui_page_lifecycle_t *lifecycle = ui_page_lifecycle(host, host->owner);
    ui_nav_action_t action;
    bool reclaimed = true;

    ui_page_callback_begin(host);
    if ((lifecycle != NULL) && (lifecycle->reclaim != NULL))
    {
        reclaimed = lifecycle->reclaim(lifecycle->context, host->generation);
    }
    else if ((page != NULL) && (page->exit != NULL))
    {
        page->exit();
    }
    ui_page_callback_end(host);

    if (!reclaimed)
    {
        host->state = UI_PAGE_STOP_FAILED;
        host->failure = UI_PAGE_FAILURE_RECLAIM;
        host->reclaim_failures++;
        return UI_NAV_NONE;
    }

    host->owner = UI_PAGE_NONE;
    host->active = UI_PAGE_NONE;
    host->state = UI_PAGE_IDLE;
    host->stop_confirmed = false;
    action = host->pending_action;
    host->pending_action = UI_NAV_NONE;
    if (host->init_failed)
    {
        host->failure = UI_PAGE_FAILURE_INIT;
        host->init_failed = false;
        return UI_NAV_NONE;
    }

    host->failure = UI_PAGE_FAILURE_NONE;
    host->nav = host->pending_nav;
    if (action == UI_NAV_SHOW)
    {
        return ui_page_enter(host, ui_nav_index(&host->nav), now_ms);
    }
    return action;
}

static ui_nav_action_t ui_page_request_stop(ui_page_runtime_t *host,
                                            uint32_t now_ms)
{
    const ui_page_lifecycle_t *lifecycle = ui_page_lifecycle(host, host->owner);
    bool accepted;

    host->state = UI_PAGE_STOPPING;
    host->stop_started_ms = now_ms;
    if ((lifecycle == NULL) || (lifecycle->request_stop == NULL))
    {
        host->stop_confirmed = true;
        return ui_page_finish_stop(host, now_ms);
    }

    ui_page_callback_begin(host);
    accepted = lifecycle->request_stop(lifecycle->context, host->generation);
    ui_page_callback_end(host);
    if (!accepted)
    {
        host->state = UI_PAGE_STOP_FAILED;
        host->failure = UI_PAGE_FAILURE_STOP_REQUEST;
        host->stop_request_failures++;
    }
    return UI_NAV_NONE;
}

static ui_nav_action_t ui_page_enter(ui_page_runtime_t *host, uint8_t index,
                                     uint32_t now_ms)
{
    const ui_page_t *page = ui_page_lookup(host, index);
    const ui_page_lifecycle_t *lifecycle = ui_page_lifecycle(host, index);
    bool prepared = true;

    if (page == NULL)
    {
        return UI_NAV_NONE;
    }
    if (host->generation == UINT32_MAX)
    {
        host->failure = UI_PAGE_FAILURE_GENERATION_EXHAUSTED;
        return UI_NAV_NONE;
    }

    host->generation++;
    host->owner = index;
    host->state = UI_PAGE_STARTING;
    host->stop_confirmed = false;
    host->init_failed = false;
    ui_page_callback_begin(host);
    if ((lifecycle != NULL) && (lifecycle->prepare != NULL))
    {
        prepared = lifecycle->prepare(lifecycle->context, host->generation);
    }
    else
    {
        host->active = index;
        host->state = UI_PAGE_ACTIVE;
        if (page->enter != NULL)
        {
            page->enter();
        }
    }
    ui_page_callback_end(host);

    if (!prepared)
    {
        host->failure = UI_PAGE_FAILURE_INIT;
        host->init_failed = true;
        host->pending_action = UI_NAV_NONE;
        return ui_page_request_stop(host, now_ms);
    }

    host->active = index;
    host->state = UI_PAGE_ACTIVE;
    host->failure = UI_PAGE_FAILURE_NONE;
    return UI_NAV_SHOW;
}

static ui_nav_action_t ui_page_show(ui_page_runtime_t *host,
                                    const ui_nav_t *nav,
                                    ui_nav_action_t action, uint32_t now_ms)
{
    if ((action == UI_NAV_SHOW) &&
        (ui_page_lookup(host, ui_nav_index(nav)) == NULL))
    {
        return UI_NAV_NONE;
    }
    if (host->active == UI_PAGE_NONE)
    {
        host->nav = *nav;
        return ui_page_enter(host, ui_nav_index(nav), now_ms);
    }
    if ((action == UI_NAV_SHOW) && (host->active == ui_nav_index(nav)))
    {
        host->nav = *nav;
        return UI_NAV_NONE;
    }
    if ((action == UI_NAV_SHOW) && (host->generation == UINT32_MAX))
    {
        host->failure = UI_PAGE_FAILURE_GENERATION_EXHAUSTED;
        return UI_NAV_NONE;
    }

    host->pending_nav = *nav;
    host->pending_action = action;
    return ui_page_request_stop(host, now_ms);
}

void ui_page_bind(ui_page_runtime_t *host, const ui_page_t *const *pages,
                  uint8_t count)
{
    if ((host == NULL) || (g_callback_depth != 0u))
    {
        return;
    }

    memset(host, 0, sizeof(*host));
    host->pages = pages;
    host->count = (pages == NULL) ? 0u : count;
    host->active = UI_PAGE_NONE;
    host->owner = UI_PAGE_NONE;
    ui_nav_init(&host->nav, host->count);
}

bool ui_page_runtime_bind(ui_page_runtime_t *host,
                          const ui_page_t *const *pages, uint8_t count)
{
    uint32_t generation;
    uint32_t clock_ms;

    if ((host == NULL) || (g_callback_depth != 0u) || host->in_callback ||
        (host->state != UI_PAGE_IDLE) || (host->owner != UI_PAGE_NONE) ||
        (host->active != UI_PAGE_NONE))
    {
        return false;
    }

    generation = host->generation;
    clock_ms = host->clock_ms;
    ui_page_bind(host, pages, count);
    host->generation = generation;
    host->clock_ms = clock_ms;
    return true;
}

ui_nav_action_t ui_page_start(ui_page_runtime_t *host)
{
    return ui_page_start_at(host, (host == NULL) ? 0u : host->clock_ms);
}

ui_nav_action_t ui_page_start_at(ui_page_runtime_t *host, uint32_t now_ms)
{
    ui_nav_t nav;

    if (!ui_page_ready(host))
    {
        return UI_NAV_NONE;
    }

    host->clock_ms = now_ms;
    ui_nav_init(&nav, host->count);
    return ui_page_show(host, &nav, UI_NAV_SHOW, now_ms);
}

ui_nav_action_t ui_page_handle(ui_page_runtime_t *host, ui_event_t ev,
                               uint32_t now_ms)
{
    const ui_page_t *page;
    ui_nav_action_t action;
    ui_nav_t nav;
    bool handled = false;

    if (!ui_page_ready(host) || (host->state != UI_PAGE_ACTIVE))
    {
        return UI_NAV_NONE;
    }

    host->last_input_ms = now_ms;
    host->clock_ms = now_ms;

    /* The page gets first refusal. This is what lets one page treat SELECT as
     * "advance the counter" while the next treats it as "go deeper". */
    page = ui_page_lookup(host, host->active);
    if ((page != NULL) && (page->on_event != NULL))
    {
        ui_page_callback_begin(host);
        handled = page->on_event(ev);
        ui_page_callback_end(host);
    }
    if (handled)
    {
        return UI_NAV_NONE;
    }

    nav = host->nav;
    action = ui_nav_handle(&nav, ev);
    if (action != UI_NAV_NONE)
    {
        return ui_page_show(host, &nav, action, now_ms);
    }
    return action;
}

bool ui_page_set_lifecycles(ui_page_runtime_t *host,
                            const ui_page_lifecycle_t *const *lifecycles,
                            uint8_t count)
{
    uint8_t index;

    if ((host == NULL) || host->in_callback || (host->state != UI_PAGE_IDLE) ||
        (host->owner != UI_PAGE_NONE) || (count != host->count))
    {
        return false;
    }
    for (index = 0u; (lifecycles != NULL) && (index < count); index++)
    {
        const ui_page_lifecycle_t *lifecycle = lifecycles[index];

        if (lifecycle == NULL)
        {
            continue;
        }
        if ((ui_page_lookup(host, index) == NULL) ||
            (lifecycle->version != UI_PAGE_LIFECYCLE_VERSION) ||
            ((lifecycle->request_stop != NULL) &&
             ((lifecycle->stop_timeout_ms == 0u) ||
              (lifecycle->stop_timeout_ms > UI_PAGE_STOP_TIMEOUT_MAX_MS))))
        {
            return false;
        }
    }
    host->lifecycles = lifecycles;
    return true;
}

ui_nav_action_t ui_page_poll(ui_page_runtime_t *host, uint32_t now_ms)
{
    const ui_page_lifecycle_t *lifecycle;

    if ((host == NULL) || host->in_callback)
    {
        return UI_NAV_NONE;
    }
    host->clock_ms = now_ms;
    lifecycle = ui_page_lifecycle(host, host->owner);
    if ((host->state == UI_PAGE_STOPPING) && !host->stop_confirmed &&
        (lifecycle != NULL) &&
        ui_nav_idle_due(host->stop_started_ms, now_ms, lifecycle->stop_timeout_ms))
    {
        host->state = UI_PAGE_STOP_FAILED;
        host->failure = UI_PAGE_FAILURE_STOP_TIMEOUT;
        host->stop_timeouts++;
    }
    return UI_NAV_NONE;
}

ui_nav_action_t ui_page_stop_complete(ui_page_runtime_t *host,
                                      uint32_t generation, uint32_t now_ms)
{
    if (host == NULL)
    {
        return UI_NAV_NONE;
    }
    if (host->in_callback || (generation == 0u) ||
        (generation != host->generation) || (host->owner == UI_PAGE_NONE) ||
        host->stop_confirmed || ((host->state != UI_PAGE_STOPPING) &&
                                 (host->state != UI_PAGE_STOP_FAILED)))
    {
        host->stale_confirmations++;
        return UI_NAV_NONE;
    }

    (void)ui_page_poll(host, now_ms);
    host->stop_confirmed = true;
    if (host->state == UI_PAGE_STOP_FAILED)
    {
        return UI_NAV_NONE;
    }
    return ui_page_finish_stop(host, now_ms);
}

ui_nav_action_t ui_page_retry_stop(ui_page_runtime_t *host, uint32_t now_ms)
{
    if ((host == NULL) || host->in_callback ||
        (host->state != UI_PAGE_STOP_FAILED))
    {
        return UI_NAV_NONE;
    }
    host->clock_ms = now_ms;
    if (host->stop_confirmed)
    {
        host->state = UI_PAGE_STOPPING;
        return ui_page_finish_stop(host, now_ms);
    }
    return ui_page_request_stop(host, now_ms);
}

bool ui_page_generation_is_active(const ui_page_runtime_t *host,
                                  uint32_t generation)
{
    return (host != NULL) && (host->state == UI_PAGE_ACTIVE) &&
           (host->active != UI_PAGE_NONE) && (generation != 0u) &&
           (generation == host->generation);
}

const ui_page_t *ui_page_current(const ui_page_runtime_t *host)
{
    return ui_page_lookup(host, (host == NULL) ? UI_PAGE_NONE : host->active);
}

unsigned int ui_page_label(const ui_page_runtime_t *host, char *buf,
                           unsigned int size)
{
    if (host == NULL)
    {
        return 0u;
    }
    return ui_nav_label(&host->nav, buf, size);
}

bool ui_page_idle_due(const ui_page_runtime_t *host, uint32_t now_ms,
                      uint32_t timeout_ms)
{
    if (host == NULL)
    {
        return false;
    }
    return ui_nav_idle_due(host->last_input_ms, now_ms, timeout_ms);
}
