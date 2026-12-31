#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate a new demo page skeleton and all the wiring a gate expects.

A "new page" is not one directory: the wiring checker looks for ten links
(source, core seam, Makefile mount, every .o, -I, -D, config default, host test
registration, test/ trio, autotest reference), and the capability table must
mention the new demo directory or its own gate goes red.  Remembering all of
those is the part agents get wrong; this tool writes them once, refuses to
overwrite, and re-runs the checker.

Kinds: `--kind demo` (demo/src/demo_<slug>) and `--kind app`
(app/src/app_<slug>, app menu row + app_features.h + app-mode Makefile lists).

Usage:
    python .agents/tools/product/new_page.py --name mypage --title "My page"
    python .agents/tools/product/new_page.py --name mypage --dry-run
    python .agents/tools/product/new_page.py --name mypage --root <repo>

Exit codes: 0 written and verified (or dry run printed), 1 refused/invalid,
2 usage or environment problem.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROJECT = "L_CT4IT02_1698W"
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{1,23}$")
ABBREV_RE = re.compile(r"(?:scrshot|scrsht|shot|ui_scrshot)$")
RESERVED = {"lcd", "ui_kit", "sleep", "kv", "fota", "button", "battery",
            "gnss", "sc7a20h", "atcmd", "extflash", "audio_es8375", "audio_meter"}


class PageError(ValueError):
    pass


def validate_name(slug):
    if not SLUG_RE.fullmatch(slug):
        raise PageError("名字只能是小写字母、数字、下划线，2..24 个字符：%r" % slug)
    if slug in RESERVED:
        raise PageError("名字已被现有能力占用：%r" % slug)
    if ABBREV_RE.search(slug):
        raise PageError("名字含未展开的缩写（scrshot/shot）；请写清楚用途：%r" % slug)


def _replace_once(text, old, new, where):
    count = text.count(old)
    if count != 1:
        raise PageError("%s: expected one anchor, found %d: %r" % (where, count, old[:60]))
    return text.replace(old, new)


def _line_edit(text, predicate, new_line, where, after=True):
    """Insert one line next to a uniquely matching line."""
    lines = text.splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines) if predicate(line)]
    if len(hits) != 1:
        raise PageError("%s: expected one matching line, found %d" % (where, len(hits)))
    index = hits[0] + (1 if after else 0)
    lines.insert(index, new_line if new_line.endswith("\n") else new_line + "\n")
    return "".join(lines)


def _source_files(slug, upper, title):
    test_names = ["test_<slug>_init_is_zero", "test_<slug>_tick_increments"]
    names = [name.replace("<slug>", slug) for name in test_names]
    core_h = """/* demo_%(slug)s_core.h - pure logic for the generated page (host-testable). */
#ifndef DEMO_%(slugup)s_CORE_H
#define DEMO_%(slugup)s_CORE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint32_t count;
} demo_%(slug)s_state_t;

void demo_%(slug)s_init(demo_%(slug)s_state_t *state);
uint32_t demo_%(slug)s_tick(demo_%(slug)s_state_t *state);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_%(slugup)s_CORE_H */
""" % {"slug": slug, "slugup": slug.upper()}

    core_c = """/* demo_%(slug)s_core.c - no liot_*, no lv_*: the host test links this alone. */
#include "demo_%(slug)s_core.h"

#include <stddef.h>

void demo_%(slug)s_init(demo_%(slug)s_state_t *state)
{
    if (state != NULL) {
        state->count = 0u;
    }
}

uint32_t demo_%(slug)s_tick(demo_%(slug)s_state_t *state)
{
    if (state == NULL) {
        return 0u;
    }
    state->count += 1u;
    return state->count;
}
""" % {"slug": slug}

    page = """/* demo_%(slug)s.c - generated skeleton: one page, one counter. */
#include "demo_%(slug)s_core.h"

#include <stddef.h>
#include <stdint.h>

#include "liot_log.h"
#include "liot_os.h"
#include "lvgl.h"
#include "ui_widgets.h"

#define DEMO_%(slugup)s_LOG_PREFIX   "[demo-%(slug)s]"
#define DEMO_%(slugup)s_TASK_SLEEP_MS (10u)
#define DEMO_%(slugup)s_TICK_MS       (1000u)

static lv_obj_t *g_metric;
static demo_%(slug)s_state_t g_state;
static uint32_t g_last_tick;

static void demo_%(slug)s_refresh(void)
{
    if (g_metric != 0) {
        lv_label_set_text_fmt(g_metric, "%%u", (unsigned)demo_%(slug)s_tick(&g_state));
    }
}

void liot_%(slug)s_demo_thread(void *argv)
{
    (void)argv;

    liot_rtos_task_sleep_ms(200u);
    if (ui_panel_begin(DEMO_%(slugup)s_LOG_PREFIX) != 0) {
        liot_trace("%%s panel init failed\\n", DEMO_%(slugup)s_LOG_PREFIX);
        return;
    }
    lv_obj_t *screen = ui_screen_begin();
    if (screen == 0) {
        liot_trace("%%s no active screen\\n", DEMO_%(slugup)s_LOG_PREFIX);
        return;
    }
    (void)ui_title(screen, "%(title)s");
    g_metric = ui_metric(screen, "0");
    (void)ui_hint(screen, "generated page");
    demo_%(slug)s_init(&g_state);
    g_last_tick = liot_rtos_get_system_tick();

    liot_trace("%%s ready state=%%u\\n", DEMO_%(slugup)s_LOG_PREFIX, (unsigned)g_state.count);
    for (;;) {
        lv_task_handler();
        liot_rtos_task_sleep_ms(DEMO_%(slugup)s_TASK_SLEEP_MS);
        uint32_t now = liot_rtos_get_system_tick();
        if ((now - g_last_tick) >= DEMO_%(slugup)s_TICK_MS) {
            g_last_tick = now;
            demo_%(slug)s_refresh();
        }
    }
}
""" % {"slug": slug, "slugup": slug.upper(), "title": title.replace('"', '\\"')}

    test_src = """/* Host tests for demo_%(slug)s_core.h (Unity). */
#include "unity.h"
#include "demo_%(slug)s_core.h"

void setUp(void) {}
void tearDown(void) {}

static void %(n0)s(void)
{
    demo_%(slug)s_state_t state;
    state.count = 7u;
    demo_%(slug)s_init(&state);
    TEST_ASSERT_EQUAL_UINT32(0u, state.count);
}

static void %(n1)s(void)
{
    demo_%(slug)s_state_t state;
    demo_%(slug)s_init(&state);
    TEST_ASSERT_EQUAL_UINT32(1u, demo_%(slug)s_tick(&state));
    TEST_ASSERT_EQUAL_UINT32(2u, demo_%(slug)s_tick(&state));
    TEST_ASSERT_EQUAL_UINT32(2u, state.count);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(%(n0)s);
    RUN_TEST(%(n1)s);
    return UNITY_END();
}
""" % {"slug": slug, "n0": names[0], "n1": names[1]}

    test_mk = """SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_%(slug)s_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_%(slug)s_core.c
CORE_SRC := $(SEAM_DIR)/demo_%(slug)s_core.c
CORE_HDR := $(SEAM_DIR)/demo_%(slug)s_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \\
	echo "$$out"; \\
	printf '%%s' "$$out" | grep -q '%(n0)s.*PASS' && \\
		printf '%%s' "$$out" | grep -q 'OK' || \\
		{ echo "SMOKE FAIL: %(n0)s" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%%s\\n' \\
		"%(n0)s" \\
		"%(n1)s"
""" % {"slug": slug, "n0": names[0], "n1": names[1]}

    test_readme = """# demo_%(slug)s host tests

Pure logic tests for `demo_%(slug)s_core.h`. Build and run from the repository
root:

```bat
.\\build.bat -C examples\\%(project)s\\demo\\src\\demo_%(slug)s\\test test
```

`list-tests` prints the names the gate parses; `smoke-test` runs one
representative case. The page itself is **NOT RUN** on a board and has no
simulator registration yet.
""" % {"slug": slug, "project": PROJECT}

    doc = """# demo_%(slug)s

%(title)s — generated page skeleton.

- Entry: `liot_%(slug)s_demo_thread` (started from `0demo_main.c` when
  `HWDEMO_%(slugup)s_EN=y`).
- Logic: `demo_%(slug)s_core.c` (host-only, no liot/lvgl symbols).
- Wiring: config switch, Makefile mount, tests/Makefile MODULE_MAP, L0 case and
  the capability row were written by `.agents/tools/product/new_page.py`.

Status: host tests are defined; **Device tests: NOT RUN** and simulator
registration is still a manual follow-up.
""" % {"slug": slug, "slugup": slug.upper(), "title": title}

    return {
        ("demo_%s_core.h" % slug): core_h, ("demo_%s_core.c" % slug): core_c,
        ("demo_%s.c" % slug): page,
        ("test/test_demo_%s_core.c" % slug): test_src,
        "test/Makefile": test_mk, "test/README.md": test_readme,
        ("docs/demo_%s.md" % slug): doc,
    }


def _app_files(slug, upper, title):
    names = ["test_%s_init_is_zero" % slug, "test_%s_tick_increments" % slug]
    core_h = """/* %(slug)s_core.h - pure logic for the generated app page. */
#ifndef %(slugup)s_CORE_H
#define %(slugup)s_CORE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint32_t count;
} %(slug)s_state_t;

void %(slug)s_init(%(slug)s_state_t *state);
uint32_t %(slug)s_tick(%(slug)s_state_t *state);

#ifdef __cplusplus
}
#endif

#endif /* %(slugup)s_CORE_H */
""" % {"slug": slug, "slugup": slug.upper()}

    core_c = """/* %(slug)s_core.c - no liot_*, no lv_*: the host test links this alone. */
#include "%(slug)s_core.h"

#include <stddef.h>

void %(slug)s_init(%(slug)s_state_t *state)
{
    if (state != NULL) {
        state->count = 0u;
    }
}

uint32_t %(slug)s_tick(%(slug)s_state_t *state)
{
    if (state == NULL) {
        return 0u;
    }
    state->count += 1u;
    return state->count;
}
""" % {"slug": slug}

    ui_h = """/* %(slug)s_ui.h - the generated app page entry. */
#ifndef %(slugup)s_UI_H
#define %(slugup)s_UI_H

#ifdef __cplusplus
extern "C" {
#endif

void %(slug)s_page_enter_async(void);

#ifdef __cplusplus
}
#endif

#endif /* %(slugup)s_UI_H */
""" % {"slug": slug, "slugup": slug.upper()}

    ui_c = """/* %(slug)s_ui.c - generated app page: one label, no hardware services. */
#include "%(slug)s_ui.h"

#include <stdint.h>

#include "liot_log.h"
#include "lvgl.h"
#include "ui_widgets.h"

#include "%(slug)s_core.h"

#define %(slugup)s_LOG_PREFIX "[%(slug)s]"

static lv_obj_t *g_screen;
static lv_obj_t *g_metric;
static %(slug)s_state_t g_state;
void %(slug)s_page_enter_async(void)
{
    if (g_screen == NULL || !lv_obj_is_valid(g_screen)) {
        g_screen = ui_screen_new();
        if (g_screen == NULL) {
            liot_trace("%%s no screen\\n", %(slugup)s_LOG_PREFIX);
            return;
        }
        (void)ui_title(g_screen, "%(title)s");
        g_metric = ui_metric(g_screen, "0");
        (void)ui_hint(g_screen, "generated page");
        %(slug)s_init(&g_state);
    }
    if (lv_scr_act() != g_screen) {
        lv_scr_load_anim(g_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, true);
    }
    if (g_metric != NULL) {
        lv_label_set_text_fmt(g_metric, "%%u", (unsigned)g_state.count);
    }
}
""" % {"slug": slug, "slugup": slug.upper(), "title": title.replace('"', '\\"')}

    desc_h = """/* %(slug)s.h - public row of the generated app (the menu knows only this). */
#ifndef APP_%(slugup)s_H
#define APP_%(slugup)s_H

#include "app_menu.h"

const app_desc_t *app_%(slug)s_desc(void);

#endif /* APP_%(slugup)s_H */
""" % {"slug": slug, "slugup": slug.upper()}

    desc_c = """/* %(slug)s.c - the generated app's row in the app table. */
#include "app_%(slug)s.h"

#include "%(slug)s_ui.h"

static const app_desc_t g_app_%(slug)s_desc = {
    "%(slug)s", "%(title)s", LV_SYMBOL_LIST, 0x2C7A7B,
    NULL, %(slug)s_page_enter_async, NULL, false, NULL,
};

const app_desc_t *app_%(slug)s_desc(void) { return &g_app_%(slug)s_desc; }
""" % {"slug": slug, "title": title.replace('"', '\\"')}

    test_src = """/* Host tests for %(slug)s_core.h (Unity). */
#include "unity.h"
#include "%(slug)s_core.h"

void setUp(void) {}
void tearDown(void) {}

static void %(n0)s(void)
{
    %(slug)s_state_t state;
    state.count = 7u;
    %(slug)s_init(&state);
    TEST_ASSERT_EQUAL_UINT32(0u, state.count);
}

static void %(n1)s(void)
{
    %(slug)s_state_t state;
    %(slug)s_init(&state);
    TEST_ASSERT_EQUAL_UINT32(1u, %(slug)s_tick(&state));
    TEST_ASSERT_EQUAL_UINT32(2u, %(slug)s_tick(&state));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(%(n0)s);
    RUN_TEST(%(n1)s);
    return UNITY_END();
}
""" % {"slug": slug, "n0": names[0], "n1": names[1]}

    test_mk = """SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/%(slug)s_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_%(slug)s_core.c
CORE_SRC := $(SEAM_DIR)/%(slug)s_core.c
CORE_HDR := $(SEAM_DIR)/%(slug)s_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \\
	echo "$$out"; \\
	printf '%%s' "$$out" | grep -q '%(n0)s.*PASS' && \\
		printf '%%s' "$$out" | grep -q 'OK' || \\
		{ echo "SMOKE FAIL: %(n0)s" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%%s\\n' \\
		"%(n0)s" \\
		"%(n1)s"
""" % {"slug": slug, "n0": names[0], "n1": names[1]}

    test_readme = """# app_%(slug)s host tests

Pure logic tests for `%(slug)s_core.h`:

```bat
.\\build.bat -C examples\\%(project)s\\app\\src\\app_%(slug)s\\test test
```

Device tests and simulator registration are still **NOT RUN**.
""" % {"slug": slug, "project": PROJECT}

    doc = """# app_%(slug)s

%(title)s — generated app page skeleton.

- Entry: `%(slug)s_page_enter_async()`, wired into the app menu by
  `app_%(slug)s_desc()` under `APP_%(slugup)s_EN`.
- Logic: `%(slug)s_core.c` (host-only, no liot/lvgl symbols).
- Wiring: config, app_features.h, app_menu.c, Makefile, tests/Makefile, the L0
  case and the capability row were written by `.agents/tools/product/new_page.py`.

Status: **Device tests: NOT RUN**; simulator registration is still a manual
follow-up.
""" % {"slug": slug, "slugup": slug.upper(), "title": title}

    return {
        ("app_%s.h" % slug): desc_h, ("app_%s.c" % slug): desc_c,
        ("%s_core.h" % slug): core_h, ("%s_core.c" % slug): core_c,
        ("%s_ui.h" % slug): ui_h, ("%s_ui.c" % slug): ui_c,
        ("test/test_%s_core.c" % slug): test_src,
        "test/Makefile": test_mk, "test/README.md": test_readme,
        ("docs/%s.md" % slug): doc,
    }


def page_l0_case(slug, upper):
    func = '''def case_demo_%(slug)s_switch_and_mount(ctx):
    """Generated page: the six-way mount check (EN, mount, filter, sleep, test, dispatch)."""
    cid = "l0_demo_%(slug)s_switch_and_mount"
    checks = _page_mount_checks(
        ctx, cid, "HWDEMO_%(slugup)s_EN", "demo_%(slug)s",
        ["demo_%(slug)s_core.o", "demo_%(slug)s.o"],
        "%(slug)s:demo_%(slug)s")
    if all(checks):
        return PASS, "EN=n, mount, shared filter, sleep guard, host test, dispatch"
    return FAIL, "see the failed record(s) above"

''' % {"slug": slug, "slugup": slug.upper()}
    return func


def _add_switch_to_filter(text, needle, switch, label):
    """Add a switch to the uniquely identified Makefile filter."""
    lines = text.splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines)
            if line.startswith("ifneq ($(strip $(filter y,%s" % needle)
            or line.startswith("ifneq ($(filter y,%s" % needle)
            or line.startswith("ifeq ($(strip $(filter y,%s" % needle)]
    if len(hits) != 1:
        raise PageError("Makefile: %s line not unique (%d)" % (label, len(hits)))
    line = lines[hits[0]]
    ref = "$(%s)" % switch
    if ref in line:
        raise PageError("Makefile: switch already listed in %s" % label)
    tail = ")),)" if line.startswith(("ifneq ($(strip", "ifeq ($(strip")) else "),)"
    content = line.rstrip()
    if not content.endswith(tail):
        raise PageError("Makefile: unexpected %s filter ending" % label)
    at = len(content) - len(tail)
    lines[hits[0]] = line[:at] + " " + ref + line[at:]
    return "".join(lines)


def _add_combo_switch(text, switch, scope):
    """Register the switch and its sleep conflict in their named tables."""
    for name, opening, closing, entry in (
            ("SWITCHES", "{", "}", f'"{switch}": ("n", "{scope}")'),
            ("SLEEP_EXCLUSIVE", "[", "]", f'"{switch}"')):
        pattern = (rf"^{name} = {re.escape(opening)}\n"
                   rf"((?:[ \t]+[^\n]*\n|\n)*){re.escape(closing)}$")
        matches = list(re.finditer(pattern, text, re.M))
        if len(matches) != 1:
            raise PageError(f"check_app_combo.py: {name} table not unique")
        match = matches[0]
        body = match[1]
        if re.search(rf"\b{switch}\b", body) or not body.rstrip().endswith(","):
            raise PageError(f"check_app_combo.py: invalid {name} insertion for {switch}")
        at = match.end(1)
        text = text[:at] + f"    {entry},\n" + text[at:]
    return text


def _add_app_macro_term(text, name, op, switch):
    """Extend the declared macro even if more app terms were added before us."""
    matches = list(re.finditer(rf"^#define {name}[ \t]+((?:[^\n]*\\\n)*[^\n]+)",
                               text, re.M))
    if len(matches) != 1:
        raise PageError(f"{name}: macro not unique")
    match = matches[0]
    body = match[1]
    term = r"APP_[A-Z0-9_]+"
    operator = re.escape(op)
    expression = body.replace("\\\n", "")
    if (not re.fullmatch(rf"\s*\(\s*{term}(?:\s*{operator}\s*{term})+\s*\)\s*",
                         expression)
            or re.search(rf"\b{switch}\b", expression)):
        raise PageError(f"{name}: invalid app expression or duplicate {switch}")
    # Keep the existing trailing terms stable for source contracts and tools.
    anchor = f"APP_LOCATION_EN {op}"
    new_body = _replace_once(body, anchor, f"{anchor} {switch} {op}", name)
    return text[:match.start(1)] + new_body + text[match.end(1):]


def plan_edits(root, slug, title, upper):
    """Read and validate every edit before writing anything; return dict of path->text."""
    root = Path(root)
    project = root / "examples" / PROJECT
    demo_dir = project / "demo" / "src" / ("demo_%s" % slug)
    if demo_dir.exists():
        raise PageError("目录已存在，不覆盖：%s" % demo_dir.relative_to(root))
    edits = {}

    def read(rel):
        return (root / rel).read_text(encoding="utf-8")

    # config
    rel = "examples/%s/config" % PROJECT
    text = read(rel)
    if re.search(r"^HWDEMO_%s_EN\s*\?=" % upper, text, re.M):
        raise PageError("config 已经声明 HWDEMO_%s_EN" % upper)
    text = _line_edit(text, lambda l: l.startswith("HWDEMO_KV_EN"),
                      "HWDEMO_%s_EN" % upper + " " * max(1, 31 - len("HWDEMO_%s_EN" % upper))
                      + "?= n", rel, after=True)
    edits[rel] = text

    # Makefile block + shared UI filter + sleep guard
    rel = "examples/%s/Makefile" % PROJECT
    text = read(rel)
    block = """# Generated page (.agents/tools/product/new_page.py). Off by default; owns the panel.
ifeq ($(HWDEMO_%(slugup)s_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_%(slug)s/demo_%(slug)s_core.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_%(slug)s/demo_%(slug)s.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_%(slug)s
CFLAGS_DEFS += -DHWDEMO_%(slugup)s_EN
endif

""" % {"slug": slug, "slugup": slug.upper()}
    anchor = "# Shared UI primitives (ui: ui_tokens.h + ui_widgets.c)."
    if text.count(anchor) != 1:
        raise PageError("Makefile: shared UI anchor not unique")
    text = text.replace(anchor, block + anchor, 1)
    # shared UI filter + sleep guard list lines
    switch = "HWDEMO_%s_EN" % upper
    text = _add_switch_to_filter(text, "$(HWDEMO_AUDIO_METER_EN)",
                                 switch, "shared UI filter")
    text = _add_switch_to_filter(text, "$(HWDEMO_AUDIO_ES8375_EN)", switch, "sleep guard")
    edits[rel] = text

    # 0demo_main.c: prototype and task
    rel = "examples/%s/demo/src/0demo_main.c" % PROJECT
    text = read(rel)
    proto_anchor = "#ifdef HWDEMO_FOTA_EN\nvoid liot_fota_demo_thread(void *argv);\n#endif\n"
    proto = proto_anchor + "#ifdef HWDEMO_%s_EN\nvoid liot_%s_demo_thread(void *argv);\n#endif\n" % (upper, slug)
    text = _replace_once(text, proto_anchor, proto, rel)
    task_anchor = '#ifdef HWDEMO_KV_EN\n    demo_start_task("kv",'
    task = ('#ifdef HWDEMO_%s_EN\n'
            '    demo_start_task("%s", "liot_%s_demo", 16 * 1024, liot_%s_demo_thread);\n'
            '#endif\n\n' % (upper, slug, slug, slug)) + task_anchor
    text = _replace_once(text, task_anchor, task, rel)
    edits[rel] = text

    # tests/Makefile: after the last MODULE_MAP += line
    rel = "examples/%s/tests/Makefile" % PROJECT
    text = read(rel)
    lines = text.splitlines(keepends=True)
    hits = [i for i, l in enumerate(lines) if l.startswith("MODULE_MAP +=")]
    if not hits:
        raise PageError("tests/Makefile: no MODULE_MAP += line")
    line = "MODULE_MAP += %s:demo/src/demo_%s/test\n" % (slug, slug)
    lines.insert(hits[-1] + 1, line)
    edits[rel] = "".join(lines)

    # L0 case in pages.py
    rel = "examples/%s/tests/autotest/l0/pages.py" % PROJECT
    text = read(rel)
    if ("case_demo_%s_switch_and_mount" % slug) in text:
        raise PageError("L0 case already present")
    marker = "\nCASES = [\n"
    if text.count(marker) != 1:
        raise PageError("pages.py: CASES anchor not unique")
    text = text.replace(marker, "\n" + page_l0_case(slug, upper) + "\nCASES = [\n", 1)
    end = text.rfind("\n]")
    if end < 0:
        raise PageError("pages.py: CASES closing bracket not found")
    case_line = '    Case("l0_demo_%s_switch_and_mount", "L0", case_demo_%s_switch_and_mount),\n' % (slug, slug)
    text = text[:end] + case_line + text[end:]
    edits[rel] = text

    # check_app_combo.py mirrors the Makefile sleep guard and the switch table
    rel = ".agents/tools/build/check_app_combo.py"
    edits[rel] = _add_combo_switch(read(rel), switch, "both")

    # capability row (template, counts as a provisional "单页")
    rel = "docs/product/capabilities.md"
    text = read(rel)
    if ("demo_%s" % slug) in text:
        raise PageError("能力表已经提到 demo_%s" % slug)
    row = ("| %s（生成的演示页） | `HWDEMO_%s_EN` | n | `demo_%s` · "
           "[doc](../../examples/%s/demo/src/demo_%s/docs/demo_%s.md) | 睡眠；独占面板 | "
           "`l0_demo_%s_switch_and_mount`、`MODULE=%s` 宿主 2 例；模拟器 NOT RUN；真机 NOT RUN | 单页 |\n"
           % (title.replace("|", "\\|"), upper, slug, PROJECT, slug, slug,
              slug, slug,))
    anchor = "\n## 3. 声音"
    if text.count(anchor) != 1:
        raise PageError("capabilities.md: section 3 anchor not unique")
    text = text.replace(anchor, "\n" + row + anchor, 1)
    edits[rel] = text

    # new files
    for name, content in _source_files(slug, upper, title).items():
        edits[str(demo_dir.joinpath(*name.split("/")).relative_to(root)).replace("\\", "/")] = content
    return edits


def plan_app_edits(root, slug, title, upper):
    """Plan the app-page variant: menu row, feature header, Makefile, combo table, L0, capability."""
    root = Path(root)
    project = root / "examples" / PROJECT
    app_dir = project / "app" / "src" / ("app_%s" % slug)
    if app_dir.exists():
        raise PageError("目录已存在，不覆盖：%s" % app_dir.relative_to(root))
    switch = "APP_%s_EN" % upper
    edits = {}

    def read(rel):
        return (root / rel).read_text(encoding="utf-8")

    # config
    rel = "examples/%s/config" % PROJECT
    text = read(rel)
    if re.search(r"^%s\s*\?=" % switch, text, re.M):
        raise PageError("config 已经声明 %s" % switch)
    text = _line_edit(text, lambda l: l.startswith("APP_QUIZ_EN"),
                      "%s ?= n" % switch, rel, after=True)
    edits[rel] = text

    # app_features.h
    rel = "examples/%s/app/inc/app_features.h" % PROJECT
    text = read(rel)
    anchor = "#ifndef APP_SETTINGS_EN\n#define APP_SETTINGS_EN 0\n#endif\n"
    if text.count(anchor) != 1:
        raise PageError("app_features.h: APP_SETTINGS anchor not unique")
    text = text.replace(anchor, anchor + "#ifndef %s\n#define %s 0\n#endif\n" % (switch, switch), 1)
    edits[rel] = _add_app_macro_term(text, "APP_ENABLED_COUNT", "+", switch)

    # app_menu.c: include, HAS_ANY expression, descriptor row
    rel = "examples/%s/app/src/common/app_menu.c" % PROJECT
    text = read(rel)
    inc_anchor = '#if APP_EXPLORE_EN\n#include "app_explore/app_explore.h"\n#endif\n'
    if text.count(inc_anchor) != 1:
        raise PageError("app_menu.c: include anchor not unique")
    text = text.replace(inc_anchor, inc_anchor +
                        '#if %s\n#include "app_%s/app_%s.h"\n#endif\n' % (switch, slug, slug), 1)
    text = _add_app_macro_term(text, "APP_MENU_HAS_ANY", "||", switch)
    row_anchor = "#if APP_EXPLORE_EN\n    app_explore_desc,\n#endif\n"
    if text.count(row_anchor) != 1:
        raise PageError("app_menu.c: descriptor row anchor not unique")
    text = text.replace(row_anchor, row_anchor +
                        "#if %s\n    app_%s_desc,\n#endif\n" % (switch, slug), 1)
    edits[rel] = text

    # Makefile
    rel = "examples/%s/Makefile" % PROJECT
    text = read(rel)
    def_line = "CFLAGS_DEFS += -DAPP_TETRIS_EN=$(if $(filter y,$(APP_TETRIS_EN)),1,0)\n"
    if text.count(def_line) != 1:
        raise PageError("Makefile: APP define anchor not unique")
    text = text.replace(def_line, def_line +
                        "CFLAGS_DEFS += -D%s=$(if $(filter y,$(%s)),1,0)\n" % (switch, switch), 1)
    map_anchor = "\n_APP_MAP_UNMAPPED := $(strip $(foreach s,"
    text = _replace_once(text, map_anchor, map_anchor + switch + " ", rel)
    for needle, label in (("$(APP_WATCHFACE_EN)", "app runnable guard"),
                          ("$(HWDEMO_AUDIO_ES8375_EN)", "sleep guard"),
                          ("$(APP_POMODORO_EN)", "app shared UI filter")):
        text = _add_switch_to_filter(text, needle, switch, label)
    block = """# Generated app page (.agents/tools/product/new_page.py). Off by default; owns the panel.
ifeq ($(%(sw)s), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_%(slug)s/%(slug)s_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_%(slug)s/%(slug)s_ui.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_%(slug)s/app_%(slug)s.o
CFLAGS_INC += -I $(APP_DIR)/src/app_%(slug)s
CFLAGS_DEFS += -D%(sw)s
endif

""" % {"slug": slug, "sw": switch}
    block_anchor = "# Board map home surface (app/src/common/board_map)"
    if text.count(block_anchor) != 1:
        raise PageError("Makefile: app mount anchor not unique")
    text = text.replace(block_anchor, block + block_anchor, 1)
    edits[rel] = text

    # check_app_combo.py
    rel = ".agents/tools/build/check_app_combo.py"
    edits[rel] = _add_combo_switch(read(rel), switch, "app")

    # tests/Makefile
    rel = "examples/%s/tests/Makefile" % PROJECT
    text = read(rel)
    lines = text.splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines) if line.startswith("MODULE_MAP +=")]
    if not hits:
        raise PageError("tests/Makefile: no MODULE_MAP += line")
    lines.insert(hits[-1] + 1, "MODULE_MAP += %s:app/src/app_%s/test\n" % (slug, slug))
    edits[rel] = "".join(lines)

    # L0 case in pages.py
    rel = "examples/%s/tests/autotest/l0/pages.py" % PROJECT
    text = read(rel)
    if ("case_app_%s_switch_and_mount" % slug) in text:
        raise PageError("L0 case already present")
    func = '''def case_app_%(slug)s_switch_and_mount(ctx):
    """Generated app page: the mount check across config, Makefile, menu and tests."""
    cid = "l0_app_%(slug)s_switch_and_mount"
    checks = _page_mount_checks(
        ctx, cid, "%(sw)s", "app_%(slug)s",
        ["%(slug)s_core.o", "%(slug)s_ui.o", "app_%(slug)s.o"],
        "%(slug)s:app_%(slug)s")
    if all(checks):
        return PASS, "EN=n, mount, shared filter, sleep guard, host test, app table"
    return FAIL, "see the failed record(s) above"

''' % {"slug": slug, "sw": switch}
    marker = "\nCASES = [\n"
    if text.count(marker) != 1:
        raise PageError("pages.py: CASES anchor not unique")
    text = text.replace(marker, "\n" + func + "\nCASES = [\n", 1)
    end = text.rfind("\n]")
    if end < 0:
        raise PageError("pages.py: CASES closing bracket not found")
    case_line = '    Case("l0_app_%s_switch_and_mount", "L0", case_app_%s_switch_and_mount),\n' % (slug, slug)
    text = text[:end] + case_line + text[end:]
    edits[rel] = text

    # capability row under app mode section
    rel = "docs/product/capabilities.md"
    text = read(rel)
    if ("app_%s" % slug) in text:
        raise PageError("能力表已经提到 app_%s" % slug)
    row = ("| %s（生成的应用页） | `%s` | n | `app_%s` · "
           "[doc](../../examples/%s/app/src/app_%s/docs/%s.md) | 睡眠；独占面板 | "
           "`l0_app_%s_switch_and_mount`、`MODULE=%s` 宿主 2 例；模拟器 NOT RUN；真机 NOT RUN | 单页 |\n"
           % (title.replace("|", "\\|"), switch, slug, PROJECT, slug, slug, slug, slug))
    anchor = "\n## 9. 做不到"
    if text.count(anchor) != 1:
        raise PageError("capabilities.md: section 9 anchor not unique")
    text = text.replace(anchor, "\n" + row + anchor, 1)
    edits[rel] = text

    for name, content in _app_files(slug, upper, title).items():
        edits[str(app_dir.joinpath(*name.split("/")).relative_to(root)).replace("\\", "/")] = content
    return edits


def generate(root, slug, title="", write=True, verify=True, kind="demo"):
    root = Path(root)
    slug = slug.strip()
    validate_name(slug)
    upper = slug.upper()
    title = title.strip() or slug.replace("_", " ").title()
    if kind == "app":
        edits = plan_app_edits(root, slug, title, upper)
    else:
        edits = plan_edits(root, slug, title, upper)
    if not write:
        return edits
    for rel, content in edits.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    if verify:
        script = root / ".agents/skills/lsdk-new-feature/scripts/check_feature_wiring.py"
        feature = slug if kind == "app" else ("demo_%s" % slug)
        result = subprocess.run([sys.executable, str(script), "--feature", feature,
                                 "--project", PROJECT], capture_output=True, text=True,
                                encoding="utf-8")
        if result.returncode != 0:
            raise PageError("generated page failed check_feature_wiring:\n" + result.stdout[-2000:])
        gen = root / ".agents/tools/contextpack/gen_context.py"
        if gen.is_file():
            subprocess.run([sys.executable, str(gen), "--all"], cwd=str(root),
                           capture_output=True, text=True, encoding="utf-8")
    return edits


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help="slug (lowercase, no demo_ prefix)")
    parser.add_argument("--title", default="", help="label shown on the page")
    parser.add_argument("--kind", choices=("demo", "app"), default="demo",
                        help="demo page or app page (menu row + app_features wiring)")
    parser.add_argument("--root", default=str(ROOT), help="repository root")
    parser.add_argument("--dry-run", action="store_true", help="print the files; write nothing")
    parser.add_argument("--no-verify", action="store_true", help="skip check_feature_wiring")
    args = parser.parse_args(argv)
    try:
        edits = generate(args.root, args.name, args.title, write=not args.dry_run,
                         verify=not args.no_verify, kind=args.kind)
    except PageError as exc:
        print("refused: %s" % exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print("env: %s" % exc, file=sys.stderr)
        return 2
    if args.dry_run:
        for rel in sorted(edits):
            print(rel)
        return 0
    kind = "app" if args.kind == "app" else "demo"
    prefix = "APP_" if kind == "app" else "HWDEMO_"
    print("generated %d file(s)/edit(s) for %s_%s" % (len(edits), kind, args.name))
    for rel in sorted(edits):
        print("  " + rel)
    feature_arg = "" if kind == "app" else "demo_"
    print("next: set %s%s_EN=y and run check_feature_wiring --feature %s%s"
          % (prefix, args.name.upper(), feature_arg, args.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
