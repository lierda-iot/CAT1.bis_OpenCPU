/**
 * @file bl6178_info.h
 * @brief Read-only BL6178 version information helpers
 *
 * @details
 * These helpers are additive to the vendor driver. They do not alter the
 * existing init, get_ic_info or firmware update paths. Callers read the
 * firmware triple from the three bytes at 0xB6..0xB8.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-20
 * @version 1.0
 */

#ifndef BL6178_INFO_H
#define BL6178_INFO_H

#include <stdbool.h>
#include <stdint.h>

#include "liot_tp.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool valid;
    uint8_t fw_main;
    uint8_t fw_argu;
    uint8_t prj_id;
    uint16_t fw_size;
    uint16_t checksum;
} bl6178_builtin_fw_info_t;

/**
 * @brief Metadata of the BL6178 firmware blob built into this image.
 *
 * Pure memory read of the arrays in bl_fw.h; no I2C, no Flash access.
 */
bool bl6178_get_builtin_fw_info(bl6178_builtin_fw_info_t *out);

/**
 * @brief Read the live firmware version triple from the controller.
 *
 * Registers: fw_main/fw_argu/prj_id at 0xB6..0xB8. The read must succeed;
 * on failure the outputs are zeroed and false is returned. No registers are
 * written and the existing driver state is not changed.
 */
bool bl6178_read_version(liot_tp_handle_t handle, uint8_t fw[3]);

#ifdef __cplusplus
}
#endif

#endif /* BL6178_INFO_H */
