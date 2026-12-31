/*
 * ui_page.h - the page contract: what a screen is, and what an event is.
 *
 * Before this header every screen demo was its own little world: its own
 * palette, its own panel bring-up, its own idea of what "back" meant, and no
 * way to have two pages in one image. ui_tokens.h and ui_widgets.h fixed the
 * look (U1). This header fixes the *lifecycle*:
 *
 *   enter()    build the page on the active screen
 *   exit()     destroy everything it built: no object, timer or label may
 *              outlive this call, because the next page starts from a clean
 *              screen and the object count must come back to where it was
 *   on_event() page-specific meaning first (return true = handled); anything
 *              unhandled falls through to the navigation rules in ui_nav.h
 *
 * Events are normalised here so a key, a swipe and an AT command are one thing
 * to a page. Adapters live where the hardware lives: the PWRKEY callback maps
 * PRESS/LONGPRESS into these, a gesture callback maps swipe directions into
 * these. A page never sees a driver type.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_PAGE_H
#define UI_PAGE_H

#include <stdbool.h>
#include <stdint.h>

#include "ui_event.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct ui_page {
    const char *name;
    void (*enter)(void);
    void (*exit)(void);
    bool (*on_event)(ui_event_t ev);
} ui_page_t;

#define UI_PAGE_LIFECYCLE_VERSION (1u)
#define UI_PAGE_STOP_TIMEOUT_MAX_MS (0x7FFFFFFFu)

typedef struct {
    uint32_t version;
    void *context;
    bool (*prepare)(void *context, uint32_t generation);
    bool (*request_stop)(void *context, uint32_t generation);
    bool (*reclaim)(void *context, uint32_t generation);
    uint32_t stop_timeout_ms;
} ui_page_lifecycle_t;

/* Page tables are plain arrays; this keeps the count in step with the table. */
#define UI_PAGE_COUNT_OF(array) ((uint8_t)(sizeof(array) / sizeof((array)[0])))

/* Log-friendly name ("SELECT", "SWIPE_LEFT", ...). Never NULL. */
const char *ui_event_name(ui_event_t ev);

#ifdef __cplusplus
}
#endif

#endif /* UI_PAGE_H */
