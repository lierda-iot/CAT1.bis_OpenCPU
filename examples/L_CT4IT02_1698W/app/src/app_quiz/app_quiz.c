/**
 * @file app_quiz.c
 * @brief The quiz app's row in the app table.
 */
#include "app_quiz.h"

#include "quiz_ui.h"

static const app_desc_t g_app_quiz_desc = {
    "quiz", "Quiz", LV_SYMBOL_EDIT, 0x2C7A7B,
    NULL, quiz_page_enter_async, NULL, false,
};

const app_desc_t *app_quiz_desc(void) { return &g_app_quiz_desc; }
