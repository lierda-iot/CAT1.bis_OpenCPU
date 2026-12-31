/*
 * The demo scene's control surface (optional build: --feature demo).
 *
 * The implementation lives in sim_demo.c.  Everything the rest of the
 * simulator needs is in this header, so the default build can keep the two
 * demo sources out of its source list and still compile the same sim_main.c.
 */
#ifndef SIM_DEMO_H
#define SIM_DEMO_H

#include <stdint.h>

/* Names the scene can run; a name outside this list is refused. */
int sim_demo_available(const char *name);

/* "progress_bar" (a comma-separated list for --demo-list and error text). */
const char *sim_demo_names(void);

/* The repository-relative source that draws the page, for --verbose. */
const char *sim_demo_source(const char *name);

/* Start the demo's own thread.  Returns 0 on success, -1 on failure (the caller
 * turns that into a message and exit 2). */
/* Print every registered page and the source it comes from; --demo-list. */
void sim_demo_list(void);

int sim_demo_start(const char *name);

/* Give the demo thread exactly one slice and wait for it to park again.
 * Called once per frame by the frame loop.  Returns 0 when the thread parked,
 * 1 when it returned or the handshake was abandoned (free-running). */
int sim_demo_step(void);

/* Park the demo thread until the next slice.  Called by the shim's
 * liot_rtos_task_sleep_ms(); returns 1 when it was consumed. */
int sim_demo_park(uint32_t ms);

int sim_demo_running(void);
int sim_demo_freerun(void);
long sim_demo_steps(void);
const char *sim_demo_current(void);
void sim_demo_stop(void);

#endif /* SIM_DEMO_H */
