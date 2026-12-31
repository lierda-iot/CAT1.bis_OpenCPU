#ifndef MP3_SERVICE_H
#define MP3_SERVICE_H

#include <stdbool.h>

#if defined(DEMO_ATCMD_MP3_EN)
#include "liot_at_cmd.h"
#endif

/*
 * The MP3 service: the streaming decoder, the track table, the audio power-up
 * and the AT+MP3VOL handler.
 *
 * Moved out of demo/src/demo_mp3 in plan stage S4's last step. The page lives in
 * app/src/pages/mp3, the shared state and the two-way prototypes in
 * mp3_internal.h, and demo/ keeps only the demo entry thread.
 */

void mp3_service_audio_preinit(void);
bool mp3_service_audio_is_ready(void);
void mp3_service_handle_load_done(void);

#if defined(DEMO_ATCMD_MP3_EN)
liot_at_result_enum_type mp3_service_volume_atcmd(
    const liot_atCommand_Input *pAtInputCtx);
#endif

void liot_mp3_demo_thread(void *argv);

#endif
