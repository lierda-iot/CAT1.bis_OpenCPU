/*
 * Host stand-ins for the Lierda SDK.
 *
 * The product sources are compiled unchanged; everything they expect from the
 * firmware (panel, timers, GPIO, power) lands here and is implemented against
 * the simulator's frame buffer and virtual clock.  Scope for now: display,
 * timers, GPIO/power no-ops.  Touch and task scheduling arrive with the pages
 * that need them (plan P1/P3).
 */
#ifndef SIM_SHIM_H
#define SIM_SHIM_H

#include <stdint.h>

#include "sim_fb.h"

/* Bind the shim to the frame buffer the panel writes into, and set the panel
 * geometry every SDK call will report. */
void sim_shim_bind(sim_fb_t *fb);

sim_fb_t *sim_shim_fb(void);

/* Advance the virtual clock by `ms`, firing due timer callbacks in order.
 * This is the simulator's only time source: no wall clock involved, so a run
 * is reproducible (plan D6). */
void sim_shim_advance(uint32_t ms);

uint32_t sim_shim_now_ms(void);

/* Timer callbacks fired so far, reported by --stats. */
uint32_t sim_shim_timer_fires(void);

/* Non-zero when the SDK stand-ins should narrate what they were asked to do. */
void sim_shim_set_verbose(int on);

/* --------------------------------------------------------------- fake input */

/* Queue one touch sample. event: 0 = down, 1 = up, 2 = move. Delivered to the
 * product's registered touch callback by sim_input_deliver(). */
void sim_input_touch(int x, int y, int event);

int sim_input_pending(void);

/* Drain the queue into the product callback (frame loop thread). */
void sim_input_deliver(void);

/* Samples delivered so far, reported by --stats. */
int sim_input_delivered(void);

/* Area writes the product's flush path pushed into the panel, --stats. */
uint32_t sim_shim_lcd_writes(void);

/* Flushes the panel refused as out of bounds, --stats. */
uint32_t sim_shim_lcd_overflows(void);

/* Exercise the bounds check through the production write path: 1 when the two
 * out-of-range writes are refused and a legal one is accepted. */
int sim_shim_lcd_probe_overflow(void);

/* --------------------------------------------------------- demo feature (P1) */

/* Only compiled into a build made with --feature demo.  The power key is the demo
 * scene's input device: the frame loop injects an event, the registered callback
 * runs on the frame thread, and the page's own handler does the rest. */

/* "press" | "long" | "release"; returns 0 when the name was understood. */
int sim_shim_pwrkey_inject_named(const char *name);
unsigned sim_shim_pwrkey_delivered(void);

/* 1 once the page has registered its handler.  --pwrkey waits for this: a
 * page that is still booting has nowhere to deliver an event to. */
int sim_shim_pwrkey_ready(void);
uint32_t sim_shim_pwrkey_shutdown_ms(void);
void sim_shim_pwrkey_reset(void);

/* Exercise the queue and the power-key stand-in without a demo thread. */
/* 1 once a touch callback is registered: a demo page can only take input then. */
int sim_shim_touch_ready(void);

int sim_shim_queue_selftest(void);
int sim_shim_pwrkey_selftest(void);

#endif /* SIM_SHIM_H */
