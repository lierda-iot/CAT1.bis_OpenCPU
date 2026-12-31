/*
 * Geometry and panel constants for the PC simulator.
 *
 * One table, one row per panel: adding a panel must never require touching
 * code.  v1 ships the GC9B72 (360x360 round) row only; the second row is the
 * shape a future panel takes, so that the interface is already W x H.
 */
#ifndef SIM_CONFIG_H
#define SIM_CONFIG_H

#include <stdint.h>

/* Panel shapes.  Round panels get a bezel drawn in the presentation layer
 * only; the frame buffer itself is never masked (see plan, red line O7). */
typedef enum {
    SIM_SHAPE_ROUND = 0,
    SIM_SHAPE_RECT = 1
} sim_shape_t;

/* Capability bits.  They replace the reference implementation's
 * `#if SDL_VER_RES == ...` feature gating (plan section 2.4). */
#define SIM_FEAT_WATCHFACE  (1u << 0)
#define SIM_FEAT_MENU       (1u << 1)
#define SIM_FEAT_ALBUM      (1u << 2)

typedef struct {
    const char *name;
    int hor_res;
    int ver_res;
    sim_shape_t shape;
    unsigned features;
} sim_panel_t;

/* Table defined in sim_config.c. */
extern const sim_panel_t sim_panels[];
extern const int sim_panel_count;

/* Look up a panel by name; NULL when absent. */
const sim_panel_t *sim_panel_find(const char *name);

/* First row of the table, which is also the default panel. */
const sim_panel_t *sim_panel_default(void);

/* Human-readable name of a shape, for logs. */
const char *sim_shape_name(sim_shape_t shape);

#endif /* SIM_CONFIG_H */
