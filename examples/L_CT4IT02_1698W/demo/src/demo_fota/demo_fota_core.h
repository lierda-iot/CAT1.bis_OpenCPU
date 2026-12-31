/**
 * @file demo_fota_core.h
 * @brief Pure logic layer of demo_fota (no SDK header dependency, unit-testable on a host)
 *
 * @details
 * Only "standalone-verifiable C logic" lives here; all hardware calls stay in demo_fota.c:
 *   1. pick the first valid URL from the /fota.cfg text (skipping blank lines and comments);
 *   2. check whether the URL scheme prefix is one of the four prefixes FOTA2 supports;
 *   3. check and split out the local path of the FILE: channel;
 *   4. judge capacity from "file system free space vs package size".
 *
 * Why this layer exists:
 *   - the base package FOTA2 in-library size gate uses the **nominal** file system size (see
 *     FOTA2 impl plan 6.1), 3.6x more optimistic than this board's real space; do not rely on it;
 *   - `Liot_FotaUpgrade()` returns only 0 or 9, so parameter errors must be found early here;
 *   - these are pure string/integer operations; host unit tests beat flashing a board by far.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-04
 * @version 1.0
 */

#ifndef DEMO_FOTA_CORE_H
#define DEMO_FOTA_CORE_H

#include <stddef.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

/* =========================================================================
 * Constants
 * ========================================================================= */

/** Max URL length (including the trailing '\0'). The base package HTTP channel uses a 512-byte
 *  static area with no bounds check, so strlen(url) < 512 is required strictly here. */
#define DEMO_FOTA_URL_MAX          512

/** Stall detection window (timed by "no progress"; any progress renews it).
 *  FILE: the package is local and normally done in seconds; 30 s without movement basically means
 *  "pkg does not fit current firmware" (baseline changed). Net channel allows retries: 120 s. */
#define DEMO_FOTA_STALL_FILE_MS     30000UL
#define DEMO_FOTA_STALL_NET_MS      120000UL

/** Per-channel stall window (pure function, host-testable) */
static inline unsigned long demo_fota_stall_limit_ms(int is_file_channel)
{
    return is_file_channel ? DEMO_FOTA_STALL_FILE_MS : DEMO_FOTA_STALL_NET_MS;
}

/** Free space >= pkg size + 32 KiB counts as comfortable */
#define DEMO_FOTA_RESERVE_OK       32768

/** Free space < pkg size + 8 KiB is rejected outright (not even metadata fits) */
#define DEMO_FOTA_RESERVE_MIN      8192

/* =========================================================================
 * Enums and return codes
 * ========================================================================= */

/** Capacity verdict */
typedef enum
{
    DEMO_FOTA_SPACE_OK    = 0,  /*!< plenty of space */
    DEMO_FOTA_SPACE_TIGHT = 1,  /*!< barely enough; warn the user but continue */
    DEMO_FOTA_SPACE_NO    = 2   /*!< not enough space, must abort */
} demo_fota_space_t;

/** /fota.cfg parse results */
#define DEMO_FOTA_CFG_OK            0   /*!< parsed successfully */
#define DEMO_FOTA_CFG_EMPTY        (-1) /*!< no valid line */
#define DEMO_FOTA_CFG_TOO_LONG     (-2) /*!< URL too long */
#define DEMO_FOTA_CFG_BAD_SCHEME   (-3) /*!< scheme prefix not supported */

/* =========================================================================
 * Internal helpers
 * ========================================================================= */

static inline int demo_fota_is_space(int c)
{
    return (c == ' ') || (c == '\t') || (c == '\r') || (c == '\n');
}

/* =========================================================================
 * Scheme prefix
 * ========================================================================= */

/**
 * @brief Check whether the URL uses a scheme FOTA2 supports
 *
 * Only these four prefixes are accepted (`FILE:` is uppercase-only); `https://` returns a
 * parameter error immediately. The path after `FILE:` is case sensitive, like the file system.
 *
 * @return 1 if supported, 0 if not
 */
static inline int demo_fota_scheme_supported(const char *url)
{
    if (url == NULL || url[0] == '\0')
    {
        return 0;
    }
    if (strncmp(url, "http://", 7) == 0 || strncmp(url, "HTTP://", 7) == 0)
    {
        return 1;
    }
    if (strncmp(url, "ftp://", 6) == 0 || strncmp(url, "FTP://", 6) == 0)
    {
        return 1;
    }
    if (strncmp(url, "FILE:", 5) == 0)
    {
        return 1;
    }
    return 0;
}

/**
 * @brief Whether this is the local file channel
 * @return 1 yes, 0 no
 */
static inline int demo_fota_is_file_url(const char *url)
{
    return (url != NULL) && (strncmp(url, "FILE:", 5) == 0);
}

/**
 * @brief Get the local path after FILE:
 * @return path pointer; NULL when it is not the FILE: channel
 */
static inline const char *demo_fota_file_path(const char *url)
{
    if (!demo_fota_is_file_url(url))
    {
        return NULL;
    }
    return url + 5;
}

/* =========================================================================
 * Config file parsing
 * ========================================================================= */

/**
 * @brief Pick the first valid URL out of the config text
 *
 * Rules (beginner-friendly, deliberately lenient):
 *   - skip blank lines and lines with only whitespace;
 *   - treat lines starting with `#`, `;` or `//` as comments and skip them;
 *   - the first other line, with leading/trailing whitespace trimmed, is the URL;
 *   - the length must be < DEMO_FOTA_URL_MAX and the scheme must be a supported prefix.
 *
 * @param[in]  text      config text (may contain several lines)
 * @param[out] out       URL output buffer
 * @param[in]  out_size  output buffer size (at least DEMO_FOTA_URL_MAX)
 * @return DEMO_FOTA_CFG_* return code
 */
static inline int demo_fota_pick_url(const char *text, char *out, size_t out_size)
{
    const char *p;

    if (text == NULL || out == NULL || out_size == 0)
    {
        return DEMO_FOTA_CFG_EMPTY;
    }

    p = text;
    for (;;)
    {
        const char *line_start;
        size_t      n;

        while (*p != '\0' && demo_fota_is_space((unsigned char)*p))
        {
            p++;
        }
        if (*p == '\0')
        {
            return DEMO_FOTA_CFG_EMPTY;
        }

        /* whole-line comment */
        if (*p == '#' || *p == ';' || (p[0] == '/' && p[1] == '/'))
        {
            while (*p != '\0' && *p != '\n')
            {
                p++;
            }
            continue;
        }

        line_start = p;
        while (*p != '\0' && *p != '\r' && *p != '\n')
        {
            p++;
        }

        n = (size_t)(p - line_start);
        while (n > 0 && demo_fota_is_space((unsigned char)line_start[n - 1]))
        {
            n--;
        }
        if (n == 0)
        {
            continue;   /* whitespace-only line */
        }

        if ((n + 1) > out_size || n >= DEMO_FOTA_URL_MAX)
        {
            return DEMO_FOTA_CFG_TOO_LONG;
        }

        memcpy(out, line_start, n);
        out[n] = '\0';

        if (!demo_fota_scheme_supported(out))
        {
            return DEMO_FOTA_CFG_BAD_SCHEME;
        }
        return DEMO_FOTA_CFG_OK;
    }
}

/* =========================================================================
 * Target file name conflict
 * ========================================================================= */

/**
 * @brief ASCII lowercasing (avoids <ctype.h>, so host/cross builds behave the same)
 * @param[in] c character to convert
 * @return the lowercased character
 */
static inline int demo_fota_lower(int c)
{
    if (c >= 'A' && c <= 'Z')
    {
        return c - 'A' + 'a';
    }
    return c;
}

/**
 * @brief Check whether the local package path clashes with the library's output file name
 *
 * `liot_fota_file.c` reads the source package and writes the delta data into `FotaDelta.par` at
 * the same time. Naming the source package the same means "reading and writing the same file",
 * which always fails, and the log gives no hint why. It is blocked here before anything runs.
 *
 * The comparison ignores case: LittleFS itself is case sensitive, but a user writing
 * fotadelta.PAR very likely means the internal name, so it should be blocked as well.
 *
 * @param[in] path local path of the FILE: channel (without the "FILE:" prefix)
 * @return 1 on conflict, 0 otherwise
 */
static inline int demo_fota_path_conflicts_with_delta(const char *path)
{
    static const char needle[] = "fotadelta.par";
    const size_t      nlen = sizeof(needle) - 1;
    size_t            i;

    if (path == NULL)
    {
        return 0;
    }

    for (i = 0; path[i] != '\0'; i++)
    {
        size_t k = 0;
        while (k < nlen && path[i + k] != '\0'
               && demo_fota_lower((unsigned char)path[i + k]) == needle[k])
        {
            k++;
        }
        /* The match must reach the end of the path to be the same file name:
         * `/FotaDelta.par.bak` is not the internal output file and must not be flagged. */
        if (k == nlen && path[i + k] == '\0')
        {
            return 1;
        }
    }
    return 0;
}

/* =========================================================================
 * Capacity verdict
 * ========================================================================= */

/**
 * @brief Judge from free space and package size
 *
 * Why comparing sizes alone is not enough: LittleFS also has metadata and block alignment overhead,
 * so a package that exactly fills the space fails mid-write with `LFS_ERR_NOSPC`; hence the margin.
 *
 * @param[in] free_bytes free bytes in the file system
 * @param[in] pkg_bytes  package size (pass 0 when unknown on HTTP, treated as OK; caller decides)
 * @return demo_fota_space_t
 */
static inline demo_fota_space_t demo_fota_space_verdict(unsigned long free_bytes,
                                                        unsigned long pkg_bytes)
{
    if (pkg_bytes == 0UL)
    {
        return DEMO_FOTA_SPACE_NO;
    }
    if (free_bytes < (pkg_bytes + (unsigned long)DEMO_FOTA_RESERVE_MIN))
    {
        return DEMO_FOTA_SPACE_NO;
    }
    if (free_bytes < (pkg_bytes + (unsigned long)DEMO_FOTA_RESERVE_OK))
    {
        return DEMO_FOTA_SPACE_TIGHT;
    }
    return DEMO_FOTA_SPACE_OK;
}

/**
 * @brief Readable name of a capacity verdict, for logging
 */
static inline const char *demo_fota_space_name(demo_fota_space_t verdict)
{
    switch (verdict)
    {
        case DEMO_FOTA_SPACE_OK:    return "ok";
        case DEMO_FOTA_SPACE_TIGHT: return "tight";
        case DEMO_FOTA_SPACE_NO:    return "no-space";
        default:                    return "unknown";
    }
}


/* =========================================================================
 * Upgrade attempt record: decide "did the previous attempt take effect"
 *
 * Why it is needed: the network channel (http/ftp) **never invokes the user callback** (the
 * whole base package liot_fota_http.c never references fota_config->callback), so success and
 * failure look identical to the application -- both are "no news after the dispatch". The only
 * reliable criterion is **that the firmware version string changed after reset**.
 *
 * How: before each dispatch write "this attempt number + the version string at that time" to
 * /fota.run; at the next boot read it back and compare:
 *   - version changed -> last upgrade applied -> drop the stale pkg and /fota.cfg, no retry;
 *   - version unchanged -> last upgrade failed -> allow a retry, and print the attempt count.
 * ========================================================================= */

/** Record file path (in the FS root) */
#define DEMO_FOTA_RUN_PATH          "/fota.run"

/** Max version string length in the record (same as the demo-side buffer) */
#define DEMO_FOTA_RUN_VER_MAX       96

/** Attempt number at which the hint gets stronger (a hint only, never blocking) */
#define DEMO_FOTA_RUN_MAX_ATTEMPTS  3

/** Verdict of the last attempt */
typedef enum
{
    DEMO_FOTA_RUN_NONE      = 0,  /*!< no record / version unknown: treat as first run */
    DEMO_FOTA_RUN_SUCCEEDED = 1,  /*!< version changed -> the last upgrade applied */
    DEMO_FOTA_RUN_RETRY     = 2   /*!< version unchanged -> the last one failed, retry allowed */
} demo_fota_run_t;

/**
 * @brief Format "attempt count + firmware version at that time" into record text
 *
 * The format is fixed to one line: `v1 attempts=<n> ver=<version string>\n`
 * snprintf is not used, to keep <stdio.h> out of this zero-dependency header.
 *
 * @param[out] buf      output buffer
 * @param[in]  size     buffer size
 * @param[in]  attempts attempt number (negative is treated as 0)
 * @param[in]  version  current firmware version string
 * @return 1 on success, 0 if the buffer is too small / arguments are invalid
 */
static inline int demo_fota_run_format(char *buf, size_t size, int attempts,
                                       const char *version)
{
    static const char head[] = "v1 attempts=";
    static const char mid[]  = " ver=";
    char   digits[12];
    size_t w = 0;
    size_t vlen;
    int    nd = 0;
    int    a;

    if (buf == NULL || size == 0 || version == NULL)
    {
        return 0;
    }

    a = (attempts < 0) ? 0 : attempts;

    if ((w + sizeof(head) - 1) >= size)
    {
        return 0;
    }
    memcpy(buf + w, head, sizeof(head) - 1);
    w += sizeof(head) - 1;

    do
    {
        digits[nd++] = (char)('0' + (a % 10));
        a /= 10;
    } while (a > 0 && nd < (int)sizeof(digits));

    if ((w + (size_t)nd) >= size)
    {
        return 0;
    }
    while (nd > 0)
    {
        buf[w++] = digits[--nd];
    }

    if ((w + sizeof(mid) - 1) >= size)
    {
        return 0;
    }
    memcpy(buf + w, mid, sizeof(mid) - 1);
    w += sizeof(mid) - 1;

    vlen = strlen(version);
    if ((w + vlen + 2) > size)          /* + '\n' + '\0' */
    {
        return 0;
    }
    memcpy(buf + w, version, vlen);
    w += vlen;

    buf[w++] = '\n';
    buf[w]   = '\0';
    return 1;
}

/**
 * @brief Parse the record text
 *
 * @param[in]  text      record text (trailing lines are allowed)
 * @param[out] attempts  attempt count (may be NULL)
 * @param[out] ver       first char of the version string (may be NULL); **not '\0'-terminated**
 * @param[out] ver_len   version string length (may be NULL)
 * @return 1 on success, 0 if the format is wrong
 */
static inline int demo_fota_run_parse(const char *text, int *attempts,
                                      const char **ver, size_t *ver_len)
{
    static const char head[] = "v1 attempts=";
    static const char mid[]  = " ver=";
    const char *p;

    if (attempts != NULL)
    {
        *attempts = 0;
    }
    if (ver != NULL)
    {
        *ver = NULL;
    }
    if (ver_len != NULL)
    {
        *ver_len = 0;
    }

    if (text == NULL || strncmp(text, head, sizeof(head) - 1) != 0)
    {
        return 0;
    }

    p = text + sizeof(head) - 1;
    {
        int a   = 0;
        int got = 0;

        while (*p >= '0' && *p <= '9')
        {
            a = a * 10 + (*p - '0');
            if (a > 100000)
            {
                return 0;               /* clearly not written by us */
            }
            got = 1;
            p++;
        }
        if (!got)
        {
            return 0;
        }
        if (attempts != NULL)
        {
            *attempts = a;
        }
    }

    if (strncmp(p, mid, sizeof(mid) - 1) != 0)
    {
        return 0;
    }
    p += sizeof(mid) - 1;

    {
        const char *e = p;

        while (*e != '\0' && *e != '\r' && *e != '\n')
        {
            e++;
        }
        if (e == p)
        {
            return 0;                   /* version string is empty */
        }
        if (ver != NULL)
        {
            *ver = p;
        }
        if (ver_len != NULL)
        {
            *ver_len = (size_t)(e - p);
        }
    }
    return 1;
}

/**
 * @brief Decide the result of the last attempt (pure function, host-testable)
 *
 * @param[in] have_record whether a record was read and parsed
 * @param[in] prev_ver    version string in the record
 * @param[in] prev_len    length of the version string in the record
 * @param[in] cur_ver     current firmware version string ('\0'-terminated)
 * @return DEMO_FOTA_RUN_*
 */
static inline demo_fota_run_t demo_fota_run_judge(int have_record,
                                                  const char *prev_ver,
                                                  size_t prev_len,
                                                  const char *cur_ver)
{
    size_t clen;

    /* No record, or a version is unknown -> do nothing; never delete the cfg by mistake */
    if (!have_record || prev_ver == NULL || prev_len == 0 || cur_ver == NULL)
    {
        return DEMO_FOTA_RUN_NONE;
    }

    clen = strlen(cur_ver);
    if (clen == 0)
    {
        return DEMO_FOTA_RUN_NONE;
    }

    /* The lengths must match too: prefix-only comparison would treat appV01 / appV010 as equal */
    if ((clen == prev_len) && (memcmp(prev_ver, cur_ver, clen) == 0))
    {
        return DEMO_FOTA_RUN_RETRY;
    }
    return DEMO_FOTA_RUN_SUCCEEDED;
}

#ifdef __cplusplus
}
#endif

#endif /* DEMO_FOTA_CORE_H */
