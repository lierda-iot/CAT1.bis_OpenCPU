#ifndef __LIOT_LOG_H__
#define __LIOT_LOG_H__

int syslogPrintf(const char *fmt, ...);
int syslogPrintfIsr(const char *fmt, ...);

#if defined(APP_GNSS_RAW_ONLY_EN) && APP_GNSS_RAW_ONLY_EN
/*
 * Temporary raw-NMEA bench build: keep the application log port for the GNSS
 * stream only. Every application trace macro is compiled out; the raw
 * forwarder calls syslogPrintf() directly for the NMEA lines.
 */
#define liot_trace(...) ((void)0)
#define Liot_TraceIsr(...) ((void)0)
#else
#define liot_trace(fmt, ...) syslogPrintf(fmt, ##__VA_ARGS__)
#define printf(fmt, ...) syslogPrintf(fmt, ##__VA_ARGS__)
#define Liot_TraceIsr(fmt, ...) syslogPrintfIsr(fmt, ##__VA_ARGS__)
#endif

#endif
