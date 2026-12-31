#include "bond_gif_player.h"

#include <stddef.h>
#include <string.h>

#include "liot_osal.h"

#define BOND_GIF_PLAYER_MAX_INPUT_BYTES (64U * 1024U)

static void bond_gif_player_release(void *owner, uint8_t *data)
{
    (void)owner;
    liot_osal_free(data);
}

static liot_err_t bond_gif_player_frame_layout(
    const liot_image_display_image_view_t *frame,
    size_t *row_bytes_out,
    size_t *display_size_out)
{
    size_t row_bytes;
    size_t display_size;

    if (frame == NULL || row_bytes_out == NULL || display_size_out == NULL ||
        frame->data == NULL ||
        frame->pixel_format != LIOT_IMAGE_DISPLAY_PIXEL_FORMAT_RGB565 ||
        frame->width == 0U || frame->height == 0U ||
        frame->width > BOND_GIF_PLAYER_MAX_WIDTH ||
        frame->height > BOND_GIF_PLAYER_MAX_HEIGHT || frame->stride == 0U) {
        return LIOT_ERR_INVALID_RESPONSE;
    }
    row_bytes = (size_t)frame->width * 2U;
    if (row_bytes > frame->stride ||
        (size_t)frame->height > SIZE_MAX / frame->stride ||
        (size_t)frame->height * frame->stride > frame->size ||
        (size_t)frame->height > SIZE_MAX / row_bytes) {
        return LIOT_ERR_INVALID_SIZE;
    }
    display_size = row_bytes * frame->height;
    if (display_size > BOND_GIF_PLAYER_MAX_PIXELS) {
        return LIOT_ERR_INVALID_SIZE;
    }
    *row_bytes_out = row_bytes;
    *display_size_out = display_size;
    return LIOT_OK;
}

static liot_err_t bond_gif_player_copy_frame(
    bond_gif_player_t *player,
    const liot_image_display_image_view_t *frame)
{
    size_t row_bytes;
    size_t display_size;
    size_t y;
    liot_err_t ret;

    if (player == NULL) return LIOT_ERR_INVALID_ARG;
    ret = bond_gif_player_frame_layout(frame, &row_bytes, &display_size);
    if (ret != LIOT_OK) return ret;
    if (player->image.data != NULL &&
        (player->image.width != frame->width ||
         player->image.height != frame->height)) {
        return LIOT_ERR_INVALID_SIZE;
    }
    if (player->image.data == NULL) {
        player->image.data = (uint8_t *)liot_osal_malloc(display_size);
        if (player->image.data == NULL) return LIOT_ERR_NO_MEM;
        player->image.capacity = display_size;
        player->image.size = display_size;
        player->image.width = frame->width;
        player->image.height = frame->height;
        player->image.stride = (uint32_t)row_bytes;
        player->image.pixel_format = LIOT_IMAGE_DISPLAY_PIXEL_FORMAT_RGB565;
        player->image.release = bond_gif_player_release;
    }

    if (!player->swap_bytes && frame->stride == row_bytes &&
        player->image.data == NULL) {
        memcpy(player->image.data, frame->data, display_size);
        return LIOT_OK;
    }

    for (y = 0U; y < frame->height; ++y) {
        const uint8_t *source = frame->data + y * frame->stride;
        uint8_t *target = player->image.data + y * row_bytes;
        size_t x;

        if (!player->swap_bytes) {
            memcpy(target, source, row_bytes);
            continue;
        }
        for (x = 0U; x < row_bytes; x += 2U) {
            target[x] = source[x + 1U];
            target[x + 1U] = source[x];
        }
    }
    return LIOT_OK;
}

static void bond_gif_player_release_frame_lease(bond_gif_player_t *player)
{
    if (player == NULL || player->frame_lease.data == NULL) return;
    player->image = (liot_image_display_image_view_t){0};
    liot_image_display_image_view_release(&player->frame_lease);
}

static liot_err_t bond_gif_player_set_frame(
    bond_gif_player_t *player,
    liot_image_display_image_view_t *frame)
{
    size_t row_bytes;
    size_t display_size;
    liot_err_t ret;

    ret = bond_gif_player_frame_layout(frame, &row_bytes, &display_size);
    if (ret != LIOT_OK) return ret;
    if (!player->swap_bytes && frame->stride == row_bytes) {
        player->frame_lease = *frame;
        *frame = (liot_image_display_image_view_t){0};
        player->image = (liot_image_display_image_view_t){
            .data = player->frame_lease.data,
            .capacity = display_size,
            .size = display_size,
            .width = player->frame_lease.width,
            .height = player->frame_lease.height,
            .stride = player->frame_lease.stride,
            .pixel_format = player->frame_lease.pixel_format,
        };
        return LIOT_OK;
    }
    return bond_gif_player_copy_frame(player, frame);
}

liot_err_t bond_gif_player_next(bond_gif_player_t *player)
{
    liot_image_display_image_view_t frame = {0};
    uint32_t duration_ms = 0U;
    bool eos = false;
    liot_err_t ret;
#if defined(LIOT_BOND_GIF_PROFILE) && LIOT_BOND_GIF_PROFILE
    liot_osal_wait_ticks_t started_ticks;
#endif

    if (player == NULL) return LIOT_ERR_INVALID_ARG;
    if (player->session == NULL) return LIOT_ERR_INVALID_STATE;
    if (player->eos) return LIOT_ERR_NOT_FOUND;
    bond_gif_player_release_frame_lease(player);

#if defined(LIOT_BOND_GIF_PROFILE) && LIOT_BOND_GIF_PROFILE
    player->last_frame_borrowed = false;
    player->last_decoder_next_ms = 0U;
    player->last_copy_ms = 0U;
    started_ticks = liot_osal_tick_get();
#endif
    ret = liot_image_display_animated_decoder_next(
        player->session, &frame, &duration_ms, &eos);
#if defined(LIOT_BOND_GIF_PROFILE) && LIOT_BOND_GIF_PROFILE
    player->last_decoder_next_ms = liot_osal_ticks_to_ms(
        liot_osal_tick_get() - started_ticks);
#endif
    if (ret == LIOT_OK && duration_ms == 0U) {
        ret = LIOT_ERR_INVALID_RESPONSE;
    }
#if defined(LIOT_BOND_GIF_PROFILE) && LIOT_BOND_GIF_PROFILE
    started_ticks = liot_osal_tick_get();
#endif
    if (ret == LIOT_OK) ret = bond_gif_player_set_frame(player, &frame);
#if defined(LIOT_BOND_GIF_PROFILE) && LIOT_BOND_GIF_PROFILE
    player->last_copy_ms = liot_osal_ticks_to_ms(
        liot_osal_tick_get() - started_ticks);
    player->last_frame_borrowed = player->frame_lease.data != NULL;
#endif
    liot_image_display_image_view_release(&frame);
    if (ret != LIOT_OK) {
        if (player->session != NULL) {
            (void)liot_image_display_animated_decoder_close(&player->session);
        }
        return ret;
    }
    player->period_ms = duration_ms;
    player->eos = eos;
    return LIOT_OK;
}

liot_err_t bond_gif_player_rewind(bond_gif_player_t *player)
{
    liot_err_t ret;

    if (player == NULL) return LIOT_ERR_INVALID_ARG;
    if (player->session == NULL || !player->eos) return LIOT_ERR_INVALID_STATE;

    bond_gif_player_release_frame_lease(player);
    ret = liot_image_display_animated_decoder_rewind(player->session);
    if (ret != LIOT_OK) {
        (void)liot_image_display_animated_decoder_close(&player->session);
        return ret;
    }
    player->eos = false;
    return bond_gif_player_next(player);
}

liot_err_t bond_gif_player_open(bond_gif_player_t *player,
                                const char *path,
                                bool swap_bytes)
{
    const liot_image_display_decode_limits_t limits = {
        .max_width = BOND_GIF_PLAYER_MAX_WIDTH,
        .max_height = BOND_GIF_PLAYER_MAX_HEIGHT,
        .max_decoded_bytes = BOND_GIF_PLAYER_MAX_PIXELS,
        .max_compressed_bytes = BOND_GIF_PLAYER_MAX_INPUT_BYTES,
    };
    liot_err_t ret;

    if (player == NULL || path == NULL || path[0] == '\0') {
        return LIOT_ERR_INVALID_ARG;
    }
    if (player->session != NULL || player->image.data != NULL ||
        player->frame_lease.data != NULL) {
        return LIOT_ERR_INVALID_STATE;
    }
    player->swap_bytes = swap_bytes;
    ret = liot_image_display_animated_decoder_open_path(path, &limits,
                                                        &player->session);
    if (ret != LIOT_OK) return ret;
    ret = bond_gif_player_next(player);
    if (ret != LIOT_OK) bond_gif_player_close(player);
    return ret;
}

liot_err_t bond_gif_player_open_memory(bond_gif_player_t *player,
                                       const uint8_t *data,
                                       size_t size,
                                       bool swap_bytes)
{
    const liot_image_display_decode_limits_t limits = {
        .max_width = BOND_GIF_PLAYER_MAX_WIDTH,
        .max_height = BOND_GIF_PLAYER_MAX_HEIGHT,
        .max_decoded_bytes = BOND_GIF_PLAYER_MAX_PIXELS,
        .max_compressed_bytes = BOND_GIF_PLAYER_MAX_INPUT_BYTES,
    };
    liot_err_t ret;

    if (player == NULL || data == NULL || size == 0U) {
        return LIOT_ERR_INVALID_ARG;
    }
    if (player->session != NULL || player->image.data != NULL ||
        player->frame_lease.data != NULL) {
        return LIOT_ERR_INVALID_STATE;
    }
    player->swap_bytes = swap_bytes;
    ret = liot_image_display_animated_decoder_open_memory(
        data, size, &limits, &player->session);
    if (ret != LIOT_OK) return ret;
    ret = bond_gif_player_next(player);
    if (ret != LIOT_OK) bond_gif_player_close(player);
    return ret;
}

void bond_gif_player_finish(bond_gif_player_t *player)
{
    if (player == NULL) return;
    if (player->session != NULL) {
        (void)liot_image_display_animated_decoder_close(&player->session);
    }
}

void bond_gif_player_close(bond_gif_player_t *player)
{
    if (player == NULL) return;
    bond_gif_player_finish(player);
    liot_image_display_image_view_release(&player->frame_lease);
    liot_image_display_image_view_release(&player->image);
    *player = (bond_gif_player_t){0};
}
