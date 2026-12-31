#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "liot_error.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct liot_image_display *liot_image_display_handle_t;
typedef struct liot_image_display_animated_decoder *liot_image_display_animated_decoder_t;

typedef struct {
    uint8_t *data;
    size_t capacity;
    size_t size;
    uint32_t width;
    uint32_t height;
    uint32_t stride;
    uint32_t pixel_format;
    void *owner;
    void (*release)(void *owner, uint8_t *data);
} liot_image_display_image_view_t;

typedef enum {
    LIOT_IMAGE_DISPLAY_PIXEL_FORMAT_UNKNOWN = 0U,
    LIOT_IMAGE_DISPLAY_PIXEL_FORMAT_RGB565 = 1U,
} liot_image_display_pixel_format_t;

typedef struct {
    uint32_t max_width;
    uint32_t max_height;
    size_t max_decoded_bytes;
    size_t max_compressed_bytes;
} liot_image_display_decode_limits_t;

typedef enum {
    LIOT_IMAGE_DISPLAY_MEDIA_UNKNOWN = 0,
    LIOT_IMAGE_DISPLAY_MEDIA_JPG,
    LIOT_IMAGE_DISPLAY_MEDIA_GIF,
    LIOT_IMAGE_DISPLAY_MEDIA_PNG,
    LIOT_IMAGE_DISPLAY_MEDIA_BMP,
} liot_image_display_media_t;

typedef enum {
    LIOT_IMAGE_DISPLAY_CAP_PROBE = 1U << 0,
    LIOT_IMAGE_DISPLAY_CAP_STATIC_DECODE = 1U << 1,
    LIOT_IMAGE_DISPLAY_CAP_ANIMATED_DECODE = 1U << 2,
} liot_image_display_capability_bits_t;

typedef struct {
    uint32_t capability_bits;
    uint32_t max_width;
    uint32_t max_height;
    uint32_t max_decoded_bytes;
} liot_image_display_media_capability_t;

typedef enum {
    LIOT_IMAGE_DISPLAY_SOURCE_AUTO = 0,
    LIOT_IMAGE_DISPLAY_SOURCE_SPIFFS_ONLY,
    LIOT_IMAGE_DISPLAY_SOURCE_SD_ONLY,
} liot_image_display_source_t;

typedef enum {
    LIOT_IMAGE_DISPLAY_ACTION_NEXT = 0,
    LIOT_IMAGE_DISPLAY_ACTION_CLOSE = 1,
} liot_image_display_action_t;

typedef void (*liot_image_display_action_cb_t)(liot_image_display_handle_t handle,
                                               liot_image_display_action_t action,
                                               void *user_ctx);

typedef struct {
    const char *resource_path;
    liot_image_display_media_t media_type;
    uint32_t expected_width;
    uint32_t expected_height;
    bool replace_current;
} liot_image_display_show_resource_request_t;

typedef void (*liot_image_display_show_resource_cb_t)(
    liot_image_display_handle_t handle,
    liot_err_t result,
    void *user_ctx);

typedef struct {
    liot_image_display_source_t source;
    const char *spiffs_dir;
    const char *sd_subdir;
    uint32_t max_files;
    uint32_t max_path_len;
    uint32_t slideshow_interval_ms;
    uint32_t rescan_interval_ms;
    uint32_t stable_scan_count;
    bool auto_bootstrap;
    bool slideshow_enable;
    bool shuffle_enable;
    bool show_status_label;
    liot_image_display_action_cb_t action_cb;
    void *action_user_ctx;
} liot_image_display_config_t;

#define LIOT_IMAGE_DISPLAY_CONFIG_DEFAULT() { \
    .source = LIOT_IMAGE_DISPLAY_SOURCE_AUTO, \
    .spiffs_dir = "/spiffs/image_display", \
    .sd_subdir = "images", \
    .max_files = 32U, \
    .max_path_len = 256U, \
    .slideshow_interval_ms = 60000U, \
    .rescan_interval_ms = 3000U, \
    .stable_scan_count = 2U, \
    .auto_bootstrap = true, \
    .slideshow_enable = true, \
    .shuffle_enable = false, \
    .show_status_label = true, \
    .action_cb = NULL, \
    .action_user_ctx = NULL, \
}

liot_err_t liot_image_display_start(const liot_image_display_config_t *config,
                                    liot_image_display_handle_t *out_handle);
liot_err_t liot_image_display_stop(liot_image_display_handle_t handle);
liot_err_t liot_image_display_next(liot_image_display_handle_t handle);
liot_err_t liot_image_display_previous(liot_image_display_handle_t handle);
liot_err_t liot_image_display_set_paused(liot_image_display_handle_t handle, bool paused);

/* Reserved contract; implementation is enabled after platform resource ports are ready. */
liot_err_t liot_image_display_show_resource(
    liot_image_display_handle_t handle,
    const liot_image_display_show_resource_request_t *request,
    liot_image_display_show_resource_cb_t done_cb,
    void *user_ctx);

liot_err_t liot_image_display_get_capability(
    liot_image_display_media_t media,
    liot_image_display_media_capability_t *out_capability);

/* Animated decoder frames and static RGB565 assets share one validated view. */
liot_err_t liot_image_display_animated_decoder_open_path(
    const char *path,
    const liot_image_display_decode_limits_t *limits,
    liot_image_display_animated_decoder_t *out_decoder);
/* Opens an animated image from an encoded memory buffer. The backend copies
 * the payload; max_compressed_bytes is checked before copying when non-zero. */
liot_err_t liot_image_display_animated_decoder_open_memory(
    const uint8_t *data,
    size_t size,
    const liot_image_display_decode_limits_t *limits,
    liot_image_display_animated_decoder_t *out_decoder);
/* Release out_frame before requesting another frame from this decoder. */
liot_err_t liot_image_display_animated_decoder_next(
    liot_image_display_animated_decoder_t decoder,
    liot_image_display_image_view_t *out_frame,
    uint32_t *out_duration_ms,
    bool *out_end_of_stream);
liot_err_t liot_image_display_animated_decoder_rewind(
    liot_image_display_animated_decoder_t decoder);
/* Closes and clears the handle; safe for an empty handle. */
liot_err_t liot_image_display_animated_decoder_close(
    liot_image_display_animated_decoder_t *decoder);
/* Returns a non-owning view; keep the source data alive until the view is released. */
liot_err_t liot_image_display_bind_static_rgb565(
    const uint8_t *data,
    size_t size,
    uint32_t width,
    uint32_t height,
    uint32_t stride,
    liot_image_display_image_view_t *out_image);
void liot_image_display_image_view_release(liot_image_display_image_view_t *image);

liot_image_display_media_t liot_image_display_media_from_extension(
    const char *extension);

#ifdef __cplusplus
}
#endif
