/**
 * @file app_owner.h
 * @brief Runtime single-owner arbitration for the hardware an app borrows.
 *
 * An app build may enable any combination of apps, so the build no longer
 * refuses a pair that would fight over a resource. Instead, the resource is
 * claimed at the moment an app actually needs it:
 *
 *   CODEC         the one ES8375 audio path (audio pages)
 *   NVRAM_WINDOW  the 512 B reserved NVRAM window at 0..512 (NVRAM demos)
 *   PANEL         a page that wants the panel to itself (bench/headless paths)
 *
 * A refused claim is a normal answer, not a crash: the app logs it and declines
 * to enter the page. The driver stays the only hardware owner - this file only
 * decides which app may talk to it.
 *
 * Claim/release may be called by a page task or a service worker. The
 * implementation protects the short holder update; callers still must not hold
 * this resource while they perform blocking I/O.
 */
#ifndef APP_OWNER_H
#define APP_OWNER_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
  APP_OWNER_CODEC = 0,
  APP_OWNER_NVRAM_WINDOW,
  APP_OWNER_PANEL,
  APP_OWNER_KIND_COUNT
} app_owner_kind_t;

/**
 * @brief Claim @p kind for @p owner_id.
 *
 * Re-claiming a resource the same owner already holds succeeds (an app may enter
 * its page twice). The first caller wins; a later caller is refused and the log
 * names the holder.
 */
bool app_owner_claim(app_owner_kind_t kind, const char *owner_id);

/** @brief Release @p kind if @p owner_id holds it; a foreign release is ignored. */
void app_owner_release(app_owner_kind_t kind, const char *owner_id);

/** @brief Release every resource still held by @p owner_id. */
void app_owner_release_all(const char *owner_id);

/** @brief The current holder of @p kind, or NULL when it is free. */
const char *app_owner_holder(app_owner_kind_t kind);

#ifdef __cplusplus
}
#endif

#endif /* APP_OWNER_H */
