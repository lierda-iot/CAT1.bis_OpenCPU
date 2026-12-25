/**
 * @file liot_http_lock.h
 * @brief Global HTTP lock shared by all HTTPClient users
 *
 * HTTPClient (httpConnect/httpSendRequest/httpRecvResponse/httpClose) must
 * not be used by two applications at the same time (e.g. CTCC DM auto-register
 * and liot_httpc based apps), otherwise the system may crash.
 * Every user must hold this lock around one complete request:
 *     if (liot_httpc_lock_acquire(timeoutMs) == LIOT_HTTPC_SUCCESS)
 *     { ...one request...; liot_httpc_lock_release(); }
 *
 * Implementation: liot_rtos_mutex_* (FreeRTOS recursive mutex).
 * Rules:
 *   - Acquire and release MUST be in the SAME thread (owner check in FreeRTOS,
 *     release from another thread silently fails and the lock is never freed).
 *   - Recursive: same thread may acquire again, but must release the same
 *     number of times.
 *   - Lock order: take this global lock first, then any per-client lock.
 */
#ifndef LIOT_HTTP_LOCK_H
#define LIOT_HTTP_LOCK_H

#include <stdint.h>
#include "liot_http.h"
#include "liot_os.h"

#ifdef __cplusplus
extern "C" {
#endif

#define LIOT_HTTP_LOCK_WAIT_FOREVER   LIOT_WAIT_FOREVER

/* create the lock, safe to call more than once; call early at system init.
 * return: LIOT_HTTPC_SUCCESS / LIOT_HTTPC_ERR_UNKNOWN (mutex create failed) */
int liot_httpc_lock_init(void);

/* timeoutMs: milliseconds, or LIOT_HTTP_LOCK_WAIT_FOREVER
 * return: LIOT_HTTPC_SUCCESS      lock acquired
 *         LIOT_HTTPC_ERR_BUSY     HTTPClient is in use by another app (wait timeout)
 *         LIOT_HTTPC_ERR_UNKNOWN  lock could not be created */
int liot_httpc_lock_acquire(uint32_t timeoutMs);

/* release the lock, must be called by the thread that acquired it */
void liot_httpc_lock_release(void);

#ifdef __cplusplus
}
#endif

#endif /* LIOT_HTTP_LOCK_H */
