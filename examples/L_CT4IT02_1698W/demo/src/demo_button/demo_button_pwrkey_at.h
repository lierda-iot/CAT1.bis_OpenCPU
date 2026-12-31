/**
 * @file demo_button_pwrkey_at.h
 * @brief AT handlers for the button black box and injection
 *
 * @details
 *     AT+PWRKEYLOG?            <count>,<total>   how much is readable
 *     AT+PWRKEYLOG=<index>     <seq>,<s>,<ev>,<act>  one entry, 0 = oldest
 *     AT+PWRKEYLOG=clear       empty the ring
 *     AT+PWRKEY=<ev>           inject press|release|long|repeat (bench builds only)
 *     AT+PWRKEYSET=<ms>        move the long-press threshold, 1..32767
 *
 * One entry per query on purpose: a single reply line has a fixed budget, and
 * a 32-line dump would either truncate silently or need a streaming reply that
 * the AT layer here does not offer.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-27
 * @version 1.0
 */

#ifndef DEMO_BUTTON_PWRKEY_AT_H
#define DEMO_BUTTON_PWRKEY_AT_H

#include "liot_at_cmd.h"

/**
 * @brief AT+PWRKEYLOG: dump one entry or the summary, clear on demand.
 *
 * @param input AT input.
 *
 * @return AT result.
 */
liot_at_result_enum_type demo_button_pwrkey_at_keylog(const liot_atCommand_Input *input);

/**
 * @brief AT+PWRKEY: inject one synthetic key event.
 *
 * @param input AT input.
 *
 * @return AT result.
 */
liot_at_result_enum_type demo_button_pwrkey_at_key(const liot_atCommand_Input *input);

/**
 * @brief AT+PWRKEYSET: read or move the long-press threshold.
 *
 * @param input AT input.
 *
 * @return AT result.
 */
liot_at_result_enum_type demo_button_pwrkey_at_keyset(const liot_atCommand_Input *input);

#endif /* DEMO_BUTTON_PWRKEY_AT_H */
