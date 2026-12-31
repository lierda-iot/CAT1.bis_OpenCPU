/**
 * @file demo_extflash.c
 * @brief Single external-flash demo for L_CT4IT02_1698W (onboard P25Q64, 8 MB).
 *
 * One switch, one entry thread, one log prefix. The switch picks exactly one
 * shape at compile time, so no firmware ever runs both:
 *
 *   HWDEMO_EXTFLASH_EN=y                          -> raw: erase / write / read / RMW
 *   HWDEMO_EXTFLASH_EN=y HWDEMO_EXTFLASH_MODE=fs  -> fs : LittleFS mount / file / dir
 *
 * Layout of this file, top to bottom:
 *   1. common section - flash cfg, tick helpers, mode identity
 *   2. shape section  - exactly one of the two branches is compiled
 *   3. entry section  - liot_extflash_demo_thread(): boot delay, lifecycle, one
 *                       call to demo_extflash_run(), SUMMARY line, teardown
 *
 * The shape sections never own the lifecycle (init/lock/unlock/deinit belongs to
 * the entry section) and never call each other, which is what keeps them
 * independently readable while sharing one file.
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "lierda_app_main.h"
#include "liot_external_flash.h"
#include "liot_external_flash_fs.h"
#include "liot_os.h"

#include "demo_extflash_config.h"
#include "demo_extflash_core.h"
#include "demo_extflash_mgr.h"

/* The compiled shape decides both the log tag and the manager owner tag, so
 * neither ever has to be spelled out twice. */
#ifdef DEMO_EXTFLASH_MODE_FS
#define DEMO_EXTFLASH_MODE_STR          "fs"
#define DEMO_EXTFLASH_OWNER             DEMO_EXTFLASH_MGR_OWNER_FS
#else
#define DEMO_EXTFLASH_MODE_STR          "raw"
#define DEMO_EXTFLASH_OWNER             DEMO_EXTFLASH_MGR_OWNER_RAW
#endif

/* ========================================================================== */
/* 1. common section                                                          */
/* ========================================================================== */

/* The manager copies this, so it may stay const here. */
static const liot_ext_flash_cfg_t g_demo_extflash_flash_cfg = {
    .spi_port = DEMO_EXTFLASH_SPI_PORT,
    .base_addr = DEMO_EXTFLASH_BASE_ADDR,
    .total_size = DEMO_EXTFLASH_TOTAL_SIZE,
};

static uint32_t demo_extflash_tick_now(void)
{
    return liot_rtos_get_system_tick();
}

static uint32_t demo_extflash_tick_elapsed(uint32_t start_tick)
{
    return demo_extflash_core_tick_elapsed(demo_extflash_tick_now(), start_tick);
}

/* ========================================================================== */
/* 2. shape section: LittleFS                                                 */
/* ========================================================================== */

#ifdef DEMO_EXTFLASH_MODE_FS

static const liot_ext_fs_cfg_t g_demo_extflash_fs_cfg = {
    .base_addr = DEMO_EXTFLASH_FS_BASE_ADDR,
    .total_size = DEMO_EXTFLASH_FS_TOTAL_SIZE,
    .block_size = DEMO_EXTFLASH_FS_BLOCK_SIZE,
    .read_size = DEMO_EXTFLASH_FS_READ_SIZE,
    .prog_size = DEMO_EXTFLASH_FS_PROG_SIZE,
};

static int32_t demo_extflash_ensure_dir(const char *dir_path)
{
    liot_stat_ext_s st;
    int ret;

    ret = liot_mkdir_ext(dir_path, 0);
    if (ret == LIOT_EXTFLASH_OK)
    {
        return 0;
    }

    memset(&st, 0, sizeof(st));
    ret = liot_stat_ext(dir_path, &st);
    if ((ret == LIOT_EXTFLASH_OK) && (st.type == LIOT_EXTFLASH_TYPE_DIR))
    {
        return 0;
    }

    return LIOT_EXTFLASH_MKDIR_FAIL;
}

static void demo_extflash_cleanup_file_ops(LFILE_EXT *fd, LDIR_EXT **dir)
{
    if ((dir != NULL) && (*dir != NULL))
    {
        (void)liot_closedir_ext(*dir);
        *dir = NULL;
    }

    if ((fd != NULL) && (*fd > 0))
    {
        (void)liot_fclose_ext(*fd);
        *fd = -1;
    }
}

/* Mount, prove a file round trip, list the directory, then put the window back.
 * Everything below runs with the access lock already held by the entry section. */
static int32_t demo_extflash_run(void)
{
    uint8_t *write_buf = NULL;
    uint8_t *read_buf = NULL;
    LFILE_EXT fd = -1;
    LDIR_EXT *dir = NULL;
    ldirent_ext *entry = NULL;
    uint32_t tick_start;
    uint32_t mount_ticks = 0U;
    uint32_t write_ticks = 0U;
    uint32_t read_ticks = 0U;
    uint32_t verify_ticks = 0U;
    int ret;
    bool fs_ready = false;

    liot_trace("%s stage=fs window base=0x%06lX total=0x%06lX\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)DEMO_EXTFLASH_FS_BASE_ADDR,
               (unsigned long)DEMO_EXTFLASH_FS_TOTAL_SIZE);

    tick_start = demo_extflash_tick_now();
    ret = liot_finit_ext(&g_demo_extflash_fs_cfg);
    mount_ticks = demo_extflash_tick_elapsed(tick_start);
    if (ret != LIOT_EXTFLASH_OK)
    {
        liot_trace("%s stage=fs step=mount FAIL ret=%d tick=%lu\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   ret,
                   (unsigned long)mount_ticks);
        /* Say exactly what is about to be destroyed before doing it: this
         * window is the same one the product photo library uses. */
        liot_trace("%s stage=fs WARN format base=0x%06lX total=0x%06lX - LittleFS data there is lost\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)DEMO_EXTFLASH_FS_BASE_ADDR,
                   (unsigned long)DEMO_EXTFLASH_FS_TOTAL_SIZE);

        ret = liot_fformat_ext();
        if (ret != LIOT_EXTFLASH_OK)
        {
            liot_trace("%s stage=fs step=format FAIL ret=%d\n", DEMO_EXTFLASH_LOG_PREFIX, ret);
            goto cleanup;
        }

        (void)liot_fdeinit_ext();
        tick_start = demo_extflash_tick_now();
        ret = liot_finit_ext(&g_demo_extflash_fs_cfg);
        mount_ticks += demo_extflash_tick_elapsed(tick_start);
        if (ret != LIOT_EXTFLASH_OK)
        {
            liot_trace("%s stage=fs step=mount retry FAIL ret=%d\n", DEMO_EXTFLASH_LOG_PREFIX, ret);
            goto cleanup;
        }
    }
    fs_ready = true;

    liot_trace("%s stage=fs step=mount ok free=%d tick=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               liot_exflash_free_size_get(),
               (unsigned long)mount_ticks);

    ret = demo_extflash_ensure_dir(DEMO_EXTFLASH_FS_TEST_DIR);
    if (ret != 0)
    {
        liot_trace("%s stage=fs step=mkdir FAIL path=%s ret=%d\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   DEMO_EXTFLASH_FS_TEST_DIR,
                   ret);
        goto cleanup;
    }

    write_buf = (uint8_t *)malloc(DEMO_EXTFLASH_FS_TEST_SIZE);
    read_buf = (uint8_t *)malloc(DEMO_EXTFLASH_FS_TEST_SIZE);
    if ((write_buf == NULL) || (read_buf == NULL))
    {
        liot_trace("%s stage=fs step=malloc FAIL size=%lu\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)DEMO_EXTFLASH_FS_TEST_SIZE);
        ret = LIOT_EXTFLASH_ERROR_GENERAL;
        goto cleanup;
    }

    demo_extflash_core_fill_pattern(write_buf, DEMO_EXTFLASH_FS_TEST_SIZE, DEMO_EXTFLASH_FS_SEED, 3U);
    memset(read_buf, 0x00, DEMO_EXTFLASH_FS_TEST_SIZE);

    fd = liot_fopen_ext(DEMO_EXTFLASH_FS_TEST_FILE, "w+");
    if (fd <= 0)
    {
        liot_trace("%s stage=fs step=open FAIL file=%s fd=%d\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   DEMO_EXTFLASH_FS_TEST_FILE,
                   (int)fd);
        ret = LIOT_EXTFLASH_OPEN_FAIL;
        goto cleanup;
    }

    tick_start = demo_extflash_tick_now();
    ret = liot_fwrite_ext(write_buf, DEMO_EXTFLASH_FS_TEST_SIZE, 1, fd);
    write_ticks = demo_extflash_tick_elapsed(tick_start);
    if (ret != (int)DEMO_EXTFLASH_FS_TEST_SIZE)
    {
        liot_trace("%s stage=fs step=write FAIL size=%lu ret=%d tick=%lu\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)DEMO_EXTFLASH_FS_TEST_SIZE,
                   ret,
                   (unsigned long)write_ticks);
        ret = LIOT_EXTFLASH_WRITE_FAIL;
        goto cleanup;
    }

    ret = liot_fseek_ext(fd, 0, LIOT_EXTFLASH_SEEK_SET);
    if (ret < 0)
    {
        liot_trace("%s stage=fs step=seek FAIL file=%s ret=%d\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   DEMO_EXTFLASH_FS_TEST_FILE,
                   ret);
        ret = LIOT_EXTFLASH_SEEK_FAIL;
        goto cleanup;
    }

    tick_start = demo_extflash_tick_now();
    ret = liot_fread_ext(read_buf, DEMO_EXTFLASH_FS_TEST_SIZE, 1, fd);
    read_ticks = demo_extflash_tick_elapsed(tick_start);
    if (ret != (int)DEMO_EXTFLASH_FS_TEST_SIZE)
    {
        liot_trace("%s stage=fs step=read FAIL size=%lu ret=%d tick=%lu\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)DEMO_EXTFLASH_FS_TEST_SIZE,
                   ret,
                   (unsigned long)read_ticks);
        ret = LIOT_EXTFLASH_READ_FAIL;
        goto cleanup;
    }

    tick_start = demo_extflash_tick_now();
    ret = (memcmp(write_buf, read_buf, DEMO_EXTFLASH_FS_TEST_SIZE) == 0)
              ? 0
              : LIOT_EXTFLASH_READ_FAIL;
    verify_ticks = demo_extflash_tick_elapsed(tick_start);
    if (ret != 0)
    {
        liot_trace("%s stage=fs step=verify FAIL size=%lu tick=%lu\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)DEMO_EXTFLASH_FS_TEST_SIZE,
                   (unsigned long)verify_ticks);
        goto cleanup;
    }

    ret = liot_fclose_ext(fd);
    if (ret != LIOT_EXTFLASH_OK)
    {
        liot_trace("%s stage=fs step=close FAIL file=%s ret=%d\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   DEMO_EXTFLASH_FS_TEST_FILE,
                   ret);
        fd = -1;
        goto cleanup;
    }
    fd = -1;

    liot_trace("%s stage=fs file_basic pass size=%lu write_tick=%lu read_tick=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)DEMO_EXTFLASH_FS_TEST_SIZE,
               (unsigned long)write_ticks,
               (unsigned long)read_ticks);

    dir = liot_opendir_ext(DEMO_EXTFLASH_FS_TEST_DIR);
    if (dir != NULL)
    {
        liot_trace("%s stage=fs dir list path=%s\n", DEMO_EXTFLASH_LOG_PREFIX, DEMO_EXTFLASH_FS_TEST_DIR);
        while ((entry = liot_readdir_ext(dir)) != NULL)
        {
            liot_trace("%s stage=fs dir entry name=%s type=%d\n",
                       DEMO_EXTFLASH_LOG_PREFIX,
                       entry->d_name,
                       entry->d_type);
        }
        liot_closedir_ext(dir);
        dir = NULL;
    }

    ret = 0;

cleanup:
    demo_extflash_cleanup_file_ops(&fd, &dir);

    if (fs_ready)
    {
        liot_trace("%s stage=fs cleanup remove file=%s ret=%d\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   DEMO_EXTFLASH_FS_TEST_FILE,
                   liot_remove_ext(DEMO_EXTFLASH_FS_TEST_FILE));
        liot_trace("%s stage=fs cleanup remove dir=%s ret=%d\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   DEMO_EXTFLASH_FS_TEST_DIR,
                   liot_remove_ext(DEMO_EXTFLASH_FS_TEST_DIR));
        (void)liot_fdeinit_ext();
    }

    if (write_buf != NULL)
    {
        free(write_buf);
    }
    if (read_buf != NULL)
    {
        free(read_buf);
    }

    return (int32_t)ret;
}

#else /* raw */

/* ========================================================================== */
/* 2. shape section: raw erase / write / read / read-modify-write             */
/* ========================================================================== */

/* The four helpers below are the only places that time a flash call and log its
 * outcome, so every step reports the same fields and the budget stays at four
 * dynamic arguments per line. */

static int32_t demo_extflash_raw_erase(uint32_t offset, uint32_t size, uint32_t *ticks)
{
    uint32_t start_tick;
    uint32_t step_ticks;
    int32_t ret;

    start_tick = demo_extflash_tick_now();
    ret = (int32_t)liot_flash_erase_ext(offset, size);
    step_ticks = demo_extflash_tick_elapsed(start_tick);
    *ticks += step_ticks;

    if (ret != 0)
    {
        liot_trace("%s stage=raw step=erase FAIL offset=0x%06lX size=%lu ret=%ld\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)offset,
                   (unsigned long)size,
                   (long)ret);
        return ret;
    }

    liot_trace("%s stage=raw step=erase ok offset=0x%06lX tick=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)offset,
               (unsigned long)step_ticks);
    return 0;
}

static int32_t demo_extflash_raw_write(uint8_t *buffer, uint32_t offset, uint32_t size, uint32_t *ticks)
{
    uint32_t start_tick;
    uint32_t step_ticks;
    int32_t ret;

    start_tick = demo_extflash_tick_now();
    ret = (int32_t)liot_flash_write_ext(buffer, offset, size);
    step_ticks = demo_extflash_tick_elapsed(start_tick);
    *ticks += step_ticks;

    if (ret != 0)
    {
        liot_trace("%s stage=raw step=write FAIL offset=0x%06lX size=%lu ret=%ld\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)offset,
                   (unsigned long)size,
                   (long)ret);
        return ret;
    }

    liot_trace("%s stage=raw step=write ok offset=0x%06lX size=%lu tick=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)offset,
               (unsigned long)size,
               (unsigned long)step_ticks);
    return 0;
}

static int32_t demo_extflash_raw_read(uint8_t *buffer, uint32_t offset, uint32_t size, uint32_t *ticks)
{
    uint32_t start_tick;
    uint32_t step_ticks;
    int32_t ret;

    start_tick = demo_extflash_tick_now();
    ret = (int32_t)liot_flash_read_ext(buffer, offset, size);
    step_ticks = demo_extflash_tick_elapsed(start_tick);
    *ticks += step_ticks;

    if (ret != 0)
    {
        liot_trace("%s stage=raw step=read FAIL offset=0x%06lX size=%lu ret=%ld\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)offset,
                   (unsigned long)size,
                   (long)ret);
        return ret;
    }

    liot_trace("%s stage=raw step=read ok offset=0x%06lX size=%lu tick=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)offset,
               (unsigned long)size,
               (unsigned long)step_ticks);
    return 0;
}

static int32_t demo_extflash_raw_verify(const uint8_t *expect,
                                        const uint8_t *actual,
                                        uint32_t offset,
                                        uint32_t size,
                                        uint32_t *ticks)
{
    uint32_t start_tick;
    uint32_t step_ticks;
    int32_t ret;

    start_tick = demo_extflash_tick_now();
    ret = (memcmp(expect, actual, size) == 0) ? 0 : -1;
    step_ticks = demo_extflash_tick_elapsed(start_tick);
    *ticks += step_ticks;

    if (ret != 0)
    {
        liot_trace("%s stage=raw step=verify FAIL offset=0x%06lX size=%lu\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)offset,
                   (unsigned long)size);
        return ret;
    }

    liot_trace("%s stage=raw step=verify ok offset=0x%06lX size=%lu tick=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)offset,
               (unsigned long)size,
               (unsigned long)step_ticks);
    return 0;
}

/* Two 256 B staging buffers live on this task's stack (512 B of its 10 KB
 * budget); the 4 KB sector work uses heap that is always freed before return. */
static int32_t demo_extflash_run(void)
{
    uint8_t write_buf[DEMO_EXTFLASH_RAW_SIZE];
    uint8_t read_buf[DEMO_EXTFLASH_RAW_SIZE];
    uint8_t *rmw_buf = NULL;
    uint8_t *verify_buf = NULL;
    uint32_t erase_ticks = 0U;
    uint32_t write_ticks = 0U;
    uint32_t read_ticks = 0U;
    uint32_t verify_ticks = 0U;
    int32_t ret;

    /* --- round trip 1: erase, write 256 B, read back, compare ------------- */
    demo_extflash_core_fill_pattern(write_buf, DEMO_EXTFLASH_RAW_SIZE, DEMO_EXTFLASH_RAW_SEED, 1U);

    ret = demo_extflash_raw_erase(DEMO_EXTFLASH_RAW_OFFSET, DEMO_EXTFLASH_SECTOR_SIZE, &erase_ticks);
    if (ret != 0)
    {
        return ret;
    }

    ret = demo_extflash_raw_write(write_buf, DEMO_EXTFLASH_RAW_OFFSET, DEMO_EXTFLASH_RAW_SIZE, &write_ticks);
    if (ret != 0)
    {
        return ret;
    }

    memset(read_buf, 0x00, sizeof(read_buf));
    ret = demo_extflash_raw_read(read_buf, DEMO_EXTFLASH_RAW_OFFSET, DEMO_EXTFLASH_RAW_SIZE, &read_ticks);
    if (ret != 0)
    {
        return ret;
    }

    ret = demo_extflash_raw_verify(write_buf,
                                   read_buf,
                                   DEMO_EXTFLASH_RAW_OFFSET,
                                   DEMO_EXTFLASH_RAW_SIZE,
                                   &verify_ticks);
    if (ret != 0)
    {
        return ret;
    }

    liot_trace("%s stage=raw raw_basic pass offset=0x%06lX size=%lu tail=0x%x\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)DEMO_EXTFLASH_RAW_OFFSET,
               (unsigned long)DEMO_EXTFLASH_RAW_SIZE,
               (unsigned int)read_buf[DEMO_EXTFLASH_RAW_SIZE - 1U]);

    /* --- round trip 2: read-modify-write one whole 4 KB sector ------------- */
    rmw_buf = (uint8_t *)malloc(DEMO_EXTFLASH_SECTOR_SIZE * 2U);
    if (rmw_buf == NULL)
    {
        liot_trace("%s stage=raw step=malloc FAIL size=%lu\n",
                   DEMO_EXTFLASH_LOG_PREFIX,
                   (unsigned long)(DEMO_EXTFLASH_SECTOR_SIZE * 2U));
        return -2;
    }
    verify_buf = rmw_buf + DEMO_EXTFLASH_SECTOR_SIZE;

    demo_extflash_core_fill_pattern(rmw_buf, DEMO_EXTFLASH_SECTOR_SIZE, DEMO_EXTFLASH_RAW_RMW_SEED, 1U);

    ret = demo_extflash_raw_erase(DEMO_EXTFLASH_RAW_RMW_OFFSET, DEMO_EXTFLASH_SECTOR_SIZE, &erase_ticks);
    if (ret != 0)
    {
        goto out;
    }

    ret = demo_extflash_raw_write(rmw_buf,
                                  DEMO_EXTFLASH_RAW_RMW_OFFSET,
                                  DEMO_EXTFLASH_SECTOR_SIZE,
                                  &write_ticks);
    if (ret != 0)
    {
        goto out;
    }

    memset(verify_buf, 0x00, DEMO_EXTFLASH_SECTOR_SIZE);
    ret = demo_extflash_raw_read(verify_buf,
                                 DEMO_EXTFLASH_RAW_RMW_OFFSET,
                                 DEMO_EXTFLASH_SECTOR_SIZE,
                                 &read_ticks);
    if (ret != 0)
    {
        goto out;
    }

    ret = demo_extflash_raw_verify(rmw_buf,
                                   verify_buf,
                                   DEMO_EXTFLASH_RAW_RMW_OFFSET,
                                   DEMO_EXTFLASH_SECTOR_SIZE,
                                   &verify_ticks);
    if (ret != 0)
    {
        goto out;
    }

    /* Change four bytes in place, then erase/write/read again: the only way the
     * new pattern can survive is if the whole sector (not just the patch) was
     * written back. */
    rmw_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 0U] = 0xAAU;
    rmw_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 1U] = 0xBBU;
    rmw_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 2U] = 0xCCU;
    rmw_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 3U] = 0xDDU;

    ret = demo_extflash_raw_erase(DEMO_EXTFLASH_RAW_RMW_OFFSET, DEMO_EXTFLASH_SECTOR_SIZE, &erase_ticks);
    if (ret != 0)
    {
        goto out;
    }

    ret = demo_extflash_raw_write(rmw_buf,
                                  DEMO_EXTFLASH_RAW_RMW_OFFSET,
                                  DEMO_EXTFLASH_SECTOR_SIZE,
                                  &write_ticks);
    if (ret != 0)
    {
        goto out;
    }

    memset(verify_buf, 0x00, DEMO_EXTFLASH_SECTOR_SIZE);
    ret = demo_extflash_raw_read(verify_buf,
                                 DEMO_EXTFLASH_RAW_RMW_OFFSET,
                                 DEMO_EXTFLASH_SECTOR_SIZE,
                                 &read_ticks);
    if (ret != 0)
    {
        goto out;
    }

    ret = demo_extflash_raw_verify(rmw_buf,
                                   verify_buf,
                                   DEMO_EXTFLASH_RAW_RMW_OFFSET,
                                   DEMO_EXTFLASH_SECTOR_SIZE,
                                   &verify_ticks);
    if (ret != 0)
    {
        goto out;
    }

    liot_trace("%s stage=raw raw_rmw pass offset=0x%06lX size=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)DEMO_EXTFLASH_RAW_RMW_OFFSET,
               (unsigned long)DEMO_EXTFLASH_SECTOR_SIZE);
    /* Two short lines instead of one batched %02X list (board rules §4). */
    liot_trace("%s stage=raw rmw data b0=0x%x b1=0x%x\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned int)verify_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 0U],
               (unsigned int)verify_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 1U]);
    liot_trace("%s stage=raw rmw data b2=0x%x b3=0x%x\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned int)verify_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 2U],
               (unsigned int)verify_buf[DEMO_EXTFLASH_RAW_RMW_EDIT_POS + 3U]);

out:
    free(rmw_buf);
    return ret;
}

#endif /* DEMO_EXTFLASH_MODE_FS */

/* ========================================================================== */
/* 3. entry section                                                           */
/* ========================================================================== */

/**
 * @brief The demo task: one shape, one lifecycle, one SUMMARY line.
 *
 * The manager's refcount is what makes this safe next to the other extflash
 * consumers (photo library, sleep demo): the first owner brings the hardware up,
 * the last one tears it down, and the access lock serialises whole test runs.
 */
void liot_extflash_demo_thread(void *argv)
{
    uint32_t total_start;
    uint32_t total_ticks;
    const char *result;
    int32_t ret;

    (void)argv;

    liot_rtos_task_sleep_ms(DEMO_EXTFLASH_BOOT_DELAY_MS);
    liot_trace("%s demo start board=L_CT4IT02_1698W chip=%s mode=%s\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               DEMO_EXTFLASH_CHIP_NAME,
               DEMO_EXTFLASH_MODE_STR);

    ret = demo_extflash_mgr_init(&g_demo_extflash_flash_cfg, DEMO_EXTFLASH_OWNER);
    if (ret != 0)
    {
        liot_trace("%s flash lifecycle init failed ret=%ld\n", DEMO_EXTFLASH_LOG_PREFIX, (long)ret);
        liot_rtos_task_delete(NULL);
        return;
    }

    ret = demo_extflash_mgr_lock();
    if (ret != 0)
    {
        liot_trace("%s access lock failed ret=%ld\n", DEMO_EXTFLASH_LOG_PREFIX, (long)ret);
        (void)demo_extflash_mgr_deinit(DEMO_EXTFLASH_OWNER);
        liot_rtos_task_delete(NULL);
        return;
    }

    liot_trace("%s flash ready total=0x%08lX\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               (unsigned long)g_demo_extflash_flash_cfg.total_size);

    total_start = demo_extflash_tick_now();
    ret = demo_extflash_run();
    total_ticks = demo_extflash_tick_elapsed(total_start);

    result = (ret == 0) ? "pass" : "fail";
    liot_trace("%s SUMMARY mode=%s result=%s total_tick=%lu\n",
               DEMO_EXTFLASH_LOG_PREFIX,
               DEMO_EXTFLASH_MODE_STR,
               result,
               (unsigned long)total_ticks);

    demo_extflash_mgr_unlock();
    (void)demo_extflash_mgr_deinit(DEMO_EXTFLASH_OWNER);
    if (ret != 0)
    {
        liot_trace("%s demo failed ret=%ld\n", DEMO_EXTFLASH_LOG_PREFIX, (long)ret);
    }
    liot_trace("%s demo done\n", DEMO_EXTFLASH_LOG_PREFIX);
    liot_rtos_task_delete(NULL);
}
