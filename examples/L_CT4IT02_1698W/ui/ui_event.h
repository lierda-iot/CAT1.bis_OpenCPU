/*
 * ui_event.h - the normalised page-level UI event vocabulary.
 *
 * This is the only part of the old page framework shared by both input paths:
 * the demo touch classifier (ui_touch/ui_swipe) and the app's LVGL event bridge
 * both speak in these values. It deliberately carries no page runtime, touch
 * driver or navigation policy.
 */
#ifndef UI_EVENT_H
#define UI_EVENT_H

#ifdef __cplusplus
extern "C" {
#endif

/* One event vocabulary for key, touch and commands. TAP is deliberately not a
 * navigation event: what a tap means is the page's business. */
typedef enum {
    UI_EV_SELECT = 0,   /* short press / confirm */
    UI_EV_BACK,         /* back one level */
    UI_EV_LONG_BACK,    /* leave the page stack */
    UI_EV_SWIPE_LEFT,   /* next page */
    UI_EV_SWIPE_RIGHT,  /* previous page / back */
    UI_EV_TAP,          /* tap on the page: page-level only */
    UI_EV_SWIPE_DOWN    /* page-level: pull down / soft drop */
} ui_event_t;

#ifdef __cplusplus
}
#endif

#endif /* UI_EVENT_H */
