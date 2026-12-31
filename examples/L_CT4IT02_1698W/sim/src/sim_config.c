/*
 * Panel table.  Keep it sorted by "shipping panel first": the head row is the
 * default when no --panel is given.
 */
#include "sim_config.h"

#include <string.h>

const sim_panel_t sim_panels[] = {
    /* The panel this project ships: GC9B72, 360x360, round, RGB565.
     * Measured from the device tree: ui_tokens.h:30-31 (360x360),
     * lvgl.c:140-141 (hor_res/ver_res). */
    { "gc9b72", 360, 360, SIM_SHAPE_ROUND,
      SIM_FEAT_WATCHFACE | SIM_FEAT_MENU | SIM_FEAT_ALBUM },
};

const int sim_panel_count = (int)(sizeof(sim_panels) / sizeof(sim_panels[0]));

const sim_panel_t *sim_panel_find(const char *name)
{
    int i;

    if (name == NULL) {
        return NULL;
    }
    for (i = 0; i < sim_panel_count; ++i) {
        if (strcmp(sim_panels[i].name, name) == 0) {
            return &sim_panels[i];
        }
    }
    return NULL;
}

const sim_panel_t *sim_panel_default(void)
{
    return &sim_panels[0];
}

const char *sim_shape_name(sim_shape_t shape)
{
    return (shape == SIM_SHAPE_ROUND) ? "round" : "rect";
}
