#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#if defined(__has_include)
#if __has_include("esp_heap_caps.h")
#include "esp_heap_caps.h"
#endif
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef void* liot_osal_task_handle_t;
typedef void* liot_osal_event_group_t;
typedef void* liot_osal_mutex_t;
typedef void* liot_osal_timer_t;
typedef void* liot_osal_queue_t;
typedef void* liot_osal_binary_sem_t;
typedef uint32_t liot_osal_wait_ticks_t;

#define LIOT_OSAL_HAS_QUEUE 1
#define LIOT_OSAL_HAS_EVENT_GROUP 1
#define LIOT_OSAL_HAS_MUTEX 1
#define LIOT_OSAL_HAS_BINARY_SEM 1
#define LIOT_OSAL_HAS_TASK_NOTIFY 1
#define LIOT_OSAL_HAS_TIMER_ONCE 1

#define LIOT_OSAL_WAIT_FOREVER UINT32_MAX
#define LIOT_OSAL_TASK_NO_AFFINITY (-1)
#define LIOT_OSAL_MEM_CAP_DEFAULT 0U

#ifndef LIOT_OSAL_MEM_CAP_SPIRAM
#if defined(MALLOC_CAP_SPIRAM)
#define LIOT_OSAL_MEM_CAP_SPIRAM MALLOC_CAP_SPIRAM
#else
#define LIOT_OSAL_MEM_CAP_SPIRAM (1U << 0)
#endif
#endif

#ifndef LIOT_OSAL_MEM_CAP_8BIT
#if defined(MALLOC_CAP_8BIT)
#define LIOT_OSAL_MEM_CAP_8BIT MALLOC_CAP_8BIT
#else
#define LIOT_OSAL_MEM_CAP_8BIT (1U << 1)
#endif
#endif

#ifndef LIOT_OSAL_MEM_CAP_INTERNAL
#if defined(MALLOC_CAP_INTERNAL)
#define LIOT_OSAL_MEM_CAP_INTERNAL MALLOC_CAP_INTERNAL
#else
#define LIOT_OSAL_MEM_CAP_INTERNAL (1U << 2)
#endif
#endif

typedef enum {
    LIOT_OSAL_OK = 0,
    LIOT_OSAL_ERR_FAIL = -1,
    LIOT_OSAL_ERR_NO_MEM = -2,
    LIOT_OSAL_ERR_INVALID_ARG = -3,
    LIOT_OSAL_ERR_INVALID_STATE = -4,
    LIOT_OSAL_ERR_NOT_SUPPORTED = -7,
    LIOT_OSAL_ERR_TIMEOUT = -8,
} liot_osal_status_t;

typedef struct {
    uint32_t stack_size;
    int priority;
    int core_id;
    uint32_t stack_memory_caps;
} liot_osal_task_config_t;

void* liot_osal_malloc(size_t size);
void* liot_osal_malloc_caps(size_t size, uint32_t memory_caps);
void* liot_osal_calloc(size_t count, size_t size);
void* liot_osal_calloc_caps(size_t count, size_t size, uint32_t memory_caps);
void* liot_osal_realloc(void* ptr, size_t size);
char* liot_osal_strdup(const char* str);
char* liot_osal_strndup(const char* str, size_t len);
void liot_osal_free(void* ptr);
/** Free bytes in heaps matching memory_caps (LIOT_OSAL_MEM_CAP_DEFAULT means the
 *  default malloc heaps). Diagnostic only. EC718 reports the liot_rtos heap for
 *  LIOT_OSAL_MEM_CAP_DEFAULT and 0 for other caps; backends that cannot report
 *  it return 0 (other non-ESP FreeRTOS, CMSIS-RTOS2 compat, Linux). */
size_t liot_osal_mem_get_free_size(uint32_t memory_caps);
/** Largest single block that could be allocated with memory_caps right now.
 *  Same caps and unsupported-backend semantics as liot_osal_mem_get_free_size(). */
size_t liot_osal_mem_get_largest_free_block(uint32_t memory_caps);
uint32_t liot_osal_random_u32(void);
int64_t liot_osal_now_ms(void);
int64_t liot_osal_now_us(void);

liot_osal_queue_t liot_osal_queue_create(uint32_t len, size_t item_size);
void liot_osal_queue_delete(liot_osal_queue_t queue);
/** Queue send/send_front/receive: ticks == 0 polls once. Native FreeRTOS and
 *  Linux backends return LIOT_OSAL_ERR_TIMEOUT for an otherwise valid full
 *  send queue or empty receive queue. Invalid arguments and other backend
 *  errors retain their error mapping.
 *  The caller must keep the queue alive throughout the operation. */
liot_osal_status_t liot_osal_queue_send(liot_osal_queue_t queue, const void* item,
                                        liot_osal_wait_ticks_t ticks);
liot_osal_status_t liot_osal_queue_send_front(liot_osal_queue_t queue, const void* item,
                                              liot_osal_wait_ticks_t ticks);
liot_osal_status_t liot_osal_queue_receive(liot_osal_queue_t queue, void* item,
                                           liot_osal_wait_ticks_t ticks);

liot_osal_event_group_t liot_osal_event_group_create(void);
void liot_osal_event_group_delete(liot_osal_event_group_t group);
uint32_t liot_osal_event_group_set_bits(liot_osal_event_group_t group, uint32_t bits);
uint32_t liot_osal_event_group_clear_bits(liot_osal_event_group_t group, uint32_t bits);
uint32_t liot_osal_event_group_get_bits(liot_osal_event_group_t group);
uint32_t liot_osal_event_group_wait_bits(liot_osal_event_group_t group, uint32_t bits,
                                         bool clear_on_exit, bool wait_for_all,
                                         liot_osal_wait_ticks_t ticks);

liot_osal_mutex_t liot_osal_mutex_create(void);
void liot_osal_mutex_delete(liot_osal_mutex_t mutex);
bool liot_osal_mutex_lock(liot_osal_mutex_t mutex, uint32_t timeout_ms);
void liot_osal_mutex_unlock(liot_osal_mutex_t mutex);

/** Create a binary semaphore that starts empty (not available). */
liot_osal_binary_sem_t liot_osal_binary_sem_create(void);
void liot_osal_binary_sem_delete(liot_osal_binary_sem_t sem);
/** Make the semaphore available. Giving an already available semaphore keeps one
 *  token and still returns LIOT_OSAL_OK. */
liot_osal_status_t liot_osal_binary_sem_give(liot_osal_binary_sem_t sem);
/** Interrupt-safe give with the same semantics as liot_osal_binary_sem_give().
 *  Returns LIOT_OSAL_ERR_NOT_SUPPORTED on backends without an ISR-safe primitive
 *  (CMSIS-RTOS2 compat); callers must then keep a bounded polling fallback. */
liot_osal_status_t liot_osal_binary_sem_give_from_isr(liot_osal_binary_sem_t sem,
                                                     bool *higher_priority_task_woken);
/** Wait up to ticks (0 polls) and consume the token. Returns LIOT_OSAL_OK when
 *  taken and LIOT_OSAL_ERR_TIMEOUT otherwise. */
liot_osal_status_t liot_osal_binary_sem_take(liot_osal_binary_sem_t sem,
                                            liot_osal_wait_ticks_t ticks);

liot_osal_status_t liot_osal_task_create(liot_osal_task_handle_t* task, const char* name,
                                         void (*task_fn)(void*), void* arg,
                                         const liot_osal_task_config_t* conf);
void liot_osal_task_delete(liot_osal_task_handle_t task);
/** OR notification flags into a task's pending flag set. */
liot_osal_status_t liot_osal_task_notify(liot_osal_task_handle_t task, uint32_t flags);
/** OR notification flags from an interrupt-safe producer into a task's pending flag set. */
liot_osal_status_t liot_osal_task_notify_from_isr(liot_osal_task_handle_t task,
                                                 uint32_t flags,
                                                 bool *higher_priority_task_woken);
/** Wait for pending flags, returning and atomically consuming the reported flags. */
uint32_t liot_osal_task_wait(liot_osal_wait_ticks_t ticks);
/** Return the calling task's pending flags without consuming them. */
uint32_t liot_osal_task_flags_get(void);
liot_osal_task_handle_t liot_osal_task_current(void);
uint32_t liot_osal_task_stack_free_bytes(liot_osal_task_handle_t task);
void liot_osal_task_exit(void);

liot_osal_timer_t liot_osal_timer_create(const char* name, void (*callback)(void*), void* arg);
liot_osal_status_t liot_osal_timer_start_once(liot_osal_timer_t timer, uint32_t delay_ms);
/** Start/restart once without waiting on a timer command queue or backend lock.
 *  A busy queue/lock returns LIOT_OSAL_ERR_TIMEOUT; delay 0 is clamped to 1 ms. */
liot_osal_status_t liot_osal_timer_start_once_try(liot_osal_timer_t timer, uint32_t delay_ms);
liot_osal_status_t liot_osal_timer_stop(liot_osal_timer_t timer);
void liot_osal_timer_delete(liot_osal_timer_t timer);

liot_osal_wait_ticks_t liot_osal_ms_to_ticks(uint32_t ms);
uint32_t liot_osal_ticks_to_ms(liot_osal_wait_ticks_t ticks);
liot_osal_wait_ticks_t liot_osal_tick_get(void);
void liot_osal_sleep_ms(uint32_t delay_ms);

#ifdef __cplusplus
}
#endif
