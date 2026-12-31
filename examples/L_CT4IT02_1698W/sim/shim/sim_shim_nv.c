/*
 * NVRAM stand-in: a small in-RAM store with the product's semantics.
 *
 * It is a store, not a no-op, on purpose. The page under test writes what it caught and reads it back
 * on entry, so a stub that always failed would render a different page than the device and the
 * baseline would capture the stub rather than the product.
 */
#include <string.h>

#include "liot_nv.h"

#define SIM_NV_BYTES 8192u

static unsigned char g_nv[SIM_NV_BYTES];
static unsigned int g_nv_reads;
static unsigned int g_nv_writes;

BOOL Liot_nvmRead(UINT8 *data, UINT32 size, UINT32 offset)
{
    if (data == NULL || offset + size > SIM_NV_BYTES) {
        return FALSE;
    }
    memcpy(data, g_nv + offset, size);
    g_nv_reads++;
    return TRUE;
}

BOOL Liot_nvmWrite(UINT8 *data, UINT32 size, UINT32 offset)
{
    if (data == NULL || offset + size > SIM_NV_BYTES) {
        return FALSE;
    }
    memcpy(g_nv + offset, data, size);
    g_nv_writes++;
    return TRUE;
}

unsigned int sim_shim_nv_reads(void)
{
    return g_nv_reads;
}

unsigned int sim_shim_nv_writes(void)
{
    return g_nv_writes;
}
