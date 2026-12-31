/**
 * @file record_card_ui.h
 * @brief App-build page for the record card.
 */
#ifndef RECORD_CARD_UI_H
#define RECORD_CARD_UI_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

void record_card_page_enter_async(void);
void record_card_page_leave(void);

#if defined(SIM_FEATURE_DEMO)
bool record_card_ui_sim_build(void);
#endif

#ifdef __cplusplus
}
#endif

#endif /* RECORD_CARD_UI_H */
