/*
 * Force-included into every host translation unit (see PRODUCT_DEFINES).
 *
 * The firmware build passes a global include list to the compiler, so product
 * code may call CMSIS functions without including a CMSIS header - sc7a20h.c
 * calls osDelay() exactly that way.  The host build has no such list, so this
 * prelude supplies the declaration once, before anything else is parsed.
 *
 * Keep it to headers: anything with side effects here would run in every file.
 */
#ifndef SIM_HOST_PRELUDE_H
#define SIM_HOST_PRELUDE_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "cmsis_os2.h"

#endif /* SIM_HOST_PRELUDE_H */
