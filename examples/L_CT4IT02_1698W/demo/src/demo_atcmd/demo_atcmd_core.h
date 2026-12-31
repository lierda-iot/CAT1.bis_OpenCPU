#ifndef DEMO_ATCMD_CORE_H
#define DEMO_ATCMD_CORE_H

#include <stddef.h>

/*
 * Strict index parser for AT+DEMOAT=<index>.
 *
 * Accepts only a plain decimal number that fits in [0, count): no sign, no
 * leading/trailing spaces, no trailing characters. The range check runs on
 * every digit, so an overlong input is rejected before it can wrap around.
 *
 * Returns 0 and stores the index on success, -1 otherwise. Header-only so the
 * same code is host-testable without the SDK.
 */
static inline int demo_atcmd_parse_index(const char *arg, unsigned count,
                                         unsigned *out)
{
    unsigned long value = 0;
    const char *p = arg;

    if ((arg == NULL) || (out == NULL) || (count == 0u)) {
        return -1;
    }
    if ((*p < '0') || (*p > '9')) {
        return -1;
    }
    while ((*p >= '0') && (*p <= '9')) {
        value = (value * 10u) + (unsigned)(*p - '0');
        if (value >= count) {
            return -1;
        }
        p++;
    }
    if (*p != '\0') {
        return -1;
    }
    *out = (unsigned)value;
    return 0;
}

#endif /* DEMO_ATCMD_CORE_H */
