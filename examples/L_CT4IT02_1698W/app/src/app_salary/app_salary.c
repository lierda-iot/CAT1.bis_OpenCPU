/**
 * @file app_salary.c
 * @brief The salary calculator's row in the app table.
 */
#include "app_salary.h"

static const app_desc_t g_app_salary_desc = {
    "salary", "Salary", LV_SYMBOL_BARS, 0x805AD5,
    NULL, salary_calculator_page_enter_async, NULL, false,
    salary_calculator_page_stop,
};

const app_desc_t *app_salary_desc(void) { return &g_app_salary_desc; }
