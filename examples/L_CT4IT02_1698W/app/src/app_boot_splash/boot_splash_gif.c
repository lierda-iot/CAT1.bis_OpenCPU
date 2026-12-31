/**
 * @file boot_splash_gif.c
 * @brief GIF backend: decode with GifD_* into a canvas, then write each frame
 *        through the panel layer.
 *
 * Migrated from the former GIF demo with the display semantics preserved for
 * the standalone case: infinite loop, backlight on after the first frame, white
 * clear for non-full-frame sources, 10-5000 ms duration clamp, pacing corrected
 * by the previous frame's work, decoder reopen after EOS, and write errors
 * counted without aborting playback. When another app can take the panel, the
 * boot phase stops after one loop or its wall-clock budget instead.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#include "boot_splash_gif.h"
#include "app_features.h"

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "boot_splash_panel.h"
#include "liot_log.h"
#include "liot_os.h"
#include "mm_video_if.h"

#define DEMO_LOG_PREFIX "[boot-splash]"
#ifndef BOOT_ASSET_TAG
#define BOOT_ASSET_TAG "default"
#endif

extern const uint8_t boot_splash_asset_data[];
extern const uint8_t boot_splash_asset_end[];

static uint32_t boot_splash_asset_size(void)
{
    return (uint32_t)(boot_splash_asset_end - boot_splash_asset_data);
}

static void boot_splash_gif_trace_timing(bool reprint,
                                               const splash_timing_t *tm)
{
    if (reprint) {
        liot_trace(DEMO_LOG_PREFIX " summary boot=%ums lcd=%ums clear=%ums\n",
                   (unsigned int)tm->boot_ms,
                   (unsigned int)tm->lcd_ms,
                   (unsigned int)tm->clear_ms);
        liot_trace(DEMO_LOG_PREFIX " summary decopen=%ums dec1=%ums write1=%ums\n",
                   (unsigned int)tm->decopen_ms,
                   (unsigned int)tm->dec1_ms,
                   (unsigned int)tm->write1_ms);
    } else {
        liot_trace(DEMO_LOG_PREFIX " timing boot=%ums lcd=%ums clear=%ums\n",
                   (unsigned int)tm->boot_ms,
                   (unsigned int)tm->lcd_ms,
                   (unsigned int)tm->clear_ms);
        liot_trace(DEMO_LOG_PREFIX " timing decopen=%ums dec1=%ums write1=%ums\n",
                   (unsigned int)tm->decopen_ms,
                   (unsigned int)tm->dec1_ms,
                   (unsigned int)tm->write1_ms);
    }
}

typedef struct {
    void *decoder;
    uint8_t *canvas;
    uint32_t canvas_bytes;
    VIDEO_IMAGE_BUF buf;
    GIF_INFO info;
    splash_rect_t rect;
} splash_gif_player_t;

static void splash_gif_decoder_close(splash_gif_player_t *player)
{
    if (player->decoder != NULL) {
        GifD_Destroy(player->decoder);
        player->decoder = NULL;
    }
}

static bool splash_gif_canvas_set(splash_gif_player_t *player)
{
    player->buf.eFmt = VIDEO_COLOR_FMT_RGB565;
    player->buf.uWidth = (unsigned short)player->info.uWidth;
    player->buf.uHeight = (unsigned short)player->info.uHeight;
    player->buf.pData[0] = player->canvas;
    player->buf.pData[1] = NULL;
    player->buf.pData[2] = NULL;

    return (GifD_SetCanvas(player->decoder, &player->buf) == 0);
}

static bool splash_gif_decoder_open(splash_gif_player_t *player)
{
    GIF_INFO info;

    player->decoder = GifD_Create();
    if (player->decoder == NULL) {
        liot_trace(DEMO_LOG_PREFIX " GifD_Create failed\n");
        return false;
    }

    if (GifD_DecodeInfo(player->decoder,
                        (unsigned char *)boot_splash_asset_data,
                        boot_splash_asset_size(),
                        &info) != 0) {
        liot_trace(DEMO_LOG_PREFIX " GifD_DecodeInfo failed\n");
        splash_gif_decoder_close(player);
        return false;
    }
    if (!splash_source_fits(info.uWidth, info.uHeight)) {
        liot_trace(DEMO_LOG_PREFIX " gif size rejected w=%d h=%d\n",
                   (int)info.uWidth,
                   (int)info.uHeight);
        splash_gif_decoder_close(player);
        return false;
    }

    player->info = info;
    return true;
}

static bool splash_gif_decode_next(splash_gif_player_t *player,
                                   unsigned int *duration,
                                   unsigned int *eos)
{
    return (GifD_DecodeImage(player->decoder, NULL, duration, eos) == 0);
}

static bool splash_gif_restart(splash_gif_player_t *player,
                               unsigned int *duration,
                               unsigned int *eos)
{
    splash_gif_decoder_close(player);
    memset(player->canvas, 0, player->canvas_bytes);

    if (!splash_gif_decoder_open(player)) {
        return false;
    }
    if (!splash_gif_canvas_set(player)) {
        liot_trace(DEMO_LOG_PREFIX " set canvas failed on restart\n");
        splash_gif_decoder_close(player);
        return false;
    }
    return splash_gif_decode_next(player, duration, eos);
}

static void splash_gif_clear_white(splash_timing_t *tm)
{
    uint32_t t0 = liot_rtos_get_system_tick();

    if (!splash_panel_fill_white()) {
        liot_trace(DEMO_LOG_PREFIX " white fill failed\n");
        return;
    }
    tm->clear_ms = liot_rtos_get_system_tick() - t0;
    liot_trace(DEMO_LOG_PREFIX " white fill done %ums\n",
               (unsigned int)tm->clear_ms);
}

static void splash_gif_player_free(splash_gif_player_t *player)
{
    splash_gif_decoder_close(player);
    if (player->canvas != NULL) {
        liot_rtos_free(player->canvas);
        player->canvas = NULL;
    }
}

void splash_gif_run(splash_timing_t *tm, uint32_t start_tick)
{
    splash_gif_player_t player;
    uint32_t asset_bytes = boot_splash_asset_size();
    uint32_t frames_this_loop = 0u;
    uint32_t loops = 0u;
    uint32_t loop_tick = 0u;
    unsigned int duration = 0u;
    unsigned int eos = 0u;
    uint32_t write_errors = 0u;
    uint32_t t_open0 = 0u;
    uint32_t t_dec0 = 0u;
    uint32_t t_write0 = 0u;
    uint32_t first_frame_tick = 0u;
    uint32_t nominal_ms = 0u;
    uint32_t write_ms = 0u;
    uint32_t period = 0u;
    uint32_t sleep_ms = 0u;
    uint32_t last_work_ms = 0u;
    bool timing_printed = false;
    bool timing_reprinted = false;

    (void)start_tick;
    memset(&player, 0, sizeof(player));

    liot_trace(DEMO_LOG_PREFIX " asset=%u bytes\n", (unsigned int)asset_bytes);
    liot_trace(DEMO_LOG_PREFIX " heap free=%u min=%u\n",
               (unsigned int)liot_xPortGetFreeHeapSize(),
               (unsigned int)liot_xPortGetMinimumEverFreeHeapSize());

    t_open0 = liot_rtos_get_system_tick();
    if (!splash_gif_decoder_open(&player)) {
        return;
    }

    player.rect = splash_center_rect(player.info.uWidth,
                                     player.info.uHeight,
                                     BOOT_SPLASH_PANEL_WIDTH,
                                     BOOT_SPLASH_PANEL_HEIGHT);
    player.canvas_bytes = splash_gif_canvas_bytes(player.info.uWidth,
                                                  player.info.uHeight);
    if ((player.rect.w == 0u) || (player.canvas_bytes == 0u)) {
        liot_trace(DEMO_LOG_PREFIX " layout rejected\n");
        goto out;
    }

    if (splash_gif_needs_clear(player.info.uWidth,
                               player.info.uHeight,
                               BOOT_SPLASH_PANEL_WIDTH,
                               BOOT_SPLASH_PANEL_HEIGHT)) {
        splash_gif_clear_white(tm);
    }
    player.canvas = (uint8_t *)liot_rtos_malloc(player.canvas_bytes);
    if (player.canvas == NULL) {
        liot_trace(DEMO_LOG_PREFIX " canvas alloc failed %u bytes\n",
                   (unsigned int)player.canvas_bytes);
        goto out;
    }
    memset(player.canvas, 0, player.canvas_bytes);

    if (!splash_gif_canvas_set(&player)) {
        liot_trace(DEMO_LOG_PREFIX " set canvas failed\n");
        goto out;
    }
    tm->decopen_ms = liot_rtos_get_system_tick() - t_open0;

    liot_trace(DEMO_LOG_PREFIX " gif=%dx%d canvas=%uB\n",
               (int)player.info.uWidth,
               (int)player.info.uHeight,
               (unsigned int)player.canvas_bytes);
    liot_trace(DEMO_LOG_PREFIX " offset=(%d,%d) end=(%d,%d)\n",
               (int)player.rect.x,
               (int)player.rect.y,
               (int)splash_end_x(player.rect),
               (int)splash_end_y(player.rect));
    liot_trace(DEMO_LOG_PREFIX " heap after alloc=%u min=%u\n",
               (unsigned int)liot_xPortGetFreeHeapSize(),
               (unsigned int)liot_xPortGetMinimumEverFreeHeapSize());

    t_dec0 = liot_rtos_get_system_tick();
    if (!splash_gif_decode_next(&player, &duration, &eos)) {
        liot_trace(DEMO_LOG_PREFIX " first decode failed\n");
#if !APP_BOOT_SPLASH_STANDALONE
        liot_trace(DEMO_LOG_PREFIX " stop reason=decode stage=first\n");
#endif
        goto out;
    }
    tm->dec1_ms = liot_rtos_get_system_tick() - t_dec0;
    loop_tick = liot_rtos_get_system_tick();

    for (;;) {
#if !APP_BOOT_SPLASH_STANDALONE
        {
            uint32_t elapsed_ms = liot_rtos_get_system_tick() - start_tick;

            if (splash_boot_should_stop(loops, elapsed_ms)) {
                liot_trace(DEMO_LOG_PREFIX " stop reason=%s loops=%u elapsed_ms=%u\n",
                           loops >= 1u ? "complete" : "deadline",
                           (unsigned int)loops, (unsigned int)elapsed_ms);
                goto out;
            }
        }
#endif
        t_write0 = liot_rtos_get_system_tick();
        if (!splash_panel_write(&player.rect, player.canvas)) {
            write_errors++;
        }
        frames_this_loop++;
#if !APP_BOOT_SPLASH_STANDALONE
        if (write_errors > 0u) {
            uint32_t elapsed_ms = liot_rtos_get_system_tick() - start_tick;

            liot_trace(DEMO_LOG_PREFIX " stop reason=write loops=%u frames=%u elapsed_ms=%u\n",
                       (unsigned int)loops, (unsigned int)frames_this_loop,
                       (unsigned int)elapsed_ms);
            goto out;
        }
#endif
        write_ms = liot_rtos_get_system_tick() - t_write0;
        period = splash_gif_period_ms(duration);
        nominal_ms += period;

        if (!timing_printed) {
            splash_panel_brightness(BOOT_SPLASH_BRIGHTNESS);
            tm->write1_ms = liot_rtos_get_system_tick() - t_write0;
            boot_splash_gif_trace_timing(false, tm);
            first_frame_tick = liot_rtos_get_system_tick();
            timing_printed = true;
        } else if (!timing_reprinted &&
                   ((liot_rtos_get_system_tick() - first_frame_tick) >=
                    BOOT_SPLASH_REPRINT_DELAY_MS)) {
            boot_splash_gif_trace_timing(true, tm);
            timing_reprinted = true;
        }

        if (eos != 0u) {
            uint32_t elapsed = liot_rtos_get_system_tick() - loop_tick;

            loops++;
            liot_trace(DEMO_LOG_PREFIX " tag=" BOOT_ASSET_TAG "\n");
            liot_trace(DEMO_LOG_PREFIX " loop=%u frames=%u elapsed=%ums write_err=%u\n",
                       (unsigned int)loops,
                       (unsigned int)frames_this_loop,
                       (unsigned int)elapsed,
                       (unsigned int)write_errors);
            if (nominal_ms > 0u) {
                if (elapsed >= nominal_ms) {
                    liot_trace(DEMO_LOG_PREFIX " pace nominal=%ums drift=+%u%%\n",
                               (unsigned int)nominal_ms,
                               (unsigned int)((elapsed - nominal_ms) * 100u / nominal_ms));
                } else {
                    liot_trace(DEMO_LOG_PREFIX " pace nominal=%ums drift=-%u%%\n",
                               (unsigned int)nominal_ms,
                               (unsigned int)((nominal_ms - elapsed) * 100u / nominal_ms));
                }
            }
            liot_trace(DEMO_LOG_PREFIX " heap free=%u min=%u\n",
                       (unsigned int)liot_xPortGetFreeHeapSize(),
                       (unsigned int)liot_xPortGetMinimumEverFreeHeapSize());

#if !APP_BOOT_SPLASH_STANDALONE
            {
                uint32_t elapsed_ms = liot_rtos_get_system_tick() - start_tick;

                liot_trace(DEMO_LOG_PREFIX " stop reason=complete loops=%u elapsed_ms=%u\n",
                           (unsigned int)loops, (unsigned int)elapsed_ms);
            }
            goto out;
#endif
            frames_this_loop = 0u;
            write_errors = 0u;
            nominal_ms = 0u;
            if (!splash_gif_restart(&player, &duration, &eos)) {
                liot_trace(DEMO_LOG_PREFIX " restart failed after loop=%u\n",
                           (unsigned int)loops);
                goto out;
            }
            loop_tick = liot_rtos_get_system_tick();
            last_work_ms = 0u;
            continue;
        }

        sleep_ms = splash_gif_pacing_sleep_ms(period, last_work_ms);
#if !APP_BOOT_SPLASH_STANDALONE
        {
            uint32_t elapsed_ms = liot_rtos_get_system_tick() - start_tick;

            if (splash_boot_should_stop(loops, elapsed_ms)) {
                liot_trace(DEMO_LOG_PREFIX " stop reason=deadline loops=%u elapsed_ms=%u\n",
                           (unsigned int)loops, (unsigned int)elapsed_ms);
                goto out;
            }
            if (sleep_ms > BOOT_SPLASH_BOOT_MAX_MS - elapsed_ms) {
                sleep_ms = BOOT_SPLASH_BOOT_MAX_MS - elapsed_ms;
            }
        }
#endif
        liot_rtos_task_sleep_ms(sleep_ms);

        t_dec0 = liot_rtos_get_system_tick();
        if (!splash_gif_decode_next(&player, &duration, &eos)) {
            liot_trace(DEMO_LOG_PREFIX " decode failed loop=%u frame=%u\n",
                       (unsigned int)loops,
                       (unsigned int)frames_this_loop);
#if !APP_BOOT_SPLASH_STANDALONE
            liot_trace(DEMO_LOG_PREFIX " stop reason=decode stage=loop loops=%u\n",
                       (unsigned int)loops);
#endif
            goto out;
        }
        last_work_ms = write_ms + (liot_rtos_get_system_tick() - t_dec0);
    }

out:
    splash_gif_player_free(&player);
    liot_trace(DEMO_LOG_PREFIX " playback stopped\n");
}
