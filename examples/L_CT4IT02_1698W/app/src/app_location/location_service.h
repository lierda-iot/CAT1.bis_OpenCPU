#ifndef LOCATION_SERVICE_H
#define LOCATION_SERVICE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * The location service: GNSS fix source, data call, AGNSS assistance and the
 * reverse-geocode request.
 *
 * It used to be one file with the page, sharing a single context struct that
 * both sides wrote. The split is by owner:
 *
 *   service  owns the network, the request task and the last result
 *   page     owns the widgets, the timers and what the user is looking at
 *
 * The page never blocks on the service: it polls take_network_result() and
 * take_result() from its own timer, which is exactly what the old shared flags
 * did - only the flags are now private to the service, and taking one clears it.
 *
 * Both live in app/ because both are product code; demo/src/demo_location only
 * keeps the demo entry thread, which drives this service.
 */

#define LOCATION_LOG_PREFIX       "[location]"
#define LOCATION_DESC_SIZE        160

typedef struct {
    int32_t latitude_e7;
    int32_t longitude_e7;
    uint16_t accuracy_m;
    bool valid;
} location_fix_t;

/* Latest fix, from the GNSS module (or the mock when GNSS is off). */
bool location_service_source_get(location_fix_t *fix);

/* Bring the data call up. Returns 0 on success and leaves a result queued for
 * the page (see take_network_result). */
int location_service_network_prepare(void);

/* Fetch RTCM from the AGNSS endpoint and push it into the GNSS UART. */
int location_service_agnss_download_and_inject(void);

/* Queue a reverse-geocode request for the current fix. Returns 0 when the task
 * was created; non-zero means nothing was started. */
int location_service_request_start(void);

/* True while a request is queued or running. */
bool location_service_request_active(void);

/* True once the data call is up. */
bool location_service_network_ready(void);

/* Generation bump: the page does this on enter and exit so a request that
 * finishes late cannot paint a page that is gone. */
void location_service_generation_bump(void);
uint32_t location_service_generation(void);

/* Consume a queued network result. Returns true and writes *result when one was
 * pending; the pending flag is cleared. */
bool location_service_take_network_result(int *result);

/* Consume a finished request. Returns true and writes the code plus the
 * description (when code == 0) when one was pending. */
bool location_service_take_result(int *result, char *description, size_t size);

/* App-mode background thread: brings the network up, injects AGNSS, exits. */
void location_service_thread(void *argument);

/* Lazily start the background thread once; the page calls this on enter. */
void location_service_start_background(void);

#ifdef __cplusplus
}
#endif

#endif /* LOCATION_SERVICE_H */
