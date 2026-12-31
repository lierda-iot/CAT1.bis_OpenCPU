#ifndef GNSS_RAW_FWD_H
#define GNSS_RAW_FWD_H

#include <stddef.h>
#include <stdint.h>

/*
 * Temporary bench feature: forward the raw NMEA lines received from the GNSS
 * chip over the application log port (the USB AT port). The stream is line
 * oriented and only lines that start with '$' are forwarded, unmodified.
 *
 * Both calls are gated by APP_GNSS_RAW_FWD_EN at the call sites in
 * gnss_service.c and are not part of a normal product image.
 */
void gnss_raw_fwd_start(void);
void gnss_raw_fwd_push(const uint8_t *data, size_t size);

#endif /* GNSS_RAW_FWD_H */
