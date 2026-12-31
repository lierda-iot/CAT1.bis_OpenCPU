/**
 * @file test_demo_fota_core.c
 * @brief Host unit tests for demo_fota_core.h (Unity)
 *
 * Pure logic only: config parsing, scheme checks, FILE path splitting, capacity verdict.
 * No SDK header is touched, so `make test` runs on a development machine.
 */

#include "unity.h"

#include "demo_fota_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

/* ------------------------------------------------------------------------ */
/* Scheme prefix                                                             */
/* ------------------------------------------------------------------------ */

static void test_scheme_supported_matrix(void)
{
    TEST_ASSERT_TRUE(demo_fota_scheme_supported("http://a/b.par"));
    TEST_ASSERT_TRUE(demo_fota_scheme_supported("HTTP://a/b.par"));
    TEST_ASSERT_TRUE(demo_fota_scheme_supported("ftp://a/b.par"));
    TEST_ASSERT_TRUE(demo_fota_scheme_supported("FTP://a/b.par"));
    TEST_ASSERT_TRUE(demo_fota_scheme_supported("FILE:/fota.par"));

    /* The base package does not support HTTPS; report unsupported so the user does not wait */
    TEST_ASSERT_FALSE(demo_fota_scheme_supported("https://a/b.par"));
    TEST_ASSERT_FALSE(demo_fota_scheme_supported("HTTPS://a/b.par"));
    TEST_ASSERT_FALSE(demo_fota_scheme_supported("/fota.par"));
    TEST_ASSERT_FALSE(demo_fota_scheme_supported("file:/fota.par"));
    TEST_ASSERT_FALSE(demo_fota_scheme_supported(NULL));
    TEST_ASSERT_FALSE(demo_fota_scheme_supported(""));
}

static void test_file_url_split(void)
{
    const char *path;

    TEST_ASSERT_TRUE(demo_fota_is_file_url("FILE:/fota.par"));
    TEST_ASSERT_FALSE(demo_fota_is_file_url("http://a/b.par"));
    TEST_ASSERT_FALSE(demo_fota_is_file_url(NULL));

    path = demo_fota_file_path("FILE:/fota.par");
    TEST_ASSERT_NOT_NULL(path);
    TEST_ASSERT_EQUAL_STRING("/fota.par", path);

    TEST_ASSERT_NULL(demo_fota_file_path("http://a/b.par"));
    TEST_ASSERT_NULL(demo_fota_file_path(NULL));
}

/* ------------------------------------------------------------------------ */
/* Config parsing                                                            */
/* ------------------------------------------------------------------------ */

static void test_pick_url_single_line(void)
{
    char out[DEMO_FOTA_URL_MAX];

    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_OK,
                          demo_fota_pick_url("FILE:/fota.par\n", out, sizeof(out)));
    TEST_ASSERT_EQUAL_STRING("FILE:/fota.par", out);
}

static void test_pick_url_no_trailing_newline(void)
{
    char out[DEMO_FOTA_URL_MAX];

    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_OK,
                          demo_fota_pick_url("FILE:/fota.par", out, sizeof(out)));
    TEST_ASSERT_EQUAL_STRING("FILE:/fota.par", out);
}

static void test_pick_url_trims_whitespace(void)
{
    char out[DEMO_FOTA_URL_MAX];

    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_OK,
                          demo_fota_pick_url("   FILE:/x.par   \r\n", out, sizeof(out)));
    TEST_ASSERT_EQUAL_STRING("FILE:/x.par", out);
}

static void test_pick_url_skips_comments_and_blank_lines(void)
{
    char out[DEMO_FOTA_URL_MAX];
    const char *cfg =
        "# demo_fota config\n"
        "// another comment style\n"
        "; also a comment\n"
        "\n"
        "   \n"
        "FILE:/real.par\n";

    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_OK, demo_fota_pick_url(cfg, out, sizeof(out)));
    TEST_ASSERT_EQUAL_STRING("FILE:/real.par", out);
}

static void test_pick_url_empty_and_null(void)
{
    char out[DEMO_FOTA_URL_MAX];

    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_EMPTY, demo_fota_pick_url("", out, sizeof(out)));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_EMPTY, demo_fota_pick_url("\n\n  \n", out, sizeof(out)));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_EMPTY, demo_fota_pick_url("# only comment\n", out, sizeof(out)));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_EMPTY, demo_fota_pick_url(NULL, out, sizeof(out)));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_EMPTY, demo_fota_pick_url("FILE:/x", NULL, sizeof(out)));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_EMPTY, demo_fota_pick_url("FILE:/x", out, 0));
}

static void test_pick_url_rejects_bad_scheme(void)
{
    char out[DEMO_FOTA_URL_MAX];

    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_BAD_SCHEME,
                          demo_fota_pick_url("https://a/b.par\n", out, sizeof(out)));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_BAD_SCHEME,
                          demo_fota_pick_url("/fota.par\n", out, sizeof(out)));
}

static void test_pick_url_rejects_too_long(void)
{
    char out[16];

    /* Target buffer too small */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_CFG_TOO_LONG,
                          demo_fota_pick_url("FILE:/1234567890.par\n", out, sizeof(out)));
}

/* ------------------------------------------------------------------------ */
/* Target file name conflict                                                 */
/* ------------------------------------------------------------------------ */

static void test_delta_name_conflict(void)
{
    TEST_ASSERT_TRUE(demo_fota_path_conflicts_with_delta("/FotaDelta.par"));
    TEST_ASSERT_TRUE(demo_fota_path_conflicts_with_delta("FotaDelta.par"));
    TEST_ASSERT_TRUE(demo_fota_path_conflicts_with_delta("/fotadelta.PAR"));
    TEST_ASSERT_TRUE(demo_fota_path_conflicts_with_delta("/sub/FotaDelta.par"));

    /* A normal source package name must not be flagged */
    TEST_ASSERT_FALSE(demo_fota_path_conflicts_with_delta("/fota.par"));
    TEST_ASSERT_FALSE(demo_fota_path_conflicts_with_delta("/FotaDelta.par.bak"));
    TEST_ASSERT_FALSE(demo_fota_path_conflicts_with_delta("/fota_delta.par"));
    TEST_ASSERT_FALSE(demo_fota_path_conflicts_with_delta(NULL));
    TEST_ASSERT_FALSE(demo_fota_path_conflicts_with_delta(""));
}

/* ------------------------------------------------------------------------ */
/* Capacity verdict                                                          */
/* ------------------------------------------------------------------------ */

static void test_space_verdict_boundaries(void)
{
    const unsigned long pkg = 100000UL;

    /* Package size 0 means unknown -> reject */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_NO, demo_fota_space_verdict(1000000UL, 0UL));

    /* Free < pkg + 8KiB -> not enough */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_NO,
                          demo_fota_space_verdict(pkg + DEMO_FOTA_RESERVE_MIN - 1UL, pkg));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_NO, demo_fota_space_verdict(pkg, pkg));

    /* pkg + 8KiB <= free < pkg + 32KiB -> tight */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_TIGHT,
                          demo_fota_space_verdict(pkg + DEMO_FOTA_RESERVE_MIN, pkg));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_TIGHT,
                          demo_fota_space_verdict(pkg + DEMO_FOTA_RESERVE_OK - 1UL, pkg));

    /* free >= pkg + 32KiB -> comfortable */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_OK,
                          demo_fota_space_verdict(pkg + DEMO_FOTA_RESERVE_OK, pkg));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_OK,
                          demo_fota_space_verdict(pkg + DEMO_FOTA_RESERVE_OK + 1UL, pkg));
}

/* ------------------------------------------------------------------------ */
/* Real board: 760 KiB FS + typical pkg sizes                                */
/* ------------------------------------------------------------------------ */

static void test_space_verdict_real_board(void)
{
    /* With CODE_REGION_ADJUST=0x1F4000 on this board the FS totals 778,240 B */
    const unsigned long fs_total = 778240UL;

    /* A small package (200 KiB) should pass comfortably */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_OK,
                          demo_fota_space_verdict(fs_total, 204800UL));

    /* Near the limit (700 KiB = 716800 B) must be tight or ok, never NO */
    TEST_ASSERT_NOT_EQUAL(DEMO_FOTA_SPACE_NO,
                          demo_fota_space_verdict(fs_total, 716800UL));

    /* Clearly over the limit (900 KiB) must be rejected */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_SPACE_NO,
                          demo_fota_space_verdict(fs_total, 921600UL));
}

/* ------------------------------------------------------------------------ */
/* Upgrade attempt record                                                    */
/* ------------------------------------------------------------------------ */

static void test_run_format_parse_roundtrip(void)
{
    char        buf[128];
    int         attempts = 0;
    const char *ver      = NULL;
    size_t      ver_len  = 0;

    TEST_ASSERT_TRUE(demo_fota_run_format(buf, sizeof(buf), 2,
                                          "F9D_A_V0101-V1.7.0_appV01"));
    TEST_ASSERT_TRUE(demo_fota_run_parse(buf, &attempts, &ver, &ver_len));
    TEST_ASSERT_EQUAL_INT(2, attempts);
    TEST_ASSERT_EQUAL_size_t(strlen("F9D_A_V0101-V1.7.0_appV01"), ver_len);
    TEST_ASSERT_EQUAL_INT(0, strncmp(ver, "F9D_A_V0101-V1.7.0_appV01", ver_len));
}

static void test_run_format_rejects_bad_args(void)
{
    char buf[8];

    TEST_ASSERT_FALSE(demo_fota_run_format(buf, sizeof(buf), 1, "appV01"));
    TEST_ASSERT_FALSE(demo_fota_run_format(NULL, 16, 1, "appV01"));
    TEST_ASSERT_FALSE(demo_fota_run_format(buf, 0, 1, "appV01"));
    TEST_ASSERT_FALSE(demo_fota_run_format(buf, sizeof(buf), 1, NULL));
}

static void test_run_parse_rejects_garbage(void)
{
    int         attempts = 7;
    const char *ver      = (const char *)1;
    size_t      ver_len  = 9;

    TEST_ASSERT_FALSE(demo_fota_run_parse("garbage", &attempts, &ver, &ver_len));
    TEST_ASSERT_EQUAL_INT(0, attempts);
    TEST_ASSERT_TRUE(ver == NULL);
    TEST_ASSERT_EQUAL_size_t(0, ver_len);

    TEST_ASSERT_FALSE(demo_fota_run_parse("v1 attempts= ver=x", NULL, NULL, NULL));
    TEST_ASSERT_FALSE(demo_fota_run_parse("v1 attempts=3ver=x", NULL, NULL, NULL));
    TEST_ASSERT_FALSE(demo_fota_run_parse("v1 attempts=3 ver=", NULL, NULL, NULL));
    TEST_ASSERT_FALSE(demo_fota_run_parse(NULL, NULL, NULL, NULL));
}

static void test_run_judge_matrix(void)
{
    /* No record -> treat as first run, never touch the cfg */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_RUN_NONE,
                          demo_fota_run_judge(0, "appV01", 6, "appV02"));

    /* Version unchanged -> the last attempt failed, retry is allowed */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_RUN_RETRY,
                          demo_fota_run_judge(1, "appV01", 6, "appV01"));

    /* Version changed -> the last upgrade took effect */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_RUN_SUCCEEDED,
                          demo_fota_run_judge(1, "appV01", 6, "appV02"));

    /* Same prefix but longer: must count as "changed", not just a prefix compare */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_RUN_SUCCEEDED,
                          demo_fota_run_judge(1, "appV01", 6, "appV010"));

    /* Either version unknown -> do not judge */
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_RUN_NONE,
                          demo_fota_run_judge(1, "appV01", 6, ""));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_RUN_NONE,
                          demo_fota_run_judge(1, NULL, 0, "appV01"));
    TEST_ASSERT_EQUAL_INT(DEMO_FOTA_RUN_NONE,
                          demo_fota_run_judge(1, "", 0, "appV01"));
}

/* ------------------------------------------------------------------------ */

int main(void)
{
    UNITY_BEGIN();

    RUN_TEST(test_scheme_supported_matrix);
    RUN_TEST(test_file_url_split);
    RUN_TEST(test_pick_url_single_line);
    RUN_TEST(test_pick_url_no_trailing_newline);
    RUN_TEST(test_pick_url_trims_whitespace);
    RUN_TEST(test_pick_url_skips_comments_and_blank_lines);
    RUN_TEST(test_pick_url_empty_and_null);
    RUN_TEST(test_pick_url_rejects_bad_scheme);
    RUN_TEST(test_pick_url_rejects_too_long);
    RUN_TEST(test_delta_name_conflict);
    RUN_TEST(test_space_verdict_boundaries);
    RUN_TEST(test_space_verdict_real_board);
    RUN_TEST(test_run_format_parse_roundtrip);
    RUN_TEST(test_run_format_rejects_bad_args);
    RUN_TEST(test_run_parse_rejects_garbage);
    RUN_TEST(test_run_judge_matrix);

    return UNITY_END();
}
