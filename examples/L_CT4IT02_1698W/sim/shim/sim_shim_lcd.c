/*
 * LCD stand-in: the panel the product code configures is the simulator's
 * frame buffer.
 *
 * Two things make this small:
 *   - the product only ever uses the area write path (liot_lcd_write), which is
 *     a row copy into the frame buffer;
 *   - geometry comes from the same panel table the rest of the simulator uses,
 *     so a different panel needs no code here.
 */
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "liot_lcd.h"

#include "sim_shim.h"
#include "ui_scrshot.h"

/* Declared by the product with LIOT_ADD_DISPLAY(liot_gc9b72_dev); the shim
 * owns the definition because the real one lives in the base package. */
liot_hal_lcdDev_t liot_gc9b72_dev;

typedef struct {
    uint8_t brightness;
    int display_on;
    uint32_t writes;
    uint32_t bytes;
    /* Flushes the panel refused because they fell outside the frame buffer. A
     * dropped flush is a blank or partial frame with no other symptom, so the
     * count is reported rather than swallowed. */
    uint32_t overflows;
} sim_lcd_state_t;

static sim_lcd_state_t g_lcd;
static int g_verbose;

void sim_shim_set_verbose(int on)
{
    g_verbose = on;
}

uint32_t sim_shim_lcd_writes(void)
{
    return g_lcd.writes;
}

uint32_t sim_shim_lcd_overflows(void)
{
    return g_lcd.overflows;
}

int sim_shim_lcd_probe_overflow(void)
{
    /* Three writes through the production path: past the right edge, past the
     * bottom edge, then a legal one. The first two must be refused, the third
     * accepted - otherwise the bounds check is either missing or too strict, and
     * either way the frame buffer is not being protected. */
    sim_fb_t *fb = sim_shim_fb();
    uint16_t block[2] = {0xF800u, 0x07E0u};

    if (fb == NULL) {
        return 0;
    }
    if (liot_lcd_write(NULL, 0, 0, (uint16_t)fb->width, 0, (uint8_t *)block)
            != LIOT_LCD_LOCATION_OVERFLOW) {
        return 0;
    }
    if (liot_lcd_write(NULL, 0, 0, 0, (uint16_t)fb->height, (uint8_t *)block)
            != LIOT_LCD_LOCATION_OVERFLOW) {
        return 0;
    }
    if (liot_lcd_write(NULL, 0, 0, 0, 0, (uint8_t *)block) != LIOT_LCD_OK) {
        return 0;
    }
    return 1;
}

/* liot_trace() expands to syslogPrintf(), which is a base-package symbol. */
int syslogPrintf(const char *fmt, ...)
{
    va_list ap;
    int written;

    if (!g_verbose) {
        return 0;
    }
    va_start(ap, fmt);
    written = vfprintf(stderr, fmt, ap);
    va_end(ap);
    return written;
}

int syslogPrintfIsr(const char *fmt, ...)
{
    va_list ap;
    int written;

    if (!g_verbose) {
        return 0;
    }
    va_start(ap, fmt);
    written = vfprintf(stderr, fmt, ap);
    va_end(ap);
    return written;
}

static void lcd_sync_geometry(void)
{
    sim_fb_t *fb = sim_shim_fb();

    if (fb == NULL) {
        return;
    }
    liot_gc9b72_dev.info.width = (uint16_t)fb->width;
    liot_gc9b72_dev.info.height = (uint16_t)fb->height;
}

liot_lcd_handle_t liot_lcd_init(liot_lcd_config_t *config)
{
    (void)config;
    lcd_sync_geometry();
    g_lcd.brightness = 0;
    g_lcd.display_on = 1;
    g_lcd.writes = 0;
    g_lcd.bytes = 0;
    return (liot_lcd_handle_t)&g_lcd;
}

liot_lcd_errcode_e liot_lcd_clear_screen(liot_lcd_handle_t handle, uint16_t color)
{
    sim_fb_t *fb = sim_shim_fb();

    (void)handle;
    if (fb == NULL || fb->pixels == NULL) {
        return LIOT_LCD_INVALID_HANDLE;
    }
    for (size_t i = 0; i < (size_t)fb->width * (size_t)fb->height; ++i) {
        fb->pixels[i] = color;
    }
    sim_fb_mark_all(fb);
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_write(liot_lcd_handle_t handle, uint16_t sx, uint16_t sy,
                                  uint16_t ex, uint16_t ey, uint8_t *buf)
{
    sim_fb_t *fb = sim_shim_fb();
    int width;

    (void)handle;
    if (fb == NULL || buf == NULL) {
        return LIOT_LCD_INVALID_PARAM;
    }
    if (sx > ex || sy > ey || ex >= (uint16_t)fb->width || ey >= (uint16_t)fb->height) {
        /* Counted, not silently dropped: the caller usually ignores this return
         * value, and a dropped flush looks like "that part of the screen is
         * black" with no other clue. */
        g_lcd.overflows++;
        if (g_verbose) {
            fprintf(stderr, "[lcd] rejected flush (%u,%u)-(%u,%u) outside %dx%d\n",
                    (unsigned)sx, (unsigned)sy, (unsigned)ex, (unsigned)ey,
                    fb->width, fb->height);
        }
        return LIOT_LCD_LOCATION_OVERFLOW;
    }
    width = (int)ex - (int)sx + 1;
    sim_fb_write(fb, (int)sx, (int)sy, (int)ex, (int)ey, (const uint16_t *)buf, width);
    g_lcd.writes++;
    g_lcd.bytes += (uint32_t)(width * ((int)ey - (int)sy + 1) * 2);
    /* The device's capture hook lives in the same place (the flush), so sampling
     * here rehearses that path instead of a parallel one: what the panel is told
     * is what the encoder is told.  Only armed during --emit-shot. */
    if (ui_scrshot_armed()) {
        ui_scrshot_watch_block((int32_t)sx);
        ui_scrshot_feed((int32_t)sx, (int32_t)sy, (int32_t)ex, (int32_t)ey, buf, width * 2);
    }
    return LIOT_LCD_OK;
}

/* ---------------------------------------------------------------- raw geometry
 * demo_lcd paints straight to the panel, so the host needs the same primitives it uses. They
 * write into the same frame buffer liot_lcd_write does, which is why a snapshot after a
 * direct-write demo shows the geometry instead of a blank panel.
 *
 * Outlines, not fills: the demo's test pattern is two circles and two rectangles of equal
 * half-size in black over one centre, so a filled rectangle would hide the circles.
 */

static void sim_lcd_pixel(sim_fb_t *fb, int x, int y, uint16_t color)
{
    if (fb == NULL || fb->pixels == NULL) {
        return;
    }
    if (x < 0 || y < 0 || x >= fb->width || y >= fb->height) {
        return;
    }
    fb->pixels[(size_t)y * (size_t)fb->width + (size_t)x] = color;
    if (!fb->dirty) {
        fb->dirty = 1;
        fb->dirty_x1 = x;
        fb->dirty_y1 = y;
        fb->dirty_x2 = x;
        fb->dirty_y2 = y;
        return;
    }
    if (x < fb->dirty_x1) { fb->dirty_x1 = x; }
    if (y < fb->dirty_y1) { fb->dirty_y1 = y; }
    if (x > fb->dirty_x2) { fb->dirty_x2 = x; }
    if (y > fb->dirty_y2) { fb->dirty_y2 = y; }
}

liot_lcd_errcode_e liot_lcd_draw_line(liot_lcd_handle_t handle, uint16_t sx, uint16_t sy,
                                      uint16_t ex, uint16_t ey, uint16_t color)
{
    sim_fb_t *fb = sim_shim_fb();
    int x0 = (int)sx, y0 = (int)sy, x1 = (int)ex, y1 = (int)ey;
    int dx = (x1 > x0) ? (x1 - x0) : (x0 - x1);
    int dy = (y1 > y0) ? (y1 - y0) : (y0 - y1);
    int step_x = (x0 < x1) ? 1 : -1;
    int step_y = (y0 < y1) ? 1 : -1;
    int error = dx - dy;

    (void)handle;
    if (fb == NULL) {
        return LIOT_LCD_INVALID_HANDLE;
    }
    for (;;) {
        sim_lcd_pixel(fb, x0, y0, color);
        if (x0 == x1 && y0 == y1) {
            break;
        }
        int twice = error * 2;
        if (twice > -dy) {
            error -= dy;
            x0 += step_x;
        }
        if (twice < dx) {
            error += dx;
            y0 += step_y;
        }
    }
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_draw_rectangle(liot_lcd_handle_t handle, uint16_t sx, uint16_t sy,
                                           uint16_t ex, uint16_t ey, uint16_t color)
{
    if (sx > ex || sy > ey) {
        return LIOT_LCD_INVALID_PARAM;
    }
    (void)liot_lcd_draw_line(handle, sx, sy, ex, sy, color);
    (void)liot_lcd_draw_line(handle, sx, ey, ex, ey, color);
    (void)liot_lcd_draw_line(handle, sx, sy, sx, ey, color);
    (void)liot_lcd_draw_line(handle, ex, sy, ex, ey, color);
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_draw_circle(liot_lcd_handle_t handle, uint16_t cx, uint16_t cy,
                                        uint16_t r, uint16_t color)
{
    sim_fb_t *fb = sim_shim_fb();
    int x = (int)r;
    int y = 0;
    int radius_error = 1 - x;

    (void)handle;
    if (fb == NULL) {
        return LIOT_LCD_INVALID_HANDLE;
    }
    while (x >= y) {
        sim_lcd_pixel(fb, (int)cx + x, (int)cy + y, color);
        sim_lcd_pixel(fb, (int)cx + y, (int)cy + x, color);
        sim_lcd_pixel(fb, (int)cx - y, (int)cy + x, color);
        sim_lcd_pixel(fb, (int)cx - x, (int)cy + y, color);
        sim_lcd_pixel(fb, (int)cx - x, (int)cy - y, color);
        sim_lcd_pixel(fb, (int)cx - y, (int)cy - x, color);
        sim_lcd_pixel(fb, (int)cx + y, (int)cy - x, color);
        sim_lcd_pixel(fb, (int)cx + x, (int)cy - y, color);
        ++y;
        if (radius_error < 0) {
            radius_error += 2 * y + 1;
        } else {
            --x;
            radius_error += 2 * (y - x) + 1;
        }
    }
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_refresh(liot_lcd_handle_t handle)
{
    (void)handle;
    /* Presentation is the caller's job: the main loop uploads the dirty area
     * once per frame, so a second copy of that logic here would only drift. */
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_set_brightness(liot_lcd_handle_t handle, uint8_t level)
{
    (void)handle;
    g_lcd.brightness = level;
    return LIOT_LCD_OK;
}

liot_pwm_errcode_e liot_pwm_set_duty_cycle(liot_pwm_sel_e pwm_sel, uint32_t duty_cycle)
{
    (void)pwm_sel;
    (void)duty_cycle;
    return LIOT_PWM_SUCCESS;
}

liot_pwm_errcode_e liot_pwm_enable(liot_pwm_sel_e pwm_sel, liot_pwm_cfg_s *pwm_cfg)
{
    (void)pwm_sel;
    (void)pwm_cfg;
    return LIOT_PWM_SUCCESS;
}

liot_pwm_errcode_e liot_pwm_open(liot_pwm_sel_e pwm_sel)
{
    (void)pwm_sel;
    return LIOT_PWM_SUCCESS;
}

liot_lcd_errcode_e liot_lcd_display_on(liot_lcd_handle_t handle)
{
    (void)handle;
    g_lcd.display_on = 1;
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_display_off(liot_lcd_handle_t handle)
{
    (void)handle;
    g_lcd.display_on = 0;
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_sleep_in(liot_lcd_handle_t handle)
{
    (void)handle;
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_sleep_out(liot_lcd_handle_t handle)
{
    (void)handle;
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_send_cmd(liot_lcd_handle_t handle, uint8_t cmd, void *data,
                                    uint16_t size)
{
    (void)handle;
    (void)cmd;
    (void)data;
    (void)size;
    return LIOT_LCD_OK;
}

/* The product's rotation contract can call this after init. The host has no
 * controller state to switch, so it accepts the call without changing pixels. */
liot_lcd_errcode_e liot_lcd_set_mspi(liot_lcd_handle_t handle, uint8_t enable,
                                     uint8_t addrLane, uint8_t dataLane,
                                     uint8_t instruction)
{
    (void)handle;
    (void)enable;
    (void)addrLane;
    (void)dataLane;
    (void)instruction;
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_send(liot_lcd_handle_t handle, uint8_t *data, uint32_t length)
{
    (void)handle;
    (void)data;
    (void)length;
    return LIOT_LCD_OK;
}

liot_lcd_errcode_e liot_lcd_draw_point(liot_lcd_handle_t handle, uint32_t x, uint32_t y,
                                       uint16_t color)
{
    sim_fb_t *fb = sim_shim_fb();

    (void)handle;
    if (fb == NULL || x >= (uint32_t)fb->width || y >= (uint32_t)fb->height) {
        return LIOT_LCD_LOCATION_OVERFLOW;
    }
    fb->pixels[(size_t)y * (size_t)fb->width + x] = color;
    return LIOT_LCD_OK;
}
