/**
 * @file demo_ui_boot.c
 * @brief The demo build's answer to "what does the LVGL port show first?".
 *
 * The other side of the seam in driver/src/lvgl/lvgl_port.h. A demo build has
 * no app shell, so the guider's own generated setup_ui() builds the screens it
 * was generated with.
 *
 * The object is mounted in every demo build but only pulled in by one that
 * actually links the port: nothing except lvgl.o references
 * lvgl_port_boot_ui(), so a demo without LVGL pays nothing for it.
 */
#include "gui_guider.h"
#include "lvgl_port.h"

/* Same owner as in app mode (app/src/app_ui_boot.c): the build that owns the
 * generated screens owns their state. A build links exactly one of the two. */
lv_ui guider_ui = {0};

void lvgl_port_boot_ui(void)
{
    setup_ui(&guider_ui);
}

void lvgl_port_after_first_frame(void)
{
    /* Nothing to do between the first frame and the touch indev in a demo build.
     * Defined anyway: the port calls it unconditionally, so the ordering stays
     * visible there instead of vanishing into an #ifdef. */
}
