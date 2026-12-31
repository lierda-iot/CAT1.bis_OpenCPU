/*
 * @file ui_scrshot_emit.h
 * @brief One place that turns a captured frame into SHOT lines, off the caller's thread.
 *
 * Both capture owners need the same three things and nothing else: emit the frame the
 * encoder holds, release it, and never let the emitter block the thread that asked. The
 * app handler (app/src/app_scrshot_at.c) and the demo bench handler (ui/ui_control_at.c) each
 * grew their own copy of the task, the busy flag and the handle bookkeeping - the same
 * thirty lines twice - before this file existed.
 */
#ifndef UI_SCRESHOT_EMIT_H
#define UI_SCRESHOT_EMIT_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Emit the frame the encoder is holding, on a one-shot thread.
 *
 * The caller must have finished a capture (the frame is held, not released). On success
 * the frame is released by the emitter; on failure the caller keeps ownership and should
 * release it.
 *
 * @param scale 1 or 2, the resolution divisor handed to ui_scrshot_emit().
 * @return true when the emitter was started, false when one is still running or the task
 *         could not be created.
 */
bool ui_scrshot_emit_async(int scale);

/**
 * @brief Whether a frame is still going out.
 *
 * A capture that is refused because this is true is the intended behaviour: two frames
 * interleaved into one log would decode as one garbled picture.
 */
bool ui_scrshot_emit_busy(void);

#ifdef __cplusplus
}
#endif

#endif /* UI_SCRESHOT_EMIT_H */
