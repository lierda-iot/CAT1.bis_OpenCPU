/**
 * @file demo_extflash_config.h
 * @brief Every board number the extflash demo needs, in one place.
 *
 * Only constants live here: SPI port, flash geometry, the two test windows and
 * the boot delay. Nothing else in the demo may hard-code these values, so a new
 * board or a different partition needs exactly one edit.
 *
 * The GPIO pads (rails and SPI) belong to the lifecycle manager, because that is
 * the only file that touches them: demo_extflash_mgr.c.
 */

#ifndef DEMO_EXTFLASH_CONFIG_H
#define DEMO_EXTFLASH_CONFIG_H

/* ---- the chip on this board -------------------------------------------------
 * P25Q64: 8 MB SPI NOR wired to SPI1. The demo never assumes a smaller part:
 * every offset below is checked against DEMO_EXTFLASH_TOTAL_SIZE by review.
 */
#define DEMO_EXTFLASH_CHIP_NAME         "P25Q64_8MB"
#define DEMO_EXTFLASH_SPI_PORT          (1U)
#define DEMO_EXTFLASH_BASE_ADDR         (0x000000U)
#define DEMO_EXTFLASH_TOTAL_SIZE        (0x800000U)
#define DEMO_EXTFLASH_SECTOR_SIZE       (4096U)

/* ---- boot and log identity ------------------------------------------------ */
#define DEMO_EXTFLASH_BOOT_DELAY_MS     (2000U)
#define DEMO_EXTFLASH_LOG_PREFIX        "[demo_extflash]"

/* ---- raw shape: the two windows the erase/write/read test uses ------------- */
#define DEMO_EXTFLASH_RAW_OFFSET        (0x000000U)  /* 256 B write-read-verify */
#define DEMO_EXTFLASH_RAW_SIZE          (256U)
#define DEMO_EXTFLASH_RAW_RMW_OFFSET    (0x001000U)  /* one full 4 KB sector     */
#define DEMO_EXTFLASH_RAW_RMW_EDIT_POS  (100U)       /* bytes edited in place    */
#define DEMO_EXTFLASH_RAW_SEED          (0x31U)
#define DEMO_EXTFLASH_RAW_RMW_SEED      (0x51U)

/* ---- fs shape: the LittleFS window ----------------------------------------
 * WARNING: this window starts exactly where the product photo library starts
 * (BAJI_FLASH_LFS_BASE in driver/src/lvgl/baji_photo/baji_photo_config.h).
 * The fs shape formats the window once when the mount check fails, so it must
 * never be compiled together with HWDEMO_LVGL_PHOTO_LFS_EN - the project
 * Makefile enforces that with an $(error).
 */
#define DEMO_EXTFLASH_FS_BASE_ADDR      (0x010000U)
#define DEMO_EXTFLASH_FS_TOTAL_SIZE     (0x200000U)
#define DEMO_EXTFLASH_FS_BLOCK_SIZE     (4096U)
#define DEMO_EXTFLASH_FS_READ_SIZE      (256U)
#define DEMO_EXTFLASH_FS_PROG_SIZE      (256U)
#define DEMO_EXTFLASH_FS_TEST_DIR       "/flash"
#define DEMO_EXTFLASH_FS_TEST_FILE      "/flash/p25q64_basic.bin"
#define DEMO_EXTFLASH_FS_TEST_SIZE      (640U)
#define DEMO_EXTFLASH_FS_SEED           (0x41U)

#endif /* DEMO_EXTFLASH_CONFIG_H */
