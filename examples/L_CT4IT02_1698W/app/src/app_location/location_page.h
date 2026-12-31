#ifndef LOCATION_PAGE_H
#define LOCATION_PAGE_H

#ifdef __cplusplus
extern "C" {
#endif

/*
 * The product's Location page entry points.
 *
 * The page used to live in demo/src/demo_location/demo_location.c together with
 * the service. It is a product page: the menu opens it, the app boots into it in
 * single-app mode, and its long-press returns to the generated positioning
 * poster. Its service lives in app/src/services/location (see location_service.h).
 */
void location_page_enter(void);
void location_page_enter_async(void);

/*
 * Stop the page without loading another screen: the board map uses this as its
 * back target, so the result timer and the service generation do not keep
 * running behind a screen nobody can see. Safe when the page is not up.
 */
void location_page_stop(void);

#ifdef __cplusplus
}
#endif

#endif /* LOCATION_PAGE_H */
