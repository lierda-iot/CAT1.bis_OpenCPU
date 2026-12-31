#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "liot_image_display.h"

#define BOND_GIF_PLAYER_MAX_WIDTH 112U
#define BOND_GIF_PLAYER_MAX_HEIGHT 112U
#define BOND_GIF_PLAYER_MAX_PIXELS \
    (BOND_GIF_PLAYER_MAX_WIDTH * BOND_GIF_PLAYER_MAX_HEIGHT * 2U)

typedef struct {
    liot_image_display_animated_decoder_t session;
    liot_image_display_image_view_t image;
    liot_image_display_image_view_t frame_lease;
    uint32_t period_ms;
    bool eos;
    bool swap_bytes;
#if defined(LIOT_BOND_GIF_PROFILE) && LIOT_BOND_GIF_PROFILE
    bool last_frame_borrowed;
    uint32_t last_decoder_next_ms;
    uint32_t last_copy_ms;
#endif
} bond_gif_player_t;

liot_err_t bond_gif_player_open(bond_gif_player_t *player,
                                const char *path,
                                bool swap_bytes);
liot_err_t bond_gif_player_open_memory(bond_gif_player_t *player,
                                       const uint8_t *data,
                                       size_t size,
                                       bool swap_bytes);
liot_err_t bond_gif_player_next(bond_gif_player_t *player);
liot_err_t bond_gif_player_rewind(bond_gif_player_t *player);
void bond_gif_player_finish(bond_gif_player_t *player);
void bond_gif_player_close(bond_gif_player_t *player);
