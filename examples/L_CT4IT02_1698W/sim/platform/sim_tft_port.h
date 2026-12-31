/*
 * Presentation layer: window, texture and event pump.
 *
 * This is the only file that talks to SDL.  Everything else deals in the frame
 * buffer, which is what keeps the pixel path testable headless and makes a
 * backend swap a one-function change (plan O11, D10).
 */
#ifndef SIM_TFT_PORT_H
#define SIM_TFT_PORT_H

#include "sim_fb.h"

/* Open the window and create the RGB565 streaming texture.
 * `scale` multiplies the window size; the logical size stays W x H so the
 * picture scales instead of cropping.  `round` draws the panel's circular glass
 * (corners left black) instead of a full square; it changes presentation only,
 * never the frame buffer, so snapshots stay byte-identical.  Returns 0 on
 * success. */
int sim_port_open(const char *title, int width, int height, int scale, int round);
void sim_port_close(void);

/* Upload the dirty rectangle and present one frame.  A no-op when the frame
 * buffer has no dirty area. */
void sim_port_present(sim_fb_t *fb);

/* Drain events.  Returns 1 when the user asked to quit, 0 otherwise. */
int sim_port_pump(void);

void sim_port_delay(int ms);

/* Monotonic microsecond tick for timing runs.  The SDL build reads SDL's
 * performance counter; the headless build falls back to clock(), which is
 * millisecond-resolution there - enough to see a frame budget, not to profile
 * inside one. */
unsigned long long sim_port_ticks_us(void);

/* "sdl" when a window backend was compiled in, "none" for a headless build. */
const char *sim_port_backend(void);

/* Mouse position in panel coordinates plus the left-button state, refreshed by
 * sim_port_pump().  Returns 1 when a window is open, 0 headless. */
int sim_port_mouse(int *x, int *y, int *down);

/* The pointer events pump() saw since the last call, one at a time, oldest first:
 * 0 = press, 1 = release, 2 = move while pressed.  The state above is a snapshot;
 * this is the history a click needs, because a press and a release inside one
 * frame cancel out in any snapshot.  Returns 1 when a sample was written, 0 when
 * the queue is empty or no window is open. */
int sim_port_mouse_event(int *x, int *y, int *event);

/* Feed one pointer event as if the window had delivered it, and run the queue's
 * own test.  Both compile in either backend: the queue is shared code, so the test
 * runs headless in the gate rather than only on a machine with a window. */
void sim_port_mouse_inject(int x, int y, int event);
int sim_port_mouse_selftest(void);

/* Arrow keys as screen navigation for the interactive loop.  pump() records the
 * last press; take_key() returns it once and clears, so a key is acted on in
 * exactly one frame even if the event queue delivered it twice. */
enum {
    SIM_KEY_NONE = 0,
    SIM_KEY_PREV = 1,
    SIM_KEY_NEXT = 2,
};

int sim_port_take_key(void);

#endif /* SIM_TFT_PORT_H */
