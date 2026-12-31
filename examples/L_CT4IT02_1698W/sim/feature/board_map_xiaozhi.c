/*
 * Board-map host entry boundary for Xiaozhi.
 *
 * The feature compiles the product's real app_xiaozhi.c and app_owner.c. Only
 * the UI/backend boundary is replaced: reaching xiaozhi_ui_attach() proves the
 * descriptor's enter callback ran, without claiming to simulate the assistant,
 * codec, network or audio task.
 */
#ifdef SIM_FEATURE_BOARD_MAP

#include <stdio.h>

#include "app_xiaozhi/app_xiaozhi.h"
#include "xiaozhi_core.h"

void xiaozhi_ui_attach(void)
{
    printf("SIM-ENTRY xiaozhi\n");
}

void liot_audio_es8375_demo_thread(void *argument)
{
    (void)argument;
}

int xiaozhi_main_start(void)
{
    return 0;
}

/* The board-map back gesture calls these; on the host there is no service or
 * page to stop, so they only make the call sites explicit (and linkable). */
void xiaozhi_main_stop(void)
{
#ifdef SIM_FEATURE_BOARD_MAP
    printf("SIM-LEAVE xiaozhi\n");
#endif
}

void xiaozhi_ui_stop(void)
{
}

#endif /* SIM_FEATURE_BOARD_MAP */
