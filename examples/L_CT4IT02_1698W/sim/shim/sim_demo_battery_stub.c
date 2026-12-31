/*
 * The battery page reads one status snapshot per tick; the firmware's sampler owns
 * the ADC and the USB/STAT pins. The host has neither, so this answers with a
 * fixed, plausible full-battery snapshot instead of pulling demo_battery.c (and
 * with it the ADC and USB stacks) into the simulator.
 *
 * A fixed value is deliberate: the reference frame then depends on the page's
 * drawing code only, not on whatever a pretend ADC happened to return. State
 * fields stay zero, which is DEMO_BAT_CHG_IDLE with no source - the page draws an
 * idle battery at 100 %, and the shape is what the frame is for.
 *
 * Kept in the demo feature's source list, so the default build never sees
 * demo_battery.h.
 */
#include <string.h>

#ifndef SIM_FEATURE_DEMO
/* The default build has no demo page and no demo_battery.h on its include path. */
#else

#include "battery_service.h"

void demo_battery_get_status(demo_bat_status_t *out)
{
    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    out->mv = 4200;       /* full cell */
    out->percent = 100;
    out->usb_present = true;
    out->seq = 1U;        /* non-zero: "a sample exists" */
}

#endif /* SIM_FEATURE_DEMO */
