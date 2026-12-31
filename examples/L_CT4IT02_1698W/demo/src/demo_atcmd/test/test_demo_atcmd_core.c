#include "unity.h"
#include "demo_atcmd_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_parse_index_accepts_boundaries(void)
{
    unsigned index = 99u;

    TEST_ASSERT_EQUAL_INT(0, demo_atcmd_parse_index("0", 3u, &index));
    TEST_ASSERT_EQUAL_UINT(0u, index);

    TEST_ASSERT_EQUAL_INT(0, demo_atcmd_parse_index("2", 3u, &index));
    TEST_ASSERT_EQUAL_UINT(2u, index);

    /* Leading zeros are a valid decimal spelling. */
    TEST_ASSERT_EQUAL_INT(0, demo_atcmd_parse_index("0002", 3u, &index));
    TEST_ASSERT_EQUAL_UINT(2u, index);
}

static void test_parse_index_rejects_empty_and_signs(void)
{
    unsigned index = 7u;

    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("", 3u, &index));
    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index(" 1", 3u, &index));
    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("+1", 3u, &index));
    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("-1", 3u, &index));
    TEST_ASSERT_EQUAL_INT(7u, index);
}

static void test_parse_index_rejects_trailing_garbage(void)
{
    unsigned index = 7u;

    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("1x", 3u, &index));
    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("1 ", 3u, &index));
    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("1.0", 3u, &index));
    TEST_ASSERT_EQUAL_INT(7u, index);
}

static void test_parse_index_rejects_out_of_range(void)
{
    unsigned index = 7u;

    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("3", 3u, &index));
    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("10", 3u, &index));
    TEST_ASSERT_EQUAL_INT(7u, index);

    /* count == 0 has no valid index at all. */
    TEST_ASSERT_EQUAL_INT(-1, demo_atcmd_parse_index("0", 0u, &index));
    TEST_ASSERT_EQUAL_INT(7u, index);
}

static void test_parse_index_rejects_overlong_digits(void)
{
    unsigned index = 7u;

    /* The bound check runs on every digit, so this must be rejected without
     * wrapping the accumulator. */
    TEST_ASSERT_EQUAL_INT(-1,
        demo_atcmd_parse_index("999999999999999999999999999999", 3u, &index));
    TEST_ASSERT_EQUAL_INT(7u, index);
}

int main(int argc, char **argv)
{
    (void)UnityParseOptions(argc, argv);
    UNITY_BEGIN();
    RUN_TEST(test_parse_index_accepts_boundaries);
    RUN_TEST(test_parse_index_rejects_empty_and_signs);
    RUN_TEST(test_parse_index_rejects_trailing_garbage);
    RUN_TEST(test_parse_index_rejects_out_of_range);
    RUN_TEST(test_parse_index_rejects_overlong_digits);
    return UNITY_END();
}
