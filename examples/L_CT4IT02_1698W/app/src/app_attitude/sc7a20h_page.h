#ifndef SC7A20H_PAGE_H
#define SC7A20H_PAGE_H

void sc7a20h_page_enter(void);
void sc7a20h_page_enter_async(void);

/* Stop the page and delete it without loading another screen: the board map
 * uses this as its back target, so the sensor task and the 30 ms timer do not
 * keep running behind a screen nobody can see. Safe when the page is not up. */
void sc7a20h_page_stop(void);

#endif
