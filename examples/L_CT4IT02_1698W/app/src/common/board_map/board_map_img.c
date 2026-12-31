#include "board_map_img.h"

/* The pixels live in board_map_360.rgb565 and are pasted in by the assembler
   (board_map_img_blob.c). This translation unit is what keeps the blob alive
   under --gc-sections: it is the only reference to the symbol. */
extern const uint8_t board_map_360_data[];

const lv_img_dsc_t board_map_img = {
    .header.always_zero = 0,
    .header.w = 360,
    .header.h = 360,
    .header.cf = LV_IMG_CF_TRUE_COLOR,
    .data_size = 360u * 360u * 2u,
    .data = board_map_360_data,
};
