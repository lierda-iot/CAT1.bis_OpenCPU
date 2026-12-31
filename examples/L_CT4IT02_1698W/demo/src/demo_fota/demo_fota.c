/**
 * @file demo_fota.c
 * @brief L_CT4IT02_1698W FOTA2 delta upgrade demo (SDK glue layer + boot self-check task)
 *
 * @details
 * This file is the hardware-side glue layer of demo_fota_core.h and does only four things:
 *   1. read /fota.cfg (use it when present), otherwise use the compile-time default URL;
 *   2. on the FILE: channel, check pkg presence/size first, then judge capacity with real FS room;
 *   3. call Liot_FotaUpgrade() to dispatch the job (asynchronous);
 *   4. watch the callback progress until 100, and print troubleshooting hints on timeout;
 *   5. the network channel has no callback, so /fota.run records the "version string before
 *      dispatch" for the next boot to compare and judge success; pkg/cfg auto-clean once applied.
 *
 * Three hard constraints (from base pkg source; process notes in an internal doc not shipped here):
 *   - `Liot_FotaUpgrade()` returns only 0 or 9, and **0 does not mean the upgrade succeeded**;
 *     it can only be judged from the callback reaching 100 plus `appV##` in `AT+CGMR` after reset;
 *   - `cfg.url` is a shallow copy: use the **static** g_demo_fota_url, never a stack address;
 *   - the in-library size gate uses the nominal FS (3.6x more optimistic than the real value on
 *     this board), so this file re-checks it with liot_internal_fs_free_size_get().
 *
 * Another easy trap: the source pkg on the `FILE:` channel **must not** be named `FotaDelta.par`
 * -- that is the file name the library writes internally, so the same name means read-while-write
 * and destroys itself. Default `/fota.par`; blocked here (demo_fota_path_conflicts_with_delta).
 *
 * Extra work compared with the base package's own demo (`examples/demo/src/demo_fota2.c`):
 *   - print the current firmware version at start so it can be compared after the upgrade
 *     (matching the liot_dev_get_firmware_version usage in demo_fota2);
 *   - de-duplicate progress logs by percentage, so a 4 KiB callback does not flood the UART;
 *   - delete the task at the end, returning its 10240-byte stack to the system (matching
 *     liot_rtos_task_delete(NULL) in demo_fota2);
 *   - run four checks first (pkg presence / size / space / FotaDelta name) and print the reason.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-04
 * @version 1.1
 */

#include <stdint.h>
#include <string.h>

#include "liot_log.h"
#include "liot_os.h"
#include "liot_dev.h"
#include "liot_fs_api.h"
#include "liot_fota2.h"

#include "demo_fota_core.h"

/* =========================================================================
 * Configuration
 * ========================================================================= */

/** Runtime config file name (put it in the FS root; the first line is the URL) */
#define DEMO_FOTA_CFG_PATH          "/fota.cfg"

/** Default upgrade source.
 *  For HTTP/FTP, change only the string below and rebuild, for example:
 *      #define DEMO_FOTA_URL_DEFAULT   "http://192.168.1.10:8000/fota.par"
 *  Or leave the code alone and put /fota.cfg on the device FS (runtime override, section 11). */
#ifndef DEMO_FOTA_URL_DEFAULT
#define DEMO_FOTA_URL_DEFAULT       "FILE:/fota.par"
#endif

/** Wait a moment after boot: give the file system time to mount, and wait for USB CDC to
 *  finish enumerating; otherwise the first two log lines (start / current version) are lost in
 *  the enumeration gap. Measured ready in about 1 s; 3 s here for margin (2 s extra at boot). */
#define DEMO_FOTA_SETTLE_MS         3000

/** Extra wait on the FILE: channel: the package is local, no need to wait for the network */
#define DEMO_FOTA_DELAY_FILE_MS     2000

/** Extra wait on the http/ftp channel: network registration + data dial must be ready, otherwise
 *  the library reports "http net is failed". Raise this value on sites with slow registration. */
#define DEMO_FOTA_DELAY_NET_MS      20000

/** Total time to wait for the upgrade to finish */
#define DEMO_FOTA_WAIT_MS           120000

/** Polling granularity */
#define DEMO_FOTA_POLL_MS           500

/* =========================================================================
 * Module-local state
 * ========================================================================= */

/* url must live long: the library only memcpy's the struct, the char pointer still points here */
static char g_demo_fota_url[DEMO_FOTA_URL_MAX];

static volatile uint8_t g_demo_fota_pct  = 0;
static volatile uint8_t g_demo_fota_done = 0;

/** Last printed progress, used for de-duplication (0xFF means nothing printed yet) */
static uint8_t g_demo_fota_last_pct = 0xFF;

/** Firmware version string read at this boot (the comparison baseline for /fota.run) */
static char g_demo_fota_version[DEMO_FOTA_RUN_VER_MAX];

/** Consecutive failures so far (only affects the wording of hints, not whether to retry) */
static int  g_demo_fota_run_attempts = 0;

/* =========================================================================
 * Progress callback (called by the 8 KiB fota task on the FILE: channel)
 *
 * The FILE: channel calls back once per BUF_CAHCE_SIZE read, so a 700 KB package fires hundreds
 * of callbacks; the integer percentage often repeats, so print only when it changes.
 * ========================================================================= */

static void demo_fota_progress(uint8_t progress)
{
    g_demo_fota_pct = progress;
    if (progress >= 100)
    {
        g_demo_fota_done = 1;
    }

    if (progress != g_demo_fota_last_pct)
    {
        g_demo_fota_last_pct = progress;
        liot_trace("fota progress=%d\n", progress);
    }
}

/* =========================================================================
 * Version printing
 *
 * Note: this string comes from getBuildInfo()+Liot_GetAppSdkversion() and is not assembled on
 * the same path as `appV##` from AT+CGMR, so the format may differ slightly. It is used for
 * "before/after upgrade comparison"; the final verdict still comes from AT+CGMR.
 * ========================================================================= */

static void demo_fota_log_version(const char *tag)
{
    memset(g_demo_fota_version, 0, sizeof(g_demo_fota_version));
    (void)liot_dev_get_firmware_version(g_demo_fota_version,
                                        sizeof(g_demo_fota_version));
    liot_trace("%s version: %s\n", tag, g_demo_fota_version);
}

/* =========================================================================
 * Wrap-up
 *
 * The task must delete itself when done: it holds a 10240-byte stack, and not returning it
 * wastes it. liot_rtos_task_delete(NULL) deletes the current task and never returns.
 * ========================================================================= */

static void demo_fota_finish(void)
{
    liot_trace("=== demo_fota done ===\n");
    (void)liot_rtos_task_delete(NULL);
}

/* =========================================================================
 * Configuration loading
 * ========================================================================= */

/**
 * @brief Load the URL: prefer /fota.cfg, otherwise the compile-time default
 *
 * @return DEMO_FOTA_CFG_* return code
 */
static int demo_fota_load_url(char *out, size_t out_size)
{
    LFILE fd;
    char  buf[192];
    int   n;
    int   ret;

    fd = liot_fopen(DEMO_FOTA_CFG_PATH, "r");
    if (fd < LIOT_FS_OK)
    {
        /* No config file is normal; use the default */
        memcpy(out, DEMO_FOTA_URL_DEFAULT, sizeof(DEMO_FOTA_URL_DEFAULT));
        return DEMO_FOTA_CFG_OK;
    }

    memset(buf, 0, sizeof(buf));
    n = liot_fread(buf, sizeof(buf) - 1, 1, fd);

    /* Must be closed before calling Liot_FotaUpgrade: it calls LFS_deinit() internally */
    liot_fclose(fd);

    if (n <= 0)
    {
        /* 0-byte file: treat as "not configured" and fall back to the default */
        memcpy(out, DEMO_FOTA_URL_DEFAULT, sizeof(DEMO_FOTA_URL_DEFAULT));
        return DEMO_FOTA_CFG_OK;
    }

    /* Buffer full with no newline in it -> the first line itself exceeds the buffer. Parsing then
     * yields only a truncated URL (later seen as a mysterious "pkg not found"). Report too-long
     * here so the real cause is visible -- otherwise DEMO_FOTA_URL_MAX(512) never triggers. */
    if ((n >= (int)sizeof(buf) - 1) && (memchr(buf, '\n', (size_t)n) == NULL))
    {
        return DEMO_FOTA_CFG_TOO_LONG;
    }

    liot_trace("cfg: %d bytes read\n", n);

    ret = demo_fota_pick_url(buf, out, out_size);
    if (ret == DEMO_FOTA_CFG_EMPTY)
    {
        /* Whole file is blank lines/comments, equal to "not configured": same as a 0-byte file,
         * fall back to the default; else a comment-only cfg fails while a deleted one works. */
        memcpy(out, DEMO_FOTA_URL_DEFAULT, sizeof(DEMO_FOTA_URL_DEFAULT));
        return DEMO_FOTA_CFG_OK;
    }

    return ret;
}

/* =========================================================================
 * Upgrade attempt record (/fota.run)
 *
 * The network channel (http/ftp) gives **no callback at all**: a dispatched job, a failed download
 * and a package mismatch look identical in the app; the only sound criterion is "did the version
 * string change after reset". So write the version to /fota.run before dispatch, read it at boot:
 *   version changed -> last attempt really applied -> drop stale pkg and /fota.cfg, no retry;
 *   version unchanged -> last attempt failed -> allow a retry, and print the attempt count.
 * ========================================================================= */

/** Read the last attempt record. @return 1 if read and parsed, 0 if missing/corrupt */
static int demo_fota_read_run(int *attempts, char *prev_ver, size_t ver_size)
{
    LFILE       fd;
    char        buf[DEMO_FOTA_RUN_VER_MAX + 32];
    const char *ver     = NULL;
    size_t      ver_len = 0;
    int         n;

    if (attempts != NULL)
    {
        *attempts = 0;
    }
    if (prev_ver == NULL || ver_size == 0)
    {
        return 0;
    }
    prev_ver[0] = '\0';

    fd = liot_fopen(DEMO_FOTA_RUN_PATH, "r");
    if (fd < LIOT_FS_OK)
    {
        return 0;
    }

    memset(buf, 0, sizeof(buf));
    n = liot_fread(buf, sizeof(buf) - 1, 1, fd);

    /* Must be closed before Liot_FotaUpgrade: it calls LFS_deinit() internally */
    liot_fclose(fd);

    if (n <= 0)
    {
        return 0;
    }
    if (!demo_fota_run_parse(buf, attempts, &ver, &ver_len))
    {
        return 0;
    }
    if (ver == NULL || (ver_len + 1) > ver_size)
    {
        return 0;
    }

    memcpy(prev_ver, ver, ver_len);
    prev_ver[ver_len] = '\0';
    return 1;
}

/** Write this attempt's record (call before dispatch; afterwards the FS is unmounted) */
static void demo_fota_write_run(int attempts)
{
    LFILE fd;
    char  buf[DEMO_FOTA_RUN_VER_MAX + 32];
    int   len;

    if (!demo_fota_run_format(buf, sizeof(buf), attempts, g_demo_fota_version))
    {
        liot_trace("fota: run record too long, skip\n");
        return;
    }

    fd = liot_fopen(DEMO_FOTA_RUN_PATH, "w");
    if (fd < LIOT_FS_OK)
    {
        liot_trace("fota: run record open failed\n");
        return;
    }

    len = (int)strlen(buf);
    if (liot_fwrite((void *)buf, 1u, (size_t)len, fd) <= 0)
    {
        liot_trace("fota: run record write failed\n");
    }
    liot_fclose(fd);
}

/**
 * @brief Decide whether the last attempt took effect; clean up in place when it did
 *
 * Must be called **before** the per-channel wait: a hit skips the whole wait (20 s on network).
 *
 * @param[in] path package path on the FILE: channel (NULL for the network channel)
 * @return DEMO_FOTA_RUN_*
 */
static demo_fota_run_t demo_fota_check_previous(const char *path)
{
    char            prev_ver[DEMO_FOTA_RUN_VER_MAX];
    int             attempts = 0;
    int             have;
    demo_fota_run_t verdict;

    have    = demo_fota_read_run(&attempts, prev_ver, sizeof(prev_ver));
    verdict = demo_fota_run_judge(have, prev_ver,
                                  have ? strlen(prev_ver) : 0,
                                  g_demo_fota_version);

    if (verdict == DEMO_FOTA_RUN_SUCCEEDED)
    {
        liot_trace("fota: last attempt applied, retry #%d\n", attempts);
        liot_trace("fota: version %s -> %s\n", prev_ver, g_demo_fota_version);

        if (path != NULL && liot_remove(path) == LIOT_FS_OK)
        {
            liot_trace("fota: stale pkg removed: %s\n", path);
        }
        if (liot_remove(DEMO_FOTA_CFG_PATH) == LIOT_FS_OK)
        {
            liot_trace("fota: cfg cleared: %s\n", DEMO_FOTA_CFG_PATH);
        }
        (void)liot_remove(DEMO_FOTA_RUN_PATH);
    }
    else if (verdict == DEMO_FOTA_RUN_RETRY)
    {
        liot_trace("fota: retry #%d, version unchanged\n", attempts + 1);
        if (attempts >= DEMO_FOTA_RUN_MAX_ATTEMPTS)
        {
            liot_trace("fota: %d failed tries, check url/baseline\n", attempts);
        }
    }

    g_demo_fota_run_attempts = (verdict == DEMO_FOTA_RUN_RETRY) ? attempts : 0;
    return verdict;
}

/* =========================================================================
 * Main task
 * ========================================================================= */

void liot_fota_demo_thread(void *argv)
{
    Liot_FotaConfig_t cfg;
    liot_fota_err_e   ret;
    demo_fota_space_t verdict;
    const char       *path;
    int               cfg_ret;
    int               free_bytes;
    int               pkg_bytes = 0;
    unsigned long     waited;
    unsigned long     stall_limit;
    uint8_t           last_pct;

    (void)argv;

    /* The wait must come **before the first log line**: this task is created early at boot,
     * when USB CDC is usually not enumerated yet (ready after about 1 s measured); printing
     * first would lose the leading "start / current version" lines in the enumeration gap,
     * which are exactly what field debugging needs first. It also gives the FS time to mount. */
    liot_rtos_task_sleep_ms(DEMO_FOTA_SETTLE_MS);

    liot_trace("=== demo_fota start ===\n");
    demo_fota_log_version("current");

    /* ---- 1. get the URL ---- */
    cfg_ret = demo_fota_load_url(g_demo_fota_url, sizeof(g_demo_fota_url));
    if (cfg_ret != DEMO_FOTA_CFG_OK)
    {
        if (cfg_ret == DEMO_FOTA_CFG_BAD_SCHEME)
        {
            liot_trace("cfg: bad scheme, use FILE:/ http:// ftp://\n");
        }
        else if (cfg_ret == DEMO_FOTA_CFG_TOO_LONG)
        {
            liot_trace("cfg: url too long\n");
        }
        else
        {
            liot_trace("cfg: empty url\n");
        }
        demo_fota_finish();
        return;
    }
    liot_trace("fota url: %s\n", g_demo_fota_url);

    /* ---- 1.5 whether the last attempt applied (a hit exits at once, no wait) ---- */
    path = demo_fota_file_path(g_demo_fota_url);
    if (demo_fota_check_previous(path) == DEMO_FOTA_RUN_SUCCEEDED)
    {
        liot_trace("fota: nothing to do, already applied\n");
        demo_fota_finish();
        return;
    }

    /* ---- 1.6 per-channel wait: the network channel needs time for registration ---- */
    if (path == NULL)
    {
        liot_trace("wait net %d ms\n", DEMO_FOTA_DELAY_NET_MS);
        liot_rtos_task_sleep_ms(DEMO_FOTA_DELAY_NET_MS);
    }
    else
    {
        liot_rtos_task_sleep_ms(DEMO_FOTA_DELAY_FILE_MS);
    }

    /* ---- 2. FILE: verify pkg presence and that the name does not clash with lib output ---- */
    if (path != NULL)
    {
        LFILE fd;

        if (demo_fota_path_conflicts_with_delta(path) != 0)
        {
            liot_trace("pkg name conflict: %s\n", path);
            liot_trace("rename it, e.g. FILE:/fota.par\n");
            demo_fota_finish();
            return;
        }

        fd = liot_fopen(path, "r");
        if (fd < LIOT_FS_OK)
        {
            liot_trace("pkg not found: %s\n", path);
            liot_trace("put .par into FS, or set /fota.cfg\n");
            demo_fota_finish();
            return;
        }
        pkg_bytes = liot_fsize(fd);
        liot_fclose(fd);
        liot_trace("pkg size=%d\n", pkg_bytes);
        if (pkg_bytes <= 0)
        {
            liot_trace("pkg is empty\n");
            demo_fota_finish();
            return;
        }
    }

    /* ---- 3. judge with the real free space (the in-library gate is not trustworthy) ---- */
    free_bytes = liot_internal_fs_free_size_get();
    liot_trace("fs free=%d\n", free_bytes);

    if (pkg_bytes > 0)
    {
        verdict = demo_fota_space_verdict((unsigned long)free_bytes, (unsigned long)pkg_bytes);
        liot_trace("space: %s\n", demo_fota_space_name(verdict));
        if (verdict == DEMO_FOTA_SPACE_NO)
        {
            liot_trace("space: abort, need more room\n");
            demo_fota_finish();
            return;
        }
    }

    /* ---- 4. dispatch (async; a return of 0 only means the job was dispatched) ---- */
    g_demo_fota_pct      = 0;
    g_demo_fota_done     = 0;
    g_demo_fota_last_pct = 0xFF;

    /* Record before dispatch: after Liot_FotaUpgrade() the FS is LFS_deinit()'ed and cannot be
     * written any more. For the network channel this is the only evidence of the last outcome. */
    demo_fota_write_run(g_demo_fota_run_attempts + 1);

    cfg.url      = g_demo_fota_url;
    cfg.enable   = 1;                    /* auto reset after verification passes */
    cfg.timeout  = DEMO_FOTA_WAIT_MS;    /* ms, only effective on the FILE: channel */
    cfg.callback = demo_fota_progress;

    ret = Liot_FotaUpgrade(&cfg);
    liot_trace("fota ret=%d (0=dispatched)\n", (int)ret);
    if (ret != L_FOTA_UPGRADE_SUCCESS)
    {
        liot_trace("fota: param error, check url\n");
        demo_fota_finish();
        return;
    }

    /* ---- 5. wait for progress to reach 100 (progress caps at 99; 100 is reported after verify)
     *
     *  Timing counts "no progress", not total duration: while the percentage moves, the deadline
     *  keeps renewing, so a big pkg or slow net is not misjudged; only a frozen value times out. */
    stall_limit = demo_fota_stall_limit_ms(path != NULL ? 1 : 0);
    waited      = 0;
    last_pct    = g_demo_fota_pct;
    while (waited < stall_limit)
    {
        if (g_demo_fota_done != 0)
        {
            liot_trace("fota: verified, rebooting...\n");
            demo_fota_finish();
            return;
        }
        liot_rtos_task_sleep_ms(DEMO_FOTA_POLL_MS);

        if (g_demo_fota_pct != last_pct)
        {
            last_pct = g_demo_fota_pct;
            waited   = 0;                 /* progress made, restart the timer */
        }
        else
        {
            waited += DEMO_FOTA_POLL_MS;
        }
    }

    liot_trace("fota: stalled at pct=%d for %d ms\n",
               g_demo_fota_pct, (int)stall_limit);

    /* Local pkg stuck -> it does not fit the current firmware (the baseline has probably changed).
     * Keeping it makes every boot retry; removing it here lets the next boot exit cleanly. The
     * network channel is untouched: no pkg in the FS, and it may just be one network glitch. */
    if (path != NULL)
    {
        if (liot_remove(path) == LIOT_FS_OK)
        {
            liot_trace("fota: stale pkg removed: %s\n", path);
        }
        else
        {
            liot_trace("fota: stale pkg remove failed\n");
        }
    }

    if (path != NULL)
    {
        liot_trace("check log: non-identical / unmatched\n");
        liot_trace("see demo_fota guide section 10\n");
    }
    else
    {
        /* The network channel has no callback at all: "stuck" can be an unreachable network or a
         * mismatched pkg, and the app cannot tell -- so no "bad package" verdict like FILE:. */
        liot_trace("net channel: no progress callback at all\n");
        liot_trace("check url reachable, or remove %s\n", DEMO_FOTA_CFG_PATH);
    }
    demo_fota_finish();
}
