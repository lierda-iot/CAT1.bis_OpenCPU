#ifndef LVGL_PORT_H
#define LVGL_PORT_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * The LVGL port's seam with the build.
 *
 * The port (lvgl.c) brings the panel, the touch indev and the LVGL task up. It
 * must not know which screens exist: a driver that names a page has to be
 * edited every time a page is added, which is exactly the coupling the UI layer
 * contract forbids (docs/internal/examples/L_CT4IT02_1698W/docs/ui-layer-contract.md).
 *
 * So the first screen is asked for, not built here. Whichever build owns the
 * screens answers:
 *
 *   BUILD_MODE=app    app/src/app_ui_boot.c   the product's first screen
 *   BUILD_MODE=demo   demo/src/demo_ui_boot.c the guider's own setup_ui()
 *
 * Exactly one definition must be linked; the linker is what enforces it. The
 * same rule gives the generated screens' `guider_ui` its home: with the build
 * that owns them, not with the display driver.
 */
void lvgl_port_boot_ui(void);

/*
 * Work the build must do after the first frame is on glass and before the touch
 * indev is registered. This board needs it for the audio codec: pre-initialising
 * it before the first paint would hold the screen blank ~3 s longer, so the two
 * cannot swap places (measured, see the comment at the call site in lvgl.c).
 *
 * Must be implemented by every build that links the port, even as an empty
 * function, so the ordering stays visible in the port instead of disappearing
 * into an #ifdef.
 */
void lvgl_port_after_first_frame(void);

/*
 * Travel that separates a tap from a swipe, in panel pixels.
 *
 * Two consumers have to agree on this exact number, and neither can see the
 * other: this port feeds LVGL's indev gesture_limit, and the product menu
 * (app/src/app_menu_gesture.h) treats its own travel past the same distance as
 * a swipe and swallows the click. If they disagree the user gets a dead band -
 * 33..40 px of travel produced neither a click nor a gesture before 2026-12-01,
 * which reads as "a swipe that did nothing".
 *
 * The menu #errors out if its own constant stops matching this one, so the pair
 * cannot drift silently. (The demo pages use a different rule on purpose: see
 * ui/ui_swipe.h - different threshold, different direction test, different
 * interaction.)
 */
#define LVGL_PORT_GESTURE_LIMIT 32

/*
 * Bench-only: push a synthetic touch sample onto the queue the indev reads.
 *
 * Same queue, same release deferral as the real touch ISR, so a page sees what a
 * finger would. Built only when LVGL_SCRSHOT_EN is on (the bench firmware also
 * carries the frame capture); a normal build has no AT command and no injector.
 *
 * Returns false when the queue is not up yet.
 */
#if defined(LVGL_SCRSHOT_EN) && LVGL_SCRSHOT_EN
bool lvgl_port_inject_touch(int32_t x, int32_t y, bool pressed);
bool lvgl_port_inject_touch_move(int32_t x, int32_t y);
#endif

/*
 * Hand work to the LVGL task without touching LVGL from the calling thread.
 *
 * LVGL has one owner and no lock: a task that calls lv_async_call() or
 * lv_timer_create() on its own thread appends to the timer list the LVGL task
 * walks, and allocates the node from LVGL's heap. Both are the port's job, not a
 * protocol task's - on 2026-12-12 a page post from the Xiaozhi task and an
 * AT+SCRSHOT request from the AT task were doing exactly that.
 *
 * This seam allocates nothing and touches no LVGL structure: the caller fills a
 * slot, and the LVGL task runs fn(arg) at the top of its next loop, i.e. within
 * LVGL_IDLE_MAX_MS of the call. Use it instead of lv_async_call() from any thread
 * that is not the LVGL task.
 *
 * Returns false when every slot is busy; the caller still owns its request then.
 * Calling it from the LVGL task works too (the callback runs one loop later).
 */
bool lvgl_port_defer(void (*fn)(void *), void *arg);

/*
 * Product panel backlight, owned by this LVGL port.
 *
 * Settings uses this seam instead of calling liot_lcd_* directly or touching
 * the panel again. The value is clamped to 10..100 (0 would turn the UI
 * unreadable). Returns 0 on success, -1 when the panel is not up.
 */
int lvgl_port_backlight_set(uint8_t percent);
int lvgl_port_backlight_get(uint8_t *percent);

#ifdef __cplusplus
}
#endif

#endif /* LVGL_PORT_H */
