"""The layer direction contract: which layer is allowed to include which.

The three trees this project builds have different jobs, and the failure this
case catches is not "a file sits in the wrong folder" - it is a *dependency
arrow pointing the wrong way*. That is what makes a driver file impossible to
reuse and a page impossible to test without a board.

    driver/            board and peripheral binding, plus the LVGL port. It must
                       not know that a product *page* exists, and it must not
                       include the product shell's headers: a driver that names
                       a page has to change every time a page is added.
    ui/  the shared UI library (page contract, navigation stack,
                       widgets, capture). It must not know about app/ or about
                       any concrete page, or it is not shared.
    app/               the product shell. It may depend downward on pages and on
                       the shared UI; nothing may depend upward on it.

The other direction is deliberately allowed: app/ including a page header is the
product doing its job, and demo/ including ui_core is a demo using the library.

What is deliberately *not* counted, because it is not fixable by moving code:

  * a source file including its own header (that is just the header pattern);
  * `driver/src/lvgl/generated/**` - GUI Guider output is not hand-written, so
    its `app_menu.h` / `gui_guider.h` includes are permanent debt. Plan stage S1
    removes the need for them by giving the generated code a forwarding header
    rather than by editing it (see ui-layer-restructure-plan.md, risk R3).
  * `gui_guider.h` reached from a page: the page draws into the generated
    `lv_ui` struct, which is the contract the generated screens expose.

The check is a *ratchet*. `KNOWN_VIOLATIONS` may only go down: a new wrong-way
include turns this case red, and so does cleaning one up without lowering the
number. Without that second half the budget would silently absorb new debt.

Maintenance: `python examples/L_CT4IT02_1698W/tests/autotest/l0/layer.py` prints
every current violation with file and line, which is what the next stage of the
plan needs in order to pick its target.
"""

import os
import re
import sys

# The maintenance block at the bottom promises `python .../l0/layer.py`, so the
# module makes its own package root importable instead of depending on the
# runner having set sys.path. Imported as l0.layer this is a no-op.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common import Case, FAIL, PASS, PROJECT_DIR, record

if __package__:
    from .helpers import _strip_c_comments
else:                                   # run as a script: see the block above
    from helpers import _strip_c_comments


#: Every wrong-way include that exists today, measured 2026-12-04.
#: Ratchet: lower it when a stage of the plan lands, never raise it.
#:   S0 baseline 11
#:   S1 landed:  lvgl.c's 7 are gone - the port asks lvgl_port.h for its first
#:               screen and no longer names any page.
#:   S4 landed:  the attitude page moved to app/src/pages/sc7a20h, so the driver
#:               tree no longer contains it.
#:   2026-12-04: baji_photo_page.c's app_features.h include was dead (no
#:               APP_SINGLE_MODE / APP_ENABLED_COUNT use), so it went with it.
#: What is left is baji_photo, which is a product app parked in the driver tree
#: (decision D2): its boot-diagnostic call and its gui_guider use are real.
KNOWN_VIOLATIONS = 0

#: Where the shared UI library may live. Listed as candidates that may or may
#: not exist, so moving it (plan stage S3) does not require editing this case:
#: whichever ones are present are scanned.
SHARED_UI_ROOTS = ("ui", "ui")

#: Not hand-written; see the module docstring for why it is exempt.
GENERATED_ROOT = "driver/src/lvgl/generated"

_INCLUDE = re.compile(r'^\s*#\s*include\s+"([^"]+)"', re.M)
#: A header that declares a page entry point belongs to the page layer. Detected
#: from content rather than from a hand-kept list so the set cannot go stale.
_PAGE_DECL = re.compile(r"\bvoid\s+\w+_page_enter(_async)?\s*\(")


def _rel(path):
    return str(path.relative_to(PROJECT_DIR)).replace("\\", "/")


def _app_header_names():
    """Basenames of the product shell's own headers, plus the generated UI."""
    names = {"gui_guider.h"}
    for root in (PROJECT_DIR / "app/inc", PROJECT_DIR / "app/src"):
        if root.is_dir():
            names.update(p.name for p in root.glob("*.h"))
    return names


def _page_header_names():
    """Basenames of headers that declare `*_page_enter[_async]()`."""
    names = set()
    for root in (PROJECT_DIR / "driver/src/lvgl", PROJECT_DIR / "demo/src",
                 PROJECT_DIR / "app"):
        if not root.is_dir():
            continue
        for path in root.rglob("*.h"):
            if GENERATED_ROOT in _rel(path):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if _PAGE_DECL.search(text):
                names.add(path.name)
    return names


def _c_files(root):
    return sorted(root.rglob("*.c")) if root.is_dir() else []


def _includes(path):
    text = _strip_c_comments(path.read_text(encoding="utf-8", errors="replace"))
    for match in _INCLUDE.finditer(text):
        yield text[:match.start()].count("\n") + 1, match.group(1)


def violations():
    """[(rule, relative file, line, included header)] for every wrong-way include."""
    app_headers = _app_header_names()
    page_headers = _page_header_names()
    found = []

    for path in _c_files(PROJECT_DIR / "driver"):
        rel = _rel(path)
        if rel.startswith(GENERATED_ROOT):
            continue
        own = path.stem + ".h"
        generated_ui = rel.startswith("driver/src/lvgl/generated")
        for line, header in _includes(path):
            if header in (own,):
                continue
            base = header.rsplit("/", 1)[-1]
            if base in page_headers:
                found.append(("driver knows a page", rel, line, header))
            elif not generated_ui and base in app_headers:
                found.append(("driver knows the app shell", rel, line, header))

    for root in SHARED_UI_ROOTS:
        for path in _c_files(PROJECT_DIR / root):
            rel = _rel(path)
            own = path.stem + ".h"
            for line, header in _includes(path):
                base = header.rsplit("/", 1)[-1]
                if base == own:
                    continue
                if base in page_headers or base in app_headers:
                    found.append(("shared UI knows a page or the app", rel, line, header))
    return found


def case_ui_layer_direction(ctx):
    found = violations()
    expected = "<= %d wrong-way include(s) (ratchet; see docs/ui-layer-restructure-plan.md)" \
               % KNOWN_VIOLATIONS
    actual = "%d: %s" % (len(found) if found else 0,
                         "; ".join("%s:%d -> %s" % (f[1], f[2], f[3]) for f in found)
                         or "none")
    record(ctx, "l0_ui_layer_direction", "check dependency direction",
           "source contract", expected, actual, len(found) <= KNOWN_VIOLATIONS)
    if len(found) > KNOWN_VIOLATIONS:
        return FAIL, ("%d wrong-way include(s), budget is %d - a driver must not "
                      "include a page or a product-shell header, and the shared UI "
                      "must not include either: %s"
                      % (len(found), KNOWN_VIOLATIONS, actual))
    return PASS, actual


#: Product pages that still live in demo/ and are EXPORTED, i.e. something
#: outside the demo calls them. A demo owning its own static screen is fine; an
#: exported `*_page_enter` in demo/ means the product shell reaches into the
#: demo tree to draw a product page, which is the debt plan stage S4 pays off.
#: Ceiling, not target. 2026-12-04: 3 -> 2 (the location page moved to
#: app/src/pages/location), 2 -> 1 (the salary page moved to
#: app/src/pages/salary), 1 -> 0 (the mp3 page moved to app/src/pages/mp3).
#: Zero is the goal of stage S4: demo/ may own a static screen, never an
#: exported product page.
PAGES_IN_DEMO_CEILING = 0

#: The same debt counted where it is paid: headers under demo/ that app/
#: includes. 2026-12-04: 7 -> 5 (salary page) -> 2 (GNSS promoted to a service)
#: -> 0 when the mp3 engine joined app/src/services/mp3. Zero is the goal: app/
#: may use demo/ code only through a seam that has been promoted, never by
#: reaching into the demo tree.
APP_TO_DEMO_HEADERS_CEILING = 0

_PAGE_ENTRY_DEF = re.compile(r"^\s*(static\s+)?void\s+(\w+)_page_enter(_async)?\s*\(", re.M)
_APP_INCLUDES = re.compile(r'^\s*#\s*include\s+"(demo_[a-z0-9_]+\.h)"', re.M)


def _exported_pages_in_demo():
    """[(file, symbols)] for every demo/ source that exports a page entry.

    Counted by FILE, not by symbol: one module exporting both `*_page_enter` and
    `*_page_enter_async` is one page, not two.
    """
    found = {}
    root = PROJECT_DIR / "demo"
    for path in _c_files(root):
        text = _strip_c_comments(path.read_text(encoding="utf-8", errors="replace"))
        symbols = [match.group(2) + "_page_enter" + (match.group(3) or "")
                   for match in _PAGE_ENTRY_DEF.finditer(text)
                   if not match.group(1)]
        if symbols:
            found[_rel(path)] = symbols
    return sorted(found.items())


def _app_to_demo_headers():
    """[(app file, demo header)] for every demo header the product shell includes."""
    found = []
    for path in _c_files(PROJECT_DIR / "app"):
        text = _strip_c_comments(path.read_text(encoding="utf-8", errors="replace"))
        for match in _APP_INCLUDES.finditer(text):
            found.append((_rel(path), match.group(1)))
    return found


def case_ui_layer_debt(ctx):
    """The debt that is still there, pinned so no new page is born in demo/.

    The direction case above stops the arrows that are already wrong. This one
    stops the two debts the plan has not paid yet from growing back: a page the
    product shell consumes that lives in demo/, and the product's includes of
    demo headers. Both were measured when the page moved out of the driver tree,
    and both are ceilings.
    """
    pages = _exported_pages_in_demo()
    includes = _app_to_demo_headers()
    expected = "pages_in_demo <= %d, app_to_demo_headers <= %d" \
               % (PAGES_IN_DEMO_CEILING, APP_TO_DEMO_HEADERS_CEILING)
    actual = "pages_in_demo=%d [%s] app_to_demo_headers=%d" % (
        len(pages), ", ".join(path for path, _symbols in pages) or "none",
        len(includes))
    ok = (len(pages) <= PAGES_IN_DEMO_CEILING
          and len(includes) <= APP_TO_DEMO_HEADERS_CEILING)
    record(ctx, "l0_ui_layer_debt", "check the remaining layer debt",
           "source contract", expected, actual, ok)
    if not ok:
        return FAIL, ("layer debt grew: %s (a page the product consumes belongs "
                      "under app/src/pages, not demo/; see plan S4)" % actual)
    return PASS, actual


def case_app_boot_single_source(ctx):
    """The first screen has one source: the app table.

    app_ui_boot.c used to enumerate every application in an #if/#elif chain that
    repeated what app_menu.c's entry table already knew - which setup function to
    call and which page to enter. The chain is gone (docs/app-framework-plan.md
    P1) and the entry table became the descriptor table (app_desc_t); this keeps
    both gone. What would bring the duplication back: a new #elif branch, a
    setup_scr_ call, a page-enter call in the boot file, the boot not asking the
    menu, or an app descriptor that offers neither a screen nor an entry point.
    """
    boot = (PROJECT_DIR / "app/src/common/app_ui_boot.c").read_text(encoding="utf-8")
    menu_c = (PROJECT_DIR / "app/src/common/app_menu.c").read_text(encoding="utf-8")
    menu_h = (PROJECT_DIR / "app/inc/app_menu.h").read_text(encoding="utf-8")

    asks_the_table = "app_menu_boot()" in boot
    no_setup_calls = "setup_scr_" not in boot
    no_enter_calls = re.search(r"\b\w+_page_enter(_async)?\s*\(", boot) is None
    table_is_the_source = ("app_desc_t" in menu_h
                           and "g_app_descs" in menu_c
                           and "app_menu_boot" in menu_h)
    # The descriptor is the one place the menu learns how to reach an app; if
    # either hook disappears, someone re-inlined the knowledge in the menu.
    screen_hook = re.search(r"\*\s*\(\s*\*\s*screen\s*\)\s*\(\s*void\s*\)", menu_h)
    enter_hook = re.search(r"\(\s*\*\s*enter\s*\)\s*\(\s*void\s*\)", menu_h)
    boot_hook = bool(screen_hook) and bool(enter_hook)

    checks = (
        ("first screen asked from the table", asks_the_table),
        ("no setup_scr_ in the boot file", no_setup_calls),
        ("no page enter in the boot file", no_enter_calls),
        ("the table owns the knowledge", table_is_the_source),
        ("the descriptor offers screen and enter", boot_hook),
    )
    for name, ok in checks:
        record(ctx, "l0_app_boot_single_source", name, "expected",
               "present" if ok else "missing", "ok" if ok else "wrong", ok)
    if not all(ok for _, ok in checks):
        return FAIL, "the first screen is spelled out twice: %s" % (
            ", ".join(name for name, ok in checks if not ok))
    return PASS, "first screen comes from the app table, boot file names no app"


CASES = [
    Case("l0_ui_layer_direction", "L0", case_ui_layer_direction),
    Case("l0_ui_layer_debt", "L0", case_ui_layer_debt),
    Case("l0_app_boot_single_source", "L0", case_app_boot_single_source),
]


if __name__ == "__main__":
    rows = violations()
    for rule, path, line, header in rows:
        print("%-32s %s:%d  ->  %s" % (rule, path, line, header))
    print("direction: total %d, budget %d" % (len(rows), KNOWN_VIOLATIONS))
    pages = _exported_pages_in_demo()
    for path, symbols in pages:
        print("page in demo/  %s  ->  %s" % (path, ", ".join(symbols)))
    print("pages_in_demo: %d, ceiling %d" % (len(pages), PAGES_IN_DEMO_CEILING))
    includes = _app_to_demo_headers()
    print("app_to_demo_headers: %d, ceiling %d"
          % (len(includes), APP_TO_DEMO_HEADERS_CEILING))
