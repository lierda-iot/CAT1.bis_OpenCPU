/*
 * demo_gnss.c - the GNSS demo entry.
 *
 * The UART bring-up, the NMEA parsing, the fix bookkeeping and the AGNSS
 * injection moved to app/src/services/gnss/gnss_service.c in plan stage S4.
 * This file only forwards the thread 0demo_main.c starts, because the bring-up
 * is the same code app mode needs - it is a service start path, not demo logic.
 */
#include "demo_gnss.h"
#include "gnss_service.h"

void liot_gnss_demo_thread(void *argv)
{
    gnss_service_thread(argv);
}
