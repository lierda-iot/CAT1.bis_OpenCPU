/**
 * @file app_record_card.c
 * @brief The record card row in the app table.
 */
#include "app_record_card.h"

#include "record_card_ui.h"

static const app_desc_t g_app_record_card_desc = {
    "record_card", "Recorder", LV_SYMBOL_AUDIO, 0x1F6F8B,
    NULL, record_card_page_enter_async, NULL, false, record_card_page_leave,
};

const app_desc_t *app_record_card_desc(void)
{
    return &g_app_record_card_desc;
}
