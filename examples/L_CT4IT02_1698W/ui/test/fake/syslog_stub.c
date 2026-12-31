/*
 * syslogPrintf on the host.
 *
 * ui_scrshot.c includes liot_log.h for its refusal traces, and the firmware provides this symbol.
 * The host unit test links ui_scrshot.c directly, so it has to provide one too - otherwise the
 * include path alone only moves the failure from "no such file" to "undefined reference".
 *
 * The stub is silent on purpose: a test that asserts on UI state has no business printing the
 * page's log traffic.
 */
#include <stdarg.h>

int syslogPrintf(const char *fmt, ...)
{
    (void)fmt;
    return 0;
}
