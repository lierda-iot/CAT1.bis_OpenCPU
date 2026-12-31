/**
 * @file app_owner.c
 * @brief Runtime single-owner arbitration - see app_owner.h for the contract.
 */
#include "app_owner.h"

#include <stddef.h>
#include <string.h>

#include "liot_log.h"
#include "liot_os.h"

static const char *const g_owner_kind_names[APP_OWNER_KIND_COUNT] = {
    "codec",
    "nvram-window",
    "panel",
};

static const char *g_owner_holders[APP_OWNER_KIND_COUNT];

static bool owner_kind_valid(app_owner_kind_t kind) {
  return (int)kind >= 0 && (int)kind < (int)APP_OWNER_KIND_COUNT;
}

const char *app_owner_holder(app_owner_kind_t kind) {
  const char *holder;

  if (!owner_kind_valid(kind)) return NULL;
  liot_rtos_enter_critical();
  holder = g_owner_holders[kind];
  liot_rtos_exit_critical();
  return holder;
}

bool app_owner_claim(app_owner_kind_t kind, const char *owner_id) {
  const char *holder;
  const char *name;
  bool claimed = false;
  bool reentered = false;

  if (!owner_kind_valid(kind) || owner_id == NULL) return false;

  name = g_owner_kind_names[kind];
  liot_rtos_enter_critical();
  holder = g_owner_holders[kind];
  if (holder == NULL) {
    g_owner_holders[kind] = owner_id;
    claimed = true;
  } else if (strcmp(holder, owner_id) == 0) {
    reentered = true; /* same app re-entering its page */
  }
  liot_rtos_exit_critical();
  (void)name;

  if (claimed) {
    liot_trace("[owner] %s claimed by %s", name, owner_id);
    return true;
  }
  if (reentered) return true;

  /* Declining to open a page is the designed outcome: two owners of one codec or
   * one NVRAM window each destroy the other's state. */
  liot_trace("[owner] %s busy by %s, %s denied", name, holder, owner_id);
  return false;
}

void app_owner_release(app_owner_kind_t kind, const char *owner_id) {
  bool released = false;

  if (!owner_kind_valid(kind) || owner_id == NULL) return;

  liot_rtos_enter_critical();
  if (g_owner_holders[kind] != NULL &&
      strcmp(g_owner_holders[kind], owner_id) == 0) {
    g_owner_holders[kind] = NULL;
    released = true;
  }
  liot_rtos_exit_critical();

  if (released) {
    liot_trace("[owner] %s released by %s", g_owner_kind_names[kind], owner_id);
  }
}

void app_owner_release_all(const char *owner_id) {
  int kind;

  if (owner_id == NULL) return;
  for (kind = 0; kind < (int)APP_OWNER_KIND_COUNT; ++kind) {
    app_owner_release((app_owner_kind_t)kind, owner_id);
  }
}
