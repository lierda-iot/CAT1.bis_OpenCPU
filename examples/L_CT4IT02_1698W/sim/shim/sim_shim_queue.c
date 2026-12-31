/*
 * Message queue stand-in for the demo scene.
 *
 * Only compiled when the simulator is built with --feature demo (see
 * tools/build.py), so the default build keeps exactly the sources it had.
 *
 * Semantics are deliberately the ones the demo code already assumes:
 *   - a queue holds maxNumber items of maxSize bytes each (the firmware's
 *     liot_rtos_queue_create takes the item size first, then the depth);
 *   - release() with LIOT_NO_WAIT never blocks, because the demos call it from
 *     a key callback and drop the event rather than stall the caller;
 *   - wait() with LIOT_NO_WAIT never blocks either: demo_progress_bar drains
 *     its queue inside the LVGL timer that also pumps the display, so blocking
 *     there would freeze the page.
 *
 * SDL's mutex and condition variable are used rather than a new dependency:
 * SDL2 is already linked for the windowed build.  A queue is 8 slots; the
 * demos use one or two, and a table is easier to reason about than a heap
 * allocation per queue.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <SDL_mutex.h>

#include "liot_os.h"

#include "sim_shim.h"

#define SIM_QUEUE_SLOTS 8

typedef struct sim_queue {
    int used;
    uint8_t *buffer;
    uint32_t item_size;
    uint32_t capacity;
    uint32_t count;
    uint32_t head;      /* index of the next item to read */
    uint32_t tail;      /* index of the next free slot */
    SDL_mutex *lock;
    SDL_cond *room;     /* signalled when an item is taken out */
    SDL_cond *data;     /* signalled when an item is put in */
} sim_queue_t;

static sim_queue_t g_queues[SIM_QUEUE_SLOTS];

static sim_queue_t *as_queue(liot_queue_t reference)
{
    sim_queue_t *queue = (sim_queue_t *)reference;
    if (queue == NULL || queue < g_queues || queue >= g_queues + SIM_QUEUE_SLOTS) {
        return NULL;
    }
    return queue->used ? queue : NULL;
}

static uint32_t clamp_timeout(uint32_t timeout)
{
    /* The sim's tick is 1 ms (SIM_TICK_MS), so a tick is a millisecond here. */
    return timeout;
}

LiotOSStatus_t liot_rtos_queue_create(liot_queue_t *msgQRef, uint32 maxSize, uint32 maxNumber)
{
    int slot;

    if (msgQRef == NULL || maxSize == 0u || maxNumber == 0u) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    for (slot = 0; slot < SIM_QUEUE_SLOTS; ++slot) {
        sim_queue_t *queue = &g_queues[slot];
        if (queue->used) {
            continue;
        }
        memset(queue, 0, sizeof(*queue));
        queue->buffer = (uint8_t *)calloc((size_t)maxSize * maxNumber, 1u);
        queue->lock = SDL_CreateMutex();
        queue->room = SDL_CreateCond();
        queue->data = SDL_CreateCond();
        if (queue->buffer == NULL || queue->lock == NULL || queue->room == NULL ||
            queue->data == NULL) {
            free(queue->buffer);
            if (queue->lock != NULL) {
                SDL_DestroyMutex(queue->lock);
            }
            if (queue->room != NULL) {
                SDL_DestroyCond(queue->room);
            }
            if (queue->data != NULL) {
                SDL_DestroyCond(queue->data);
            }
            memset(queue, 0, sizeof(*queue));
            return LIOT_OSI_QUEUE_CREATE_FAIL;
        }
        queue->item_size = maxSize;
        queue->capacity = maxNumber;
        queue->used = 1;
        *msgQRef = queue;
        return LIOT_OSI_SUCCESS;
    }
    return LIOT_OSI_QUEUE_CREATE_FAIL;
}

LiotOSStatus_t liot_rtos_queue_release(liot_queue_t msgQRef, uint32 size, uint8 *msgPtr,
                                       uint32 timeout)
{
    sim_queue_t *queue = as_queue(msgQRef);
    LiotOSStatus_t result = LIOT_OSI_SUCCESS;

    if (queue == NULL || msgPtr == NULL || size != queue->item_size) {
        return LIOT_OSI_QUEUE_RELEASE_FAIL;
    }
    SDL_LockMutex(queue->lock);
    if (queue->count == queue->capacity) {
        if (timeout == LIOT_NO_WAIT) {
            result = LIOT_OSI_QUEUE_IS_FULL;
        } else {
            /* Wait for the reader.  A timed wait is enough: no caller in the demos
             * needs an unbounded send, and an unbounded one could hang the scene. */
            uint32_t waited = 0u;
            uint32_t budget = (timeout == LIOT_WAIT_FOREVER) ? 1000u : clamp_timeout(timeout);
            while (queue->count == queue->capacity && waited < budget) {
                SDL_CondWaitTimeout(queue->room, queue->lock, 1);
                waited++;
            }
            if (queue->count == queue->capacity) {
                result = LIOT_OSI_QUEUE_IS_FULL;
            }
        }
    }
    if (result == LIOT_OSI_SUCCESS) {
        memcpy(queue->buffer + (size_t)queue->tail * queue->item_size, msgPtr, size);
        queue->tail = (queue->tail + 1u) % queue->capacity;
        queue->count++;
        SDL_CondSignal(queue->data);
    }
    SDL_UnlockMutex(queue->lock);
    return result;
}

LiotOSStatus_t liot_rtos_queue_release_isr(liot_queue_t msgQRef, uint32 size, uint8 *msgPtr)
{
    return liot_rtos_queue_release(msgQRef, size, msgPtr, LIOT_NO_WAIT);
}

LiotOSStatus_t liot_rtos_queue_release_front(liot_queue_t msgQRef, uint32 size, uint8 *msgPtr,
                                             uint32 timeout)
{
    sim_queue_t *queue = as_queue(msgQRef);
    LiotOSStatus_t result;

    (void)timeout;
    if (queue == NULL || msgPtr == NULL || size != queue->item_size) {
        return LIOT_OSI_QUEUE_RELEASE_FAIL;
    }
    SDL_LockMutex(queue->lock);
    if (queue->count == queue->capacity) {
        result = LIOT_OSI_QUEUE_IS_FULL;
    } else {
        queue->head = (queue->head + queue->capacity - 1u) % queue->capacity;
        memcpy(queue->buffer + (size_t)queue->head * queue->item_size, msgPtr, size);
        queue->count++;
        result = LIOT_OSI_SUCCESS;
        SDL_CondSignal(queue->data);
    }
    SDL_UnlockMutex(queue->lock);
    return result;
}

LiotOSStatus_t liot_rtos_queue_wait(liot_queue_t msgQRef, uint8 *recvMsg, uint32 size,
                                    uint32 timeout)
{
    sim_queue_t *queue = as_queue(msgQRef);
    LiotOSStatus_t result = LIOT_OSI_SUCCESS;

    if (queue == NULL || recvMsg == NULL || size != queue->item_size) {
        return LIOT_OSI_QUEUE_RECEIVE_FAIL;
    }
    SDL_LockMutex(queue->lock);
    if (queue->count == 0u) {
        if (timeout == LIOT_NO_WAIT) {
            result = LIOT_OSI_QUEUE_RECEIVE_FAIL;
        } else {
            uint32_t waited = 0u;
            uint32_t budget = (timeout == LIOT_WAIT_FOREVER) ? 1000u : clamp_timeout(timeout);
            while (queue->count == 0u && waited < budget) {
                SDL_CondWaitTimeout(queue->data, queue->lock, 1);
                waited++;
            }
            if (queue->count == 0u) {
                result = LIOT_OSI_QUEUE_RECEIVE_FAIL;
            }
        }
    }
    if (result == LIOT_OSI_SUCCESS) {
        memcpy(recvMsg, queue->buffer + (size_t)queue->head * queue->item_size, size);
        queue->head = (queue->head + 1u) % queue->capacity;
        queue->count--;
        SDL_CondSignal(queue->room);
    }
    SDL_UnlockMutex(queue->lock);
    return result;
}

LiotOSStatus_t liot_rtos_queue_get_cnt(liot_queue_t msgQRef, uint32 *maxNumber)
{
    sim_queue_t *queue = as_queue(msgQRef);

    if (queue == NULL || maxNumber == NULL) {
        return LIOT_OSI_QUEUE_GET_CNT_FAIL;
    }
    SDL_LockMutex(queue->lock);
    *maxNumber = queue->count;
    SDL_UnlockMutex(queue->lock);
    return LIOT_OSI_SUCCESS;
}

LiotOSStatus_t liot_rtos_queue_delete(liot_queue_t msgQRef)
{
    sim_queue_t *queue = as_queue(msgQRef);

    if (queue == NULL) {
        return LIOT_OSI_QUEUE_DELETE_FAIL;
    }
    SDL_DestroyCond(queue->data);
    SDL_DestroyCond(queue->room);
    SDL_DestroyMutex(queue->lock);
    free(queue->buffer);
    memset(queue, 0, sizeof(*queue));
    return LIOT_OSI_SUCCESS;
}

/* ------------------------------------------------------------------- selftest */

int sim_shim_queue_selftest(void)
{
    liot_queue_t queue = NULL;
    uint8_t out[2] = {0u, 0u};
    uint8_t one = 1u;
    uint8_t two = 2u;
    uint8_t three = 3u;
    int failures = 0;

    if (liot_rtos_queue_create(&queue, sizeof(uint8_t), 2u) != LIOT_OSI_SUCCESS) {
        fprintf(stderr, "[queue] create failed\n");
        return 1;
    }
    /* Empty queue: a non-blocking read fails rather than returning junk. */
    if (liot_rtos_queue_wait(queue, out, sizeof(uint8_t), LIOT_NO_WAIT) == LIOT_OSI_SUCCESS) {
        fprintf(stderr, "[queue] empty read succeeded\n");
        failures++;
    }
    if (liot_rtos_queue_release(queue, sizeof(one), &one, LIOT_NO_WAIT) != LIOT_OSI_SUCCESS ||
        liot_rtos_queue_release(queue, sizeof(two), &two, LIOT_NO_WAIT) != LIOT_OSI_SUCCESS) {
        fprintf(stderr, "[queue] two sends failed\n");
        failures++;
    }
    /* Full: the third send is refused, not a silent overwrite. */
    if (liot_rtos_queue_release(queue, sizeof(three), &three, LIOT_NO_WAIT) == LIOT_OSI_SUCCESS) {
        fprintf(stderr, "[queue] overflow accepted\n");
        failures++;
    }
    /* FIFO order. */
    if (liot_rtos_queue_wait(queue, out, sizeof(uint8_t), LIOT_NO_WAIT) != LIOT_OSI_SUCCESS ||
        out[0] != 1u) {
        fprintf(stderr, "[queue] first item was %u, expected 1\n", (unsigned)out[0]);
        failures++;
    }
    if (liot_rtos_queue_wait(queue, out, sizeof(uint8_t), LIOT_NO_WAIT) != LIOT_OSI_SUCCESS ||
        out[0] != 2u) {
        fprintf(stderr, "[queue] second item was %u, expected 2\n", (unsigned)out[0]);
        failures++;
    }
    /* Wrapped queue still works: send, read, send, read. */
    if (liot_rtos_queue_release(queue, sizeof(three), &three, LIOT_NO_WAIT) != LIOT_OSI_SUCCESS ||
        liot_rtos_queue_wait(queue, out, sizeof(uint8_t), LIOT_NO_WAIT) != LIOT_OSI_SUCCESS ||
        out[0] != 3u) {
        fprintf(stderr, "[queue] wrap-around lost an item\n");
        failures++;
    }
    if (liot_rtos_queue_delete(queue) != LIOT_OSI_SUCCESS) {
        fprintf(stderr, "[queue] delete failed\n");
        failures++;
    }
    return failures == 0 ? 0 : 1;
}
