/**
 * @file test_demo_button_touchtest_version_core.c
 * @brief Host tests for the pure Touch Test chip-version compare/formatters
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-20
 * @version 1.0
 */

#include "unity.h"

#include <string.h>

#include "demo_button_touchtest_version_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static demo_button_touchtest_version_t version_make(
    uint8_t fw_main, uint8_t fw_argu, uint8_t prj_id,
    uint8_t expected_main, uint8_t expected_argu, uint8_t expected_prj)
{
    demo_button_touchtest_version_t v = {0};

    v.valid = true;
    v.builtin_valid = true;
    v.fw_main = fw_main;
    v.fw_argu = fw_argu;
    v.prj_id = prj_id;
    v.expected_main = expected_main;
    v.expected_argu = expected_argu;
    v.expected_prj = expected_prj;
    return v;
}

static void test_latest_match(void)
{
    demo_button_touchtest_version_t v =
        version_make(1u, 4u, 1u, 1u, 4u, 1u);
    char line[DEMO_BUTTON_TOUCHTEST_VERSION_LINE_MAX];

    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_LATEST,
                          (int)demo_button_touchtest_fw_compare(&v));
    TEST_ASSERT_TRUE(demo_button_touchtest_fmt_version(&v, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("tp fw_main=1 fw_argu=4 prj_id=1", line);
    TEST_ASSERT_TRUE(demo_button_touchtest_fmt_latest(
        &v, DEMO_BUTTON_TOUCHTEST_FW_LATEST, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("tp latest=yes expected=1.4/1", line);
}

static void test_argu_and_main_and_prj_mismatch(void)
{
    demo_button_touchtest_version_t v;
    char line[DEMO_BUTTON_TOUCHTEST_VERSION_LINE_MAX];

    v = version_make(1u, 2u, 1u, 1u, 4u, 1u);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_MISMATCH,
                          (int)demo_button_touchtest_fw_compare(&v));
    TEST_ASSERT_TRUE(demo_button_touchtest_fmt_latest(
        &v, DEMO_BUTTON_TOUCHTEST_FW_MISMATCH, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("tp latest=no expected=1.4/1", line);

    v = version_make(2u, 4u, 1u, 1u, 4u, 1u);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_MISMATCH,
                          (int)demo_button_touchtest_fw_compare(&v));

    v = version_make(1u, 4u, 2u, 1u, 4u, 1u);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_MISMATCH,
                          (int)demo_button_touchtest_fw_compare(&v));
}

static void test_unavailable_states(void)
{
    demo_button_touchtest_version_t v =
        version_make(1u, 4u, 1u, 1u, 4u, 1u);
    char line[DEMO_BUTTON_TOUCHTEST_VERSION_LINE_MAX];

    v.valid = false;
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN,
                          (int)demo_button_touchtest_fw_compare(&v));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_version(&v, line, sizeof(line)));

    v = version_make(1u, 4u, 1u, 1u, 4u, 1u);
    v.builtin_valid = false;
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN,
                          (int)demo_button_touchtest_fw_compare(&v));
    TEST_ASSERT_TRUE(demo_button_touchtest_fmt_version(&v, line, sizeof(line)));
    TEST_ASSERT_TRUE(demo_button_touchtest_fmt_latest(
        &v, DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("tp latest=unavailable expected=unknown", line);
}

static void test_null_arguments_are_safe(void)
{
    demo_button_touchtest_version_t good =
        version_make(1u, 4u, 1u, 1u, 4u, 1u);
    char line[DEMO_BUTTON_TOUCHTEST_VERSION_LINE_MAX];

    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN,
                          (int)demo_button_touchtest_fw_compare(NULL));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_version(NULL, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_version(&good, NULL, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_version(&good, line, 0u));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_latest(NULL,
        DEMO_BUTTON_TOUCHTEST_FW_LATEST, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_latest(&good,
        DEMO_BUTTON_TOUCHTEST_FW_LATEST, NULL, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_latest(&good,
        DEMO_BUTTON_TOUCHTEST_FW_LATEST, line, 0u));
}

static void test_short_buffer_never_truncates(void)
{
    demo_button_touchtest_version_t v =
        version_make(1u, 4u, 1u, 1u, 4u, 1u);
    char line[8];

    memset(line, 'x', sizeof(line));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_version(&v, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchtest_fmt_latest(
        &v, DEMO_BUTTON_TOUCHTEST_FW_LATEST, line, sizeof(line)));
}

static void test_expected_is_not_hardcoded(void)
{
    demo_button_touchtest_version_t v =
        version_make(2u, 5u, 2u, 2u, 5u, 2u);
    char line[DEMO_BUTTON_TOUCHTEST_VERSION_LINE_MAX];

    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_LATEST,
                          (int)demo_button_touchtest_fw_compare(&v));
    TEST_ASSERT_TRUE(demo_button_touchtest_fmt_latest(
        &v, DEMO_BUTTON_TOUCHTEST_FW_LATEST, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("tp latest=yes expected=2.5/2", line);

    v = version_make(1u, 4u, 1u, 2u, 5u, 2u);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_FW_MISMATCH,
                          (int)demo_button_touchtest_fw_compare(&v));
}

static void test_verdict_names(void)
{
    TEST_ASSERT_EQUAL_STRING("yes",
        demo_button_touchtest_fw_verdict_name(DEMO_BUTTON_TOUCHTEST_FW_LATEST));
    TEST_ASSERT_EQUAL_STRING("no",
        demo_button_touchtest_fw_verdict_name(DEMO_BUTTON_TOUCHTEST_FW_MISMATCH));
    TEST_ASSERT_EQUAL_STRING("unavailable",
        demo_button_touchtest_fw_verdict_name(DEMO_BUTTON_TOUCHTEST_FW_UNKNOWN));
}

int main(void)
{
    UNITY_BEGIN();

    RUN_TEST(test_latest_match);
    RUN_TEST(test_argu_and_main_and_prj_mismatch);
    RUN_TEST(test_unavailable_states);
    RUN_TEST(test_null_arguments_are_safe);
    RUN_TEST(test_short_buffer_never_truncates);
    RUN_TEST(test_expected_is_not_hardcoded);
    RUN_TEST(test_verdict_names);

    return UNITY_END();
}
