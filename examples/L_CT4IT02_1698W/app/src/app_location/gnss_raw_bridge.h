#ifndef GNSS_RAW_BRIDGE_H
#define GNSS_RAW_BRIDGE_H

#include <stddef.h>
#include <stdint.h>

/*
 * Temporary transparent bridge on the separate USB CDC port named
 * "Lierda Uart Port" in the device manager (SDK port L_USBCOM).
 *
 * Host bytes are forwarded to GNSS UART2 without AT framing; every byte
 * received from GNSS (NMEA and binary responses) is sent back unchanged on the
 * same USB port. The AT port remains independent.
 */
void gnss_raw_bridge_start(void);
void gnss_raw_bridge_on_gnss_rx(const uint8_t *data, size_t size);

#endif /* GNSS_RAW_BRIDGE_H */
