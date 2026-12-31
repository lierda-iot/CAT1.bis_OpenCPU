#ifndef GNSS_RAW_AT_H
#define GNSS_RAW_AT_H

#include "liot_at_cmd.h"

/*
 * Temporary TTFF bench helpers. They let a host send vendor commands to the
 * GNSS chip through the USB AT port while the receiver's NMEA lines continue
 * to flow in the other direction. Both handlers exist only when
 * APP_GNSS_RAW_AT_EN is compiled in.
 *
 * AT+GNSSRAW=<ascii>  sends <ascii> plus CR/LF.
 * AT+GNSSHEX=<hex>    sends exactly the decoded bytes, no implicit CR/LF.
 */
liot_at_result_enum_type gnss_raw_at_cmd_ascii(const liot_atCommand_Input *input);
liot_at_result_enum_type gnss_raw_at_cmd_hex(const liot_atCommand_Input *input);

#endif /* GNSS_RAW_AT_H */
