/*
 * Frame buffer implementation.  No LVGL and no SDL types here on purpose: the
 * same buffer feeds the PPM snapshot (headless) and the SDL texture (window).
 */
#include "sim_fb.h"

#include <stdio.h>
#include <stdlib.h>

static void fb_mark(sim_fb_t *fb, int x1, int y1, int x2, int y2)
{
    if (!fb->dirty) {
        fb->dirty = 1;
        fb->dirty_x1 = x1;
        fb->dirty_y1 = y1;
        fb->dirty_x2 = x2;
        fb->dirty_y2 = y2;
        return;
    }
    if (x1 < fb->dirty_x1) fb->dirty_x1 = x1;
    if (y1 < fb->dirty_y1) fb->dirty_y1 = y1;
    if (x2 > fb->dirty_x2) fb->dirty_x2 = x2;
    if (y2 > fb->dirty_y2) fb->dirty_y2 = y2;
}

int sim_fb_init(sim_fb_t *fb, int width, int height)
{
    size_t count;

    if (fb == NULL || width <= 0 || height <= 0) {
        return -1;
    }
    count = (size_t)width * (size_t)height;
    if (count / (size_t)width != (size_t)height) {
        return -1;   /* overflow */
    }
    fb->pixels = (uint16_t *)calloc(count, sizeof(uint16_t));
    if (fb->pixels == NULL) {
        return -1;
    }
    fb->width = width;
    fb->height = height;
    fb->dirty = 0;
    fb->dirty_x1 = fb->dirty_y1 = fb->dirty_x2 = fb->dirty_y2 = 0;
    return 0;
}

void sim_fb_deinit(sim_fb_t *fb)
{
    if (fb == NULL) {
        return;
    }
    free(fb->pixels);
    fb->pixels = NULL;
    fb->width = fb->height = 0;
    fb->dirty = 0;
}

/* `src` points at the first pixel of the area, which is what both callers have:
 * the product's flush hands LVGL's area buffer, and the direct-mode caller offsets
 * the frame buffer itself.  Adding x1 here again used to shift every partial area
 * by its own left edge. */
void sim_fb_write(sim_fb_t *fb, int x1, int y1, int x2, int y2,
                  const uint16_t *src, int src_stride)
{
    int y;

    if (fb == NULL || fb->pixels == NULL || src == NULL) {
        return;
    }
    if (x1 < 0) x1 = 0;
    if (y1 < 0) y1 = 0;
    if (x2 > fb->width - 1) x2 = fb->width - 1;
    if (y2 > fb->height - 1) y2 = fb->height - 1;
    if (x1 > x2 || y1 > y2) {
        return;
    }

    for (y = y1; y <= y2; ++y) {
        const uint16_t *s = src + (size_t)(y - y1) * (size_t)src_stride;
        uint16_t *d = fb->pixels + (size_t)y * (size_t)fb->width + (size_t)x1;
        int x;

        for (x = x1; x <= x2; ++x) {
            d[x - x1] = s[x - x1];
        }
    }
    fb_mark(fb, x1, y1, x2, y2);
}

void sim_fb_mark_all(sim_fb_t *fb)
{
    if (fb == NULL || fb->pixels == NULL) {
        return;
    }
    fb_mark(fb, 0, 0, fb->width - 1, fb->height - 1);
}

void sim_fb_clear_dirty(sim_fb_t *fb)
{
    if (fb == NULL) {
        return;
    }
    fb->dirty = 0;
    fb->dirty_x1 = fb->dirty_y1 = fb->dirty_x2 = fb->dirty_y2 = 0;
}

static int rgb565_to_rgb888(uint16_t v, unsigned char out[3])
{
    unsigned r = (unsigned)((v >> 11) & 0x1Fu);
    unsigned g = (unsigned)((v >> 5) & 0x3Fu);
    unsigned b = (unsigned)(v & 0x1Fu);

    out[0] = (unsigned char)((r * 255u + 15u) / 31u);
    out[1] = (unsigned char)((g * 255u + 31u) / 63u);
    out[2] = (unsigned char)((b * 255u + 15u) / 31u);
    return 0;
}

/* The disc the round glass shows: a pixel belongs to it when its centre is at
 * most min(width, height) / 2 from the centre of the frame. */
static int sim_fb_in_disc(int x, int y, int width, int height)
{
    long long dx = 2LL * x + 1 - width;
    long long dy = 2LL * y + 1 - height;
    long long r = (width < height) ? width : height;

    return dx * dx + dy * dy <= r * r;
}

static int write_ppm(const sim_fb_t *fb, const char *path, int round)
{
    FILE *f;
    int x, y;
    unsigned char rgb[3];

    if (fb == NULL || fb->pixels == NULL || path == NULL) {
        return -1;
    }
    f = fopen(path, "wb");
    if (f == NULL) {
        return -1;
    }
    if (fprintf(f, "P6\n%d %d\n255\n", fb->width, fb->height) < 0) {
        fclose(f);
        return -1;
    }
    for (y = 0; y < fb->height; ++y) {
        for (x = 0; x < fb->width; ++x) {
            if (round && !sim_fb_in_disc(x, y, fb->width, fb->height)) {
                rgb[0] = 0;
                rgb[1] = 0;
                rgb[2] = 0;
            } else {
                rgb565_to_rgb888(fb->pixels[(size_t)y * (size_t)fb->width + (size_t)x], rgb);
            }
            if (fwrite(rgb, 1, sizeof(rgb), f) != sizeof(rgb)) {
                fclose(f);
                return -1;
            }
        }
    }
    if (fclose(f) != 0) {
        return -1;
    }
    return 0;
}

int sim_fb_write_ppm(const sim_fb_t *fb, const char *path)
{
    return write_ppm(fb, path, 0);
}

int sim_fb_write_ppm_round(const sim_fb_t *fb, const char *path)
{
    return write_ppm(fb, path, 1);
}
