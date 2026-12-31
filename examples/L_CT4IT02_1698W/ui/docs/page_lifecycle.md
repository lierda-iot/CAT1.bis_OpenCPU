# Page lifecycle and asynchronous stop

This contract covers `ui_page.h`, `ui_nav.h` and `ui_page.c`. One UI owner
serializes navigation, callbacks, polling, completion handling and reclamation.
Workers send copied generation values through application queues; they never
call the host or LVGL. The host provides no synchronization for concurrent access.

## Compatibility and binding

`ui_page_t` retains its four fields: `name`, `enter`, `exit`, `on_event`.
Existing positional static initializers still work. Without a lifecycle sidecar,
navigation still completes `exit` then `enter` synchronously. Runtime layout has
grown, so callers must be rebuilt; this is source compatibility, not binary ABI compatibility.

| Action | Fixed value | Meaning |
| --- | --- | --- |
| `UI_NAV_NONE` | 0 | No completed display/leave action; a stop may still be pending |
| `UI_NAV_SHOW` | 1 | Destination successfully entered |
| `UI_NAV_LEAVE` | 2 | Previous owner reclaimed; application decides how to leave |

An asynchronous navigation initially returns NONE. Its final SHOW/LEAVE comes
from `ui_page_stop_complete` or `ui_page_retry_stop` and needs the same action
handling as `ui_page_handle`. Repeated root start returns NONE without rebuilding
resources. Navigation to the same page may update the stack without restarting it.

`ui_page_bind` remains the first initialization operation and accepts the legacy
uninitialized automatic runtime. Call it once on fresh storage. It cannot inspect
prior state safely and is not a checked reset: outside callbacks, misusing it on
a live runtime can still overwrite ownership. Calls from lifecycle callbacks are
rejected. Do not use it, memset or runtime copying to abandon a live owner.

For an initialized runtime, use `ui_page_runtime_bind`. It rejects callbacks and
every state that still owns resources. Success requires IDLE, owner NONE and
active NONE. Rejection leaves the runtime unchanged. Successful idle rebinding
preserves generation and clock, clears sidecars and diagnostics, and needs sidecar
installation again. A merely zeroed runtime has not completed first initialization.
To destroy a runtime and create a fresh lifetime, finish exit, stop producers and
drain their old messages first; otherwise restarting generation could alias old events.

Install `ui_page_set_lifecycles` only in IDLE without an owner. The sidecar table
must match the page count; invalid version/page/timeout rejects the whole update.
Both tables and their contexts must outlive every callback using them.

## Sidecars, states and recovery

Use `UI_PAGE_LIFECYCLE_VERSION`. A NULL table entry selects the legacy path.
All callbacks run synchronously on the UI owner and must return in bounded time.
Never wait for a task, semaphore or blocking queue in these callbacks.

| Callback | Contract |
| --- | --- |
| `prepare(context, generation)` | Replaces enter; true publishes ACTIVE, false stops and rolls back partial resources. NULL uses legacy enter |
| `request_stop(context, generation)` | Starts an idempotent stop without waiting. True accepts the request but still needs confirmation. False enters STOP_FAILED. NULL confirms immediately |
| `reclaim(context, generation)` | Runs only after confirmation; replaces exit. True releases everything, false retains ownership. NULL uses legacy exit |

An asynchronous request_stop requires `stop_timeout_ms` in the range 1 through
`UI_PAGE_STOP_TIMEOUT_MAX_MS`. Cleanup must handle partially successful prepare
and partially successful reclaim. Retry must not free already released handles.
If prepare never started a worker, the adapter still queues confirmation that
there is nothing to wait for; it cannot reenter stop_complete from request_stop.

| State | Ownership and input policy |
| --- | --- |
| IDLE | No owner; explicit start or checked rebind allowed |
| STARTING | Generation allocated; prepare not yet published; callback reentry rejected |
| ACTIVE | Page gets first refusal, then existing navigation rules apply |
| STOPPING | Keep old owner, active and committed stack; retain the first destination; reject later start/show/back/page input without merging or queuing |
| STOP_FAILED | Keep owner and destination; no next page; accept matching confirmation and explicit retry |

Normal transition is ACTIVE -> STOPPING -> IDLE -> ACTIVE(next). The intermediate
IDLE is handled inside the owner call. Neither reclaim/exit nor destination enter
runs before confirmation. Failed prepare stays unpublished and rolls back to
IDLE with INIT diagnostics; restart is explicit.

The owner must call `ui_page_poll(host, now_ms)` regularly, including idle input
periods. Timeout enters STOP_FAILED with STOP_TIMEOUT diagnostics. A completion
handled at the timeout boundary also checks timeout first. Matching completion
in STOP_FAILED records stop_confirmed but does not reclaim or navigate until
`ui_page_retry_stop`. Retry without confirmation resends the same generation;
retry after confirmation only retries remaining cleanup. Do not auto-retry on
every timer tick or clear ownership to recover from a timeout.

## Generations, delivery and diagnostics

Every entry allocates a new generation; zero is invalid. Retry and idle rebinding
do not reset it. Exhaustion at UINT32_MAX prevents further entry rather than
wrapping. Wrong-generation, duplicate, callback-time or ownerless completions
cannot advance the lifecycle and increment stale_confirmations. Page data messages
also carry generation; the owner checks `ui_page_generation_is_active`. STOPPING
and STOP_FAILED reject data even while active still identifies the old page.

Application queues provide the cross-task memory ordering. A completion means
all producers have stopped touching page objects, timers and context, not merely
received a stop command. Aggregate multiple workers before sending one completion.
Send copied generation values, never pointers into reclaimable page memory.

Use LIOT_NO_WAIT. Failed sends retain the pending generation and increment a
producer-owned counter; retry on a later worker-service tick without blocking,
spinning or overwriting the pending event. The retained event and retry state
belong to a service that outlives the page: successful posting may allow the UI
owner to reclaim immediately. Stop producers before deleting the queue.

Owner diagnostics include state, owner, active, generation, failure, stop_confirmed,
rejected_inputs, stale_confirmations, stop_request_failures, stop_timeouts and
reclaim_failures. Queue failures are counted separately by the producer. Transfer
counter snapshots through messages instead of reading producer memory concurrently.

## Adapter for the existing demo_ui_kit owner

The real integration points are `demo_ui_kit/demo_ui_kit_ui.c`: kit_apply,
kit_timer_cb, and initialization around ui_page_bind/ui_page_start. This example
is an integration recipe; that module has not been modified or tested on hardware.
It uses the actual queue signatures in
`components/kernel/lierda_api/liot_os/liot_os.h` and the caller's LIOT_SUCCESS
check. Keep a separate completion queue; the existing input queue carries one-byte keys.

Place these helpers after kit_shot_schedule is declared and before kit_apply:

```c
enum { KIT_STOP_QUEUE_DEPTH = 4, KIT_STOP_DRAIN_LIMIT = 4 };
static liot_queue_t g_kit_stop_queue;

static bool kit_stop_queue_init(void)
{
    return liot_rtos_queue_create(&g_kit_stop_queue, sizeof(uint32_t),
                                 KIT_STOP_QUEUE_DEPTH) == LIOT_SUCCESS;
}

static void kit_apply_nav_action(ui_nav_action_t action, uint32_t now_ms)
{
    if (action == UI_NAV_LEAVE)
    {
        action = ui_page_start_at(&g_kit_host, now_ms);
    }
    if (action == UI_NAV_SHOW)
    {
        g_kit_last_show_ms = now_ms;
        kit_shot_schedule(now_ms);
    }
}

static void kit_lifecycle_pump(uint32_t now_ms)
{
    uint32_t generation;
    unsigned int drained;

    kit_apply_nav_action(ui_page_poll(&g_kit_host, now_ms), now_ms);
    for (drained = 0u; drained < KIT_STOP_DRAIN_LIMIT; drained++)
    {
        if (liot_rtos_queue_wait(g_kit_stop_queue, (uint8 *)&generation,
                                sizeof(generation), LIOT_NO_WAIT) != LIOT_SUCCESS)
        {
            break;
        }
        kit_apply_nav_action(ui_page_stop_complete(&g_kit_host, generation,
                                                  now_ms), now_ms);
    }
}
```

Create the queue once with kit_stop_queue_init before starting pages. Check false
and roll back initialization; do not run an asynchronous page without a completion
channel. Pass its handle to the long-lived worker service before starting it.
After initial bind and before start, install the matching sidecar table and check
ui_page_set_lifecycles. Feed the initial start_at result to kit_apply_nav_action too.

In kit_apply, retain event/label logging and replace the SHOW/LEAVE branches with
`kit_apply_nav_action(action, now_ms)`. In kit_timer_cb, obtain now_ms and call
kit_lifecycle_pump even with no keys. Drain keys with a bounded budget as well.
Gate the existing drift/direct render/page-data branches on UI_PAGE_ACTIVE;
keep diagnostics and explicit recovery accessible during STOP_FAILED.

An explicit owner recovery command calls:

```c
kit_apply_nav_action(ui_page_retry_stop(&g_kit_host, now_ms), now_ms);
```

Do not invoke that command automatically every tick. Drop input buffered during
STOPPING or tag queued input with its arrival generation/state. The host rejects
events delivered while stopping; it cannot identify untagged old keys delivered
after a new generation has started.

The worker service owns the following retained state; stop_queue is set before
service startup and remains fixed. Call kit_worker_stopped only after all page
access has ceased, then call kit_worker_retry_completion on later service ticks
after a send failure. Never overwrite pending state with another generation.

```c
typedef struct {
    liot_queue_t stop_queue;
    uint32_t generation;
    uint32_t post_failures;
    bool pending;
} kit_worker_completion_t;

static bool kit_worker_retry_completion(kit_worker_completion_t *completion)
{
    if (!completion->pending)
    {
        return true;
    }
    if (liot_rtos_queue_release(completion->stop_queue,
                               sizeof(completion->generation),
                               (uint8 *)&completion->generation,
                               LIOT_NO_WAIT) != LIOT_SUCCESS)
    {
        completion->post_failures++;
        return false;
    }
    completion->pending = false;
    return true;
}

static bool kit_worker_stopped(kit_worker_completion_t *completion,
                               uint32_t generation)
{
    if ((generation == 0u) || completion->pending)
    {
        return false;
    }
    completion->generation = generation;
    completion->pending = true;
    return kit_worker_retry_completion(completion);
}
```

Duplicate stop requests for one generation must be idempotent in the worker's
actual stop protocol. This example implements completion delivery, not that
protocol. Retry cannot depend on the page task that has already stopped, and
completion state cannot be stored in the page context being reclaimed.

## Host evidence and limits

On 2026-11-26, existing host Makefiles passed 40 core tests and 35 page-flow tests,
with zero failures and zero ignored tests. Coverage includes timeout/late ack,
queue-full retention, partial prepare/reclaim failures, callback reentry, checked
bind rejection and generation-preserving idle rebind. The 1000-round-trip test
performs 3000 fake page entry/exit lifecycles and checks fake object/timer/task
baselines after every round.

From the repository root on Windows, prepend tools/msys64/usr/bin to PATH and
set TMP/TEMP/TMPDIR to a writable repository-local directory. HOST_GCC is the
existing host gcc.exe path with forward slashes:

```powershell
.\build.bat -C examples/L_CT4IT02_1698W/tests host-test MODULE=ui_core CC=$env:HOST_GCC
```

NOT RUN: firmware compilation/integration of the example adapter, actual RTOS
scheduling and concurrent memory visibility, actual task termination, heap/largest
free block/stack/LVGL metrics, 500 board transitions or two hours on hardware.
Fake resource accounting and controlled delivery prove state-machine branches,
not those hardware conditions.
