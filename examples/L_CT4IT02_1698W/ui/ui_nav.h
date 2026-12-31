/*
 * ui_nav.h - the page stack, and the rules that do not belong to any page.
 *
 * Two separate things live here on purpose:
 *
 *   ui_nav_*        pure arithmetic on an index and a stack. No LVGL, no
 *                   hardware, no logging: this is the part that gets host
 *                   tested.
 *   ui_page_*       the same rules bound to a page table: it calls exit() then
 *                   enter() when navigation moves, and gives the page first
 *                   refusal on every event.
 *
 * Rules (they are a product decision, not an implementation detail):
 *
 *   SELECT / SWIPE_LEFT   next page, wrapping (a round screen has no end)
 *   BACK / SWIPE_RIGHT    back one level; at the root there is nothing to go
 *                         back to, so it is a no-op rather than an exit
 *   LONG_BACK             from anywhere in the stack, return to the root page;
 *                         at the root it means "leave", which the caller decides
 *                         what to do with (this demo re-enters the root and says
 *                         so in the log, because on a watch there is nothing to
 *                         close)
 *
 * The stack is bounded: at UI_NAV_STACK_MAX depth a SELECT switches the page in
 * place instead of growing, so a long session cannot run out of memory.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_NAV_H
#define UI_NAV_H

#include <stdbool.h>
#include <stdint.h>

#include "ui_page.h"

#ifdef __cplusplus
extern "C" {
#endif

#define UI_NAV_STACK_MAX    (4u)
#define UI_PAGE_NONE        ((uint8_t)0xFFu)

typedef enum {
    UI_NAV_NONE = 0,    /* nothing moved */
    UI_NAV_SHOW = 1,    /* the visible page changed: exit() then enter() */
    UI_NAV_LEAVE = 2    /* the stack asked to be left; the caller decides */
} ui_nav_action_t;

typedef struct {
    uint8_t count;                      /* pages in the table */
    uint8_t depth;                      /* 0 = empty, 1 = root only */
    uint8_t cur;                        /* index of the visible page */
    uint8_t stack[UI_NAV_STACK_MAX];    /* stack[0..depth-1], stack[0] = root */
} ui_nav_t;

/* Bind the stack to a page count and put the root page up (depth 1, index 0). */
void ui_nav_init(ui_nav_t *nav, uint8_t count);

uint8_t ui_nav_index(const ui_nav_t *nav);
uint8_t ui_nav_depth(const ui_nav_t *nav);

/* Where SELECT/SWIPE_LEFT would land from here. Does not touch the stack; used
 * by the "1/3" label and by tests. */
uint8_t ui_nav_peek_next(const ui_nav_t *nav);

/* Apply one event. Mutates the stack and returns what the caller must do. */
ui_nav_action_t ui_nav_handle(ui_nav_t *nav, ui_event_t ev);

/* "cur+1/count" into buf, e.g. "2/3". Returns the characters written, 0 when
 * the buffer is too small (the label then simply is not drawn). */
unsigned int ui_nav_label(const ui_nav_t *nav, char *buf, unsigned int size);

/* True when no input arrived for timeout_ms. Wrap-safe: callers pass the RTOS
 * tick, which is allowed to roll over. */
bool ui_nav_idle_due(uint32_t last_input_ms, uint32_t now_ms,
                     uint32_t timeout_ms);

/* ------------------------------------------------------------------------- */
/* The page runtime: the stack plus the page table.                          */
/* ------------------------------------------------------------------------- */

typedef enum {
    UI_PAGE_IDLE = 0,
    UI_PAGE_STARTING,
    UI_PAGE_ACTIVE,
    UI_PAGE_STOPPING,
    UI_PAGE_STOP_FAILED
} ui_page_state_t;

typedef enum {
    UI_PAGE_FAILURE_NONE = 0,
    UI_PAGE_FAILURE_INIT,
    UI_PAGE_FAILURE_STOP_REQUEST,
    UI_PAGE_FAILURE_STOP_TIMEOUT,
    UI_PAGE_FAILURE_RECLAIM,
    UI_PAGE_FAILURE_GENERATION_EXHAUSTED
} ui_page_failure_t;

typedef struct {
    const ui_page_t *const *pages;
    uint8_t count;
    uint8_t active;             /* index on screen, UI_PAGE_NONE when none */
    ui_nav_t nav;
    uint32_t last_input_ms;
    const ui_page_lifecycle_t *const *lifecycles;
    ui_page_state_t state;
    ui_page_failure_t failure;
    uint8_t owner;
    uint32_t generation;
    uint32_t clock_ms;
    uint32_t stop_started_ms;
    ui_nav_t pending_nav;
    ui_nav_action_t pending_action;
    bool stop_confirmed;
    bool init_failed;
    bool in_callback;
    uint32_t rejected_inputs;
    uint32_t stale_confirmations;
    uint32_t stop_request_failures;
    uint32_t stop_timeouts;
    uint32_t reclaim_failures;
} ui_page_runtime_t;

/* Bind a page table to a runtime and leave the screen empty (UI_PAGE_NONE). */
void ui_page_bind(ui_page_runtime_t *host, const ui_page_t *const *pages,
                  uint8_t count);

bool ui_page_runtime_bind(ui_page_runtime_t *host,
                          const ui_page_t *const *pages, uint8_t count);

/* Put the root page up. Returns UI_NAV_SHOW. */
ui_nav_action_t ui_page_start(ui_page_runtime_t *host);
ui_nav_action_t ui_page_start_at(ui_page_runtime_t *host, uint32_t now_ms);

/* Offer one event: the current page gets first refusal, then the nav rules run.
 * now_ms only feeds the idle timer. */
ui_nav_action_t ui_page_handle(ui_page_runtime_t *host, ui_event_t ev,
                               uint32_t now_ms);

bool ui_page_set_lifecycles(ui_page_runtime_t *host,
                            const ui_page_lifecycle_t *const *lifecycles,
                            uint8_t count);

ui_nav_action_t ui_page_poll(ui_page_runtime_t *host, uint32_t now_ms);
ui_nav_action_t ui_page_stop_complete(ui_page_runtime_t *host,
                                      uint32_t generation, uint32_t now_ms);
ui_nav_action_t ui_page_retry_stop(ui_page_runtime_t *host, uint32_t now_ms);
bool ui_page_generation_is_active(const ui_page_runtime_t *host,
                                  uint32_t generation);

const ui_page_t *ui_page_current(const ui_page_runtime_t *host);

/* "2/3" of the current stack, same contract as ui_nav_label(). */
unsigned int ui_page_label(const ui_page_runtime_t *host, char *buf,
                           unsigned int size);

bool ui_page_idle_due(const ui_page_runtime_t *host, uint32_t now_ms,
                      uint32_t timeout_ms);

#ifdef __cplusplus
}
#endif

#endif /* UI_NAV_H */
