/*
 * Placeholders for the app modules that the compiled screens reference but that
 * the host does not build yet.
 *
 * The default scene only needs these symbols to keep the link honest. The
 * board-map feature also calls the baji/location entries: those emit an explicit
 * SIM-ENTRY marker without pretending to host their hardware/backend services.
 * Each stub is deleted as its real implementation joins the build.
 *
 * gui_guider.c now provides setup_ui(), init_scr_del_flag(), init_keyboard() and
 * ui_load_scr_animation() for real - the screen switch a scenario performs runs
 * that code, not a copy of it.
 */
#include <stdio.h>

#include "gui_guider.h"
#include "baji_photo_mqtt.h"
#include "baji_photo_page.h"
#include "sc7a20h_page.h"

/*
 * app_menu.c compiles its baji and attitude handlers regardless of which apps
 * are enabled - only the screen setup calls sit behind #if APP_*_EN.  With those
 * apps disabled the handlers are unreachable, but the linker still wants their
 * callees, so the four pages they would open are stubbed here.
 *
 * This is a link stub, not a simulation of the page: enabling baji or attitude
 * means removing the matching line, and the day one of these is reached with the
 * app enabled is the day it must be replaced by the real module.
 */
int baji_photo_mqtt_request_unbind(void)
{
    return -1;
}

baji_photo_bind_status_t baji_photo_mqtt_get_bind_status(void)
{
    return (baji_photo_bind_status_t)0;
}

void baji_photo_page_enter(void)
{
}

/* The menu navigates to the photo page asynchronously (app_menu_activate_baji),
 * so the shell references this one too; the page itself is not in the host
 * build. */
void baji_photo_page_enter_async(void)
{
#ifdef SIM_FEATURE_BOARD_MAP
    /* Entry evidence only: the host does not emulate the photo/MQTT service. */
    printf("SIM-ENTRY baji\n");
#endif
}

baji_photo_sync_start_result_t baji_photo_request_sync(void)
{
    return (baji_photo_sync_start_result_t)0;
}

/* The board-map back gesture calls the app's leave hook; the host has no photo
 * page, so the marker is what the scenario can assert. */
void baji_photo_page_leave(void)
{
#ifdef SIM_FEATURE_BOARD_MAP
    printf("SIM-LEAVE baji\n");
#endif
}

/* The positioning page is a map service: it opens data calls, fetches tiles over
 * HTTP and keeps a worker thread alive.  None of that belongs in a host renderer
 * (plan: no network in the simulator), so the page opens as its own artwork and
 * the service thread exits immediately instead of running a loop that would
 * rewrite the screen from a socket.
 *
 * Both moved to app/ in stage S4 of docs/ui-layer-restructure-plan.md, so the
 * names are the product's now, not the demo's. */
void location_page_enter_async(void)
{
#ifdef SIM_FEATURE_BOARD_MAP
    /* Entry evidence only: no GNSS radio, network or worker is emulated. */
    printf("SIM-ENTRY location\n");
#endif
}

void location_page_stop(void)
{
#ifdef SIM_FEATURE_BOARD_MAP
    printf("SIM-LEAVE location\n");
#endif
}

void location_service_thread(void *argument)
{
    (void)argument;
}

/* The GNSS service is the location app's, and app_menu_init() starts it
 * unconditionally in that app: the host has no GNSS radio, so the task exits
 * immediately instead of running the receiver loop. */
void gnss_service_thread(void *argument)
{
    (void)argument;
}

/* setup_scr_time.c drives the clock from this one; the time source it belongs to
 * is an app module that the host does not build yet.  The scene sets the hands
 * itself (watch_earth_2015_update_time), so the face still shows a fixed time. */
void time_digital_clock_1_timer(lv_timer_t *timer)
{
    (void)timer;
}
