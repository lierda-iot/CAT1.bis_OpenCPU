/*
 * Plain RGB565 frame buffer: the single pixel sink of the simulator.
 *
 * Everything above it (LVGL flush, the shim's liot_lcd_write, a future SDL
 * texture upload) writes through sim_fb_write(), which is why the plan can
 * promise "one function to swap the backend" (O11).
 */
#ifndef SIM_FB_H
#define SIM_FB_H

#include <stdint.h>

typedef struct {
    int width;
    int height;
    uint16_t *pixels;   /* width * height, row major, RGB565 as stored by LVGL */
    int dirty;          /* non-zero when any pixel changed since the last clear */
    int dirty_x1, dirty_y1, dirty_x2, dirty_y2;   /* inclusive bounds */
} sim_fb_t;

/* Allocate the frame buffer.  Returns 0 on success, -1 on bad geometry or
 * allocation failure. */
int sim_fb_init(sim_fb_t *fb, int width, int height);
void sim_fb_deinit(sim_fb_t *fb);

/* Copy an area from LVGL into the frame buffer.  `src` points at the top-left
 * pixel of the area, `src_stride` is the source row stride in pixels (equal to
 * the buffer width in direct mode, the area width otherwise). */
void sim_fb_write(sim_fb_t *fb, int x1, int y1, int x2, int y2,
                  const uint16_t *src, int src_stride);

/* Mark the whole buffer dirty (used after a resize or a scene rebuild). */
void sim_fb_mark_all(sim_fb_t *fb);

/* Forget the dirty rectangle, keeping the pixels. */
void sim_fb_clear_dirty(sim_fb_t *fb);

/* Write the buffer as a binary PPM (P6, 8 bits per channel).  Returns 0 on
 * success, -1 when the file cannot be written. */
int sim_fb_write_ppm(const sim_fb_t *fb, const char *path);

/* The same PPM, but pixels whose centre is outside the inscribed circle are
 * written black: the round glass the panel shows (--snapshot-round). */
int sim_fb_write_ppm_round(const sim_fb_t *fb, const char *path);

#endif /* SIM_FB_H */
