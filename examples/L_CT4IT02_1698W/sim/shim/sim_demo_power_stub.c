/*
 * The key-monitor page reads the button demo's event ring; the button demo can shut
 * the module down on a long press. The host has no power controller, so the call has
 * to exist and must not pretend to work - it returns "not supported" and the page
 * carries on, which is the shape the other stubs use.
 *
 * Compiled only under SIM_FEATURE_DEMO, so the default build never sees it.
 */
#ifndef SIM_FEATURE_DEMO
#else

#include "liot_type.h"   /* UINT8 and friends: liot_power.h assumes them */
#include "liot_power.h"
#include "liot_at_cmd.h"

liot_power_errcode_e liot_power_down(liot_powd_mode_e powd_mode)
{
    (void)powd_mode;
    return LIOT_POWER_POWD_EXECUTE_ERR;
}


/* The button demo answers an AT command when it shuts down. Nothing on the host
 * sends AT, so the reply is accepted and dropped; the page never sees it. */
int liot_atcmd_reply(liot_atHandle atHandle, liot_at_result_enum_type result_code,
                     const CHAR *resp_str)
{
    (void)atHandle;
    (void)result_code;
    (void)resp_str;
    return 0;
}

#endif /* SIM_FEATURE_DEMO */
