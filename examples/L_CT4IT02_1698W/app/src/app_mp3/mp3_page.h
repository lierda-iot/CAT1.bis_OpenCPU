#ifndef MP3_PAGE_H
#define MP3_PAGE_H

#ifdef __cplusplus
extern "C" {
#endif

/*
 * The MP3 player's page entry points.
 *
 * Moved out of demo/src/demo_mp3 in stage S4 (step 1 of that module). The
 * streaming engine, the track table and the audio power-up are still in demo/,
 * so anything that needs those keeps including demo_mp3.h.
 */
void mp3_page_enter(void);
void mp3_page_enter_async(void);
void mp3_page_leave(void);

#ifdef __cplusplus
}
#endif

#endif /* MP3_PAGE_H */
