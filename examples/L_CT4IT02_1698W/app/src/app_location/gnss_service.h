#ifndef GNSS_SERVICE_H
#define GNSS_SERVICE_H

/*
 * The GNSS service: UART bring-up, NMEA parsing, the last fix and the AGNSS
 * assistance injection.
 *
 * It started life as demo_gnss and the location page consumed it from the demo
 * tree; plan stage S4 promoted it to app/src/services. What stays in demo is
 * its own entry thread (liot_gnss_demo_thread).
 */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

bool gnss_service_get_location(int32_t *latitude_e7, int32_t *longitude_e7);
bool gnss_service_uart_ready(void);
bool gnss_service_has_fix(void);
int gnss_service_visible_satellites(void);
int gnss_service_inject_assistance(const uint8_t *data, size_t size);
int gnss_service_query_assistance(void);
/* Raw TX to the GNSS UART (temporary bench AT bridge). 0 = all bytes sent. */
int gnss_service_send_raw(const uint8_t *data, size_t size);

/* On-demand lifecycle for the app page. acquire() starts the worker and the
 * UART/power bring-up once; release() parks the worker so it does not poll,
 * parse or log NMEA until the next acquire. */
bool gnss_service_acquire(void);
void gnss_service_release(void);

/* Bring-up thread: AON/voltage, UART2 pin mux, peripheral power, then the NMEA
 * loop. Both modes start it (app_menu in app mode, 0demo_main's demo thread,
 * which is a one-line forward), so it is the service's start path. */
void gnss_service_thread(void *argv);

#endif
