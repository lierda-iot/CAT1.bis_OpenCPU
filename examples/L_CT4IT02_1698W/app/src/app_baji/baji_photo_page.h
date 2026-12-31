#ifndef BAJI_PHOTO_PAGE_H
#define BAJI_PHOTO_PAGE_H

#include "baji_photo_types.h"

void baji_photo_page_enter(void);

/* Map-mode exit: stop the page (player, controls, dialogs) and release it
 * without loading a poster; the menu shows the map right after. A sync or
 * delete task already running keeps going in the background - it writes the
 * store and reports into the page mailbox, never into a widget. */
void baji_photo_page_leave(void);

/* Same entry, one LVGL cycle later. The menu uses this so the page is not
 * built inside an event dispatch; the single-app boot keeps the synchronous
 * call on purpose, because building before the first frame is what makes the
 * first frame the page instead of a one-frame flash of the poster. */
void baji_photo_page_enter_async(void);
baji_photo_sync_start_result_t baji_photo_request_sync(void);

#endif
