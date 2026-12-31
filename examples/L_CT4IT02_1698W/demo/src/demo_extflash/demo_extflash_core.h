#ifndef DEMO_EXTFLASH_CORE_H
#define DEMO_EXTFLASH_CORE_H

#include <stdbool.h>
#include <stdint.h>

/*
 * Pure pattern/tick helpers shared by both extflash shapes. Header-only on
 * purpose so the same source is host-testable without the liot RTOS / flash
 * dependency.
 */

/*
 * buffer[i] = seed + i*step, truncated to uint8 (wrap).
 *
 * One helper covers both shapes: the raw shape passes step 1, the fs shape
 * passes step 3, and the host test pins both sequences.
 */
static inline void demo_extflash_core_fill_pattern(uint8_t *buffer,
                                                   uint32_t len,
                                                   uint8_t seed,
                                                   uint8_t step)
{
    uint32_t i;

    if (buffer == NULL) {
        return;
    }

    for (i = 0; i < len; ++i) {
        buffer[i] = (uint8_t)(seed + (uint8_t)(i * (uint32_t)step));
    }
}

/*
 * Ticks elapsed between now and start_tick with uint32 wraparound.
 * `now` is injected so the wrap behavior is host-testable; production callers
 * read it from the RTOS tick.
 */
static inline uint32_t demo_extflash_core_tick_elapsed(uint32_t now,
                                                       uint32_t start_tick)
{
    return (uint32_t)(now - start_tick);
}

#endif /* DEMO_EXTFLASH_CORE_H */
