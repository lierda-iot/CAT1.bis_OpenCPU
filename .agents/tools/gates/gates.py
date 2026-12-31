#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The canonical gate table, shared by .agents/tools/gates/check_all.py and its readers.

The table used to live as a literal inside .agents/tools/gates/check_all.py, and three other tools
recovered it by reading that file's *source*: a regex in .agents/tools/gates/check_gate_inputs.py, an
AST walk in .agents/tools/build/check_no_regression_baseline.py, and an import in
.agents/tools/lsdk/gates.py. A change to the literal's shape broke those readers silently - the
batch still said green while the audit described a gate list nobody ran (plan V9,
finding F13). The table now lives here once, and every reader imports this module.

GATES stays a list of (name, argv[, env]) tuples on purpose: every consumer indexes
entry[0] / entry[1], and `check_all.py --list` must keep printing exactly these names in
this order. load_gates() is the structured view for code that wants the fields as a dict.

Renaming or removing a gate here is a capability change: record it with
`python .agents/tools/build/check_no_regression_baseline.py --update --reason ...`.
"""
import sys

DEFAULT_TIMEOUT_S = 600

# (friendly name, argv). argv is executed with cwd = repo root.
GATES = [
    # Build the simulator. Without this, every gate that needs build/sim.exe
    # skipped on a fresh checkout and the batch still said ALL_GATES_PASS -
    # 72 green gates while the simulator had never run (measured 2026-11-28).
    # A warm tree costs about a second; a cold one about 90.
    ("sim build", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/build.py"]),
    # The host simulator's snapshot comparer: pixel equality is the only check
    # that can catch a rendering drift, and its own logic (bounding box, size
    # mismatch, where a baseline may come from) is cheap to test without an exe.
    # The build's own guard: a -D change must invalidate the object tree,
    # because make cannot see compiler options and would link stale objects
    # while still exiting 0.
    # The tools' exit codes are a contract with the caller and with this file:
    # a code that can be emitted but is not documented is how a failure gets
    # mistaken for a pass. The selftest covers the parser, the check covers the
    # 15 tools.
    # An option lives in three places - the parser, --help, the README table.
    # Any disagreement wastes a specific kind of time: a documented switch that
    # is not accepted, or an accepted one nobody can find.
    ("sim flag docs unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/flagdocs.py", "--selftest"]),
    ("sim flag docs", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/flagdocs.py", "--check"]),
    ("sim exit codes unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/exitcodes.py", "--selftest"]),
    ("sim exit codes", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/exitcodes.py", "--check"]),
    ("sim build unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/build.py", "--selftest"]),
    # The selector decides which gates run, so a wrong answer is silent: the batch
    # passes, having tested something else. --only is what makes one rail runnable
    # without paying for the other 500 seconds.
    ("gate select unit", [sys.executable, ".agents/tools/gates/check_all.py", "--selftest"]),
    ("sim snapshot unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/snapshot.py", "--selftest"]),
    # The scenario runner: its parser must reject a typo'd key instead of
    # silently ignoring it, and its relation checker must fail a claim that
    # cannot hold. Both are pure logic, no exe needed.
    ("sim scenario unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/scenario.py", "--selftest"]),
    # The frame-time harness: its parser is the part that can silently misread a
    # run, so it is tested without needing the simulator binary.
    ("sim bench unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/bench.py", "--selftest"]),
    # The one-command entry point: its command builders are what a wrong flag
    # would break, and they are testable without opening a window.
    ("sim run unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/run.py", "--selftest"]),
    # The SDL2 preparer: the archive that ships in tools/sdl2 must be the pinned
    # one and must contain the three files build.py links; a tampered copy is
    # refused.  No network, no unpack: the scratch-destination test lives outside.
    ("sim sdl2 unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/fetch_sdl2.py", "--selftest"]),
    # Device-frame comparison: the size-alignment and diff logic can be checked
    # on synthesized frames, so this runs without a board.
    ("sim compare unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/compare_device.py", "--selftest"]),
    # The whole device capture path, rehearsed on the host: the firmware encoder,
    # the firmware decoder (flash_cli/shot.py) and the comparison, all real.
    ("sim device path", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/device_path.py"]),
    # The one command that runs on a real board: trigger, decode, compare. Its
    # port matcher and command shapes are unit-tested, and the rest of the chain is
    # replayed on a log the simulator's own encoder wrote (only the serial hop is
    # missing, which is exactly the part that needs hardware).
    ("sim device capture unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/device_capture.py", "--selftest"]),
    # Six screens, one command: the shape of the session that starts when the board
    # finally arrives, proven here with the simulator's own encoder.
    ("sim device capture all", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/device_capture.py",
        "--rehearse", "--all"]),
    # ui_scrshot.c writes the frame, shot.py reads it back, and nothing between them is
    # checked by a compiler: only a real board would notice a drifted field. This
    # compares the wire contract (literals, field counts, hex widths, checksum mask)
    # statically, and treats "cannot read the key" as a failure, not as agreement.
    ("sim shot contract unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/shot_contract.py", "--selftest"]),
    ("sim shot contract", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/shot_contract.py", "--check"]),
    # And the gates themselves: each one is run against deliberately broken copies
    # and must go red for the stated reason, while an unmodified copy stays green.
    ("sim gate teeth", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/gate_teeth.py"]),
    # DoD item 4: ten minutes without a crash. The gate runs the 12-second
    # version; the ten-minute one is a manual run and its result is recorded in
    # the README rather than re-run on every change.
    ("sim soak unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/soak.py", "--selftest"]),
    ("sim soak short", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/soak.py", "--minutes", "0.2"]),
    # Same sources, different optimisation level, same pixels. Both levels have to
    # exist, so the batch builds the second one instead of skipping the comparison:
    # with --skip-missing this gate passed for rounds while it compared nothing
    # (found 2026-11-28 the moment the skip was removed).
    ("sim opt build", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/build.py", "--opt", "0"]),
    ("sim opt levels",
        [sys.executable, "examples/L_CT4IT02_1698W/sim/tools/optcheck.py",
         "--levels", "0", "2"]),
    ("sim opt levels unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/optcheck.py", "--selftest"]),
    # The README's counts are claims about the tree; this checks them against it,
    # so "238 个源文件" cannot outlive the 239th file.
    ("sim doc facts", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/doc_facts.py", "--check"]),
    ("sim doc facts unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/doc_facts.py", "--selftest"]),
    # One level up from doc_facts: the plan is the first document a newcomer reads,
    # and it listed implementation files under names the tree never used. This holds
    # every repository path it names to the filesystem, with a short allowlist whose
    # entries each carry a written reason.
    ("sim plan facts", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/plan_facts.py", "--check"]),
    ("sim plan facts unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/plan_facts.py", "--selftest"]),
    # Asking a tool what it accepts must not be a side effect: check_all --help used to
    # run the whole batch, and plan_facts (written after that was fixed) had the same
    # hole. Both hand-parsed their flags; the nineteen argparse tools were fine. This
    # asks every tool, discovered rather than listed.
    ("sim help line", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/helpcheck.py", "--check"]),
    ("sim help line unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/helpcheck.py", "--selftest"]),
    # The fast rail selects by name, so a gate that runs a simulator script under some
    # other name is silently skipped by it. Measured 2026-11-28: zero such gates; this
    # keeps the next one from being invisible.
    ("gate rail", [sys.executable, ".agents/tools/gates/check_all.py", "--audit-rail"]),
    # baselines.py answers "did this change"; it cannot answer "was this the right
    # screen". Eight identical-looking captures all agree with themselves forever, so
    # the baselines are checked for being distinct, non-empty pictures of the panel.
    ("sim plausible", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/plausible.py", "--check"]),
    ("sim plausible unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/plausible.py", "--selftest"]),
    # A pixel diff says "same as last time"; it cannot say whose picture. --dump-tree
    # exposes the live widget tree, so the page's identity (active name, widget count,
    # one label, boxes inside the panel) is machine-checkable without a display.
    ("sim screens", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/screens.py", "--check",
        "--save", "out/gate/screens"]),
    ("sim screens unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/screens.py", "--selftest"]),
    # The opt-in home surface has its own binary and product-boot scenarios. Keep it
    # beside the default screens so --only sim covers both without changing sim.exe.
    ("sim board map build", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/build.py", "--feature", "board_map"]),
    ("sim board map screens", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/screens.py", "--feature", "board_map",
        "--check", "--save", "out/gate/board-map"]),
    # The product reaches a page by animating to it; the simulator can also build one
    # directly. If those two frames differ, a baseline describes the path taken rather
    # than the page. This caught the time page drawing a different clock when reached by
    # navigation, because only the direct paths made the hands' update call.
    ("sim goto same", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/goto_same.py", "--check"]),
    ("sim goto same unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/goto_same.py", "--selftest"]),
    # The scenario is the assertion set (every screen, both ring directions, the
    # key path); it costs about 8 s for 25 runs, so it runs here rather than
    # living in a README. It needs the exe, and "sim build" above provides it.
    ("sim scenario", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/scenario.py",
        "examples/L_CT4IT02_1698W/sim/scenarios/smoke.json"]),
    # Panel-size sweep: its verdict logic (a stated refusal is not a failure, a
    # blank frame is) is the part worth testing without the binary.
    ("sim sizes unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/sizes.py", "--selftest"]),
    # And the sweep itself: six screens must draw at 360x360, and the sizes the
    # product cannot drive must be refused rather than drawn blank.
    ("sim sizes", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/sizes.py"]),
    # Every scene against its host baseline.  Needs build/sim.exe; without it the
    # script says so and falls back to checking the baseline files themselves.
    ("sim host baselines", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/baselines.py", "--check",
        "--diff", "out/gate/baselines"]),
# --diff only acts on a mismatch, which a green tree never has, so the selftest drives
# it with an injected runner instead of waiting for a red baseline.
    ("sim baselines unit", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/baselines.py", "--selftest"]),
    # Which demo pages can even be linked against the shim, answered by the linker and
    # recorded in demo_probe.json.  An unchanged tree costs the module hashes (~1 s).
    ("sim demo probe", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/demo_probe.py", "--check"]),
    # The probe says a page can link; this says it draws.  Builds the feature simulator,
    # runs the page headless, presses the power key and compares the frame with
    # snapshots/demo/progress_bar.ppm.  Incremental after the first run (~10 s).
    # A demo that draws a screen must either be in the simulator or be a declared gap with
    # the shim work it needs - the same shape as the release tiers: a decision, not a lapse.
    # Every filed device frame must still match the baseline its page pins, judged against the
    # COMMITTED baseline and by the page's own policy - a reference page is allowed to differ,
    # a compare page is not. This is the check that keeps "device frame filed" meaningful.
    ("sim device frames", [
        sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/compare_device.py", "--expect"]),
    ("sim ui loop coverage", [
        sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/ui_loop_coverage.py", "--check"]),
    ("sim demo scene", [sys.executable,
        "examples/L_CT4IT02_1698W/sim/tools/demo_scene.py", "--check"]),
    ("logo-show unit", [sys.executable,
        "tools/flashtools/flash_cli/tests/test_logo_show.py"]),
    # The payload that costs flash: 259 KB of boot frame, 526 KB of GIF, 1.8 MB of
    # dex data and 2.6 MB of generated frames. None of it is reviewable by reading
    # C, so the only honest check is a manifest plus a re-run: every generated
    # asset is produced again and byte-compared, every tracked asset must be
    # named, and anything that cannot be reproduced has to say so in writing.
    ("asset pipeline", [
        sys.executable, ".agents/tools/build/check_assets.py"]),
    ("asset pipeline unit", [
        sys.executable, ".agents/tools/assets/tests/test_asset.py"]),
    # The CJK subset: a glyph missing from the subset draws as a blank box on the
    # panel instead of failing to build, so the character list, the committed
    # font and the labels the page actually prints are checked against each
    # other here (and the label scan reads escaped UTF-8, not just literals).
    ("font subset unit", [
        sys.executable, ".agents/tools/fonts/tests/test_font_subset.py"]),
    # The shared font every page draws Chinese with: its character list is
    # derived from the sources, so a page that writes a new hanzi must be caught
    # here. Without this gate that shows up as a blank box on the glass and
    # nowhere else. The test file also runs the drift check itself.
    ("ui font unit", [
        sys.executable, ".agents/tools/fonts/tests/test_build_ui_font.py"]),
    # The CodeGraph gate's pure helpers (parsing/verdict). Host-only and
    # network-free, so it runs on machines and CI images without the CLI.
    ("codegraph unit", [
        sys.executable, ".agents/tools/tests/test_check_codegraph.py"]),
    # The bootstrap that installs those prerequisites: judgement only, no pip,
    # no npm, no network - an installer must never run inside a gate.
    ("env setup unit", [
        sys.executable, ".agents/tools/tests/test_setup_env.py"]),
    # The OS-aware build-entry judgement: on Windows a `make` missing from PATH
    # must never be reported as "cannot build" (build.bat supplies it).
    ("env check unit", [
        sys.executable, ".agents/tools/tests/test_check_env.py"]),
    ("skill toolkit", [
        sys.executable, ".agents/tools/validate_toolkit.py"]),
    ("skill links", [
        sys.executable, ".agents/tools/check_links.py"]),
    # Links and structure prove a skill exists; they do not prove it can be
    # selected. A SKILL.md with an empty description is unroutable, and a skill
    # missing from the index is invisible to the next session.
    ("skill descriptions", [
        sys.executable, ".agents/tools/build/check_skill_descriptions.py"]),
    # A shared skill that calls a DSH-only tool cannot run anywhere else.  The
    # adapter skill and history are exempt; client lists may still name clients.
    ("agent neutrality", [
        sys.executable, ".agents/tools/gates/check_agent_neutrality.py"]),
    ("agent neutrality unit", [
        sys.executable, ".agents/tools/gates/tests/test_agent_neutrality.py"]),
    ("context pack drift", [
        sys.executable, ".agents/tools/contextpack/gen_context.py", "--check", "--all"]),
    # The context budget: how much an agent must read per task class, and how
    # much it pays before the task is even known. Prose cannot hold this line -
    # every added "read this first" line is a tax on every future task - so the
    # budget is a gate with paired tests.
    ("context budget", [
        sys.executable, ".agents/tools/contextpack/context_cost.py"]),
    ("context tools unit", [
        sys.executable, ".agents/tools/contextpack/tests/test_context_cost.py"]),
    # The pack records the branch and commit it was generated from. Content
    # blocks are diffed above, but that record is the one thing that can rot
    # silently when the same file is read on a different branch, so it has its
    # own tests.
    ("context provenance unit", [
        sys.executable, ".agents/tools/contextpack/tests/test_context_provenance.py"]),
    # Importance and category for every page an agent could be handed. The gate
    # is what makes the map real: a new document no rule matches fails the build,
    # and the must-read set is capped at the always budget, so "this is important"
    # cannot be declared without paying for it.
    ("doc map", [
        sys.executable, ".agents/tools/contextpack/doc_map.py", "--check"]),
    ("doc map unit", [
        sys.executable, ".agents/tools/contextpack/tests/test_doc_map.py"]),
    # The L0 registry is the file that grows with every feature, and a case
    # function that was written but never registered runs nowhere while the gate
    # stays green. These tests tie the two halves together.
    ("L0 registry unit", [
        sys.executable, "examples/L_CT4IT02_1698W/tests/autotest/tests/test_l0_registration.py"]),
    # The PC-first lane inside the autotest line. Its four outcomes (no compiler, a
    # compiler failure, a failing page check, all clear) are classification, so they can
    # be checked with an injected toolchain - no gcc, no SDL2 and no simulator binary.
    ("autotest l1 sim lane unit", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tests/autotest/tests/test_l1_sim_lane.py"]),
    # Switch combinations are validated by mirroring the Makefile's own
    # `$(error)` rules statically, so a bad combination costs 0.1 s instead of a
    # three-minute build that fails halfway.
    ("app combo unit", [
        sys.executable, ".agents/tools/build/tests/test_app_combo.py"]),
    # The unit test above proves the rules; this asks them about the 35 artefacts that
    # actually ship. A refused row is a package the app centre advertises and nobody can
    # build, and the only other way to learn that is to spend a build on it.
    # The release branch carries the demos that teach a capability, not every page that
    # exists. This keeps the tiering honest: no untiered row, no folded row without the core
    # artefact that absorbed it.
    ("pack release tiers", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tools/pack/release_tiers.py", "--check"]),
    ("pack combos", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tools/pack/audit_combos.py", "--quiet"]),
    # 应用中心的人读文案只放在各应用源码目录的 docs/store/<id>.md；
    # M1–M12 防止集中文案漂移、共享目录漏项/串用、手填“已验证”和断链。
    # 自测用最小临时工程覆盖正反例；--check 才读本仓 30 个首批上架项。
    ("app center meta unit", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tools/pack/app-center-meta/test_scan.py"]),
    ("app center meta", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tools/pack/app-center-meta/scan.py", "--check"]),
    # The publish allowlist is separate from the metadata/activity set: a held
    # demo keeps its docs and build recipe but cannot reappear in the catalog.
    ("publish policy unit", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tools/pack/test_releasectl.py"]),
    ("factory build unit", [
        sys.executable, ".agents/tools/tests/test_build_factory.py"]),
    ("publish policy", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tools/pack/releasectl.py", "check"]),
    ("release manifest", [
        sys.executable, ".agents/tools/release/make_release.py", "--check"]),
    ("skill roots sync", [
        sys.executable, ".agents/tools/contextpack/sync_skill_roots.py", "--check"]),
    ("vibe logic unit", [
        sys.executable,
        "tools/flashtools/flash_cli/tests/test_vibe_logic.py"]),
    # The baseline gate's own judgement: the pixel comparison and, since
    # 2026-11-26, the flush-alignment half that a capture cannot show. A gate
    # that stops parsing its marker still prints GOLDEN PASS, so the parser
    # needs the same paired test as everything else.
    ("shot golden unit", [
        sys.executable,
        "tools/flashtools/flash_cli/tests/test_shot_golden.py"]),
    # --until "SHOT END" turns the capture window from a wait into a ceiling: a full
    # frame is ~37 s of wire time, so a 90 s window slept through the remainder. The
    # matcher is unit-tested on chunk boundaries, and the loop itself is exercised
    # against a fake serial port (marker stops it, nothing after the marker is read).
    ("capture until unit", [
        sys.executable,
        "tools/flashtools/flash_cli/tests/test_line_until.py"]),
    ("capture until loop", [
        sys.executable,
        "tools/flashtools/flash_cli/tests/test_capture_log_until.py"]),
    # The product rail's three artifacts (intent card / acceptance sheet /
    # status card). Pure text parsing: no hardware, no network, no build.
    # A silent regression here does not show up as a broken build - it shows up
    # as a non-programmer filling in a request that the next session misreads -
    # so the rail gets the same paired-test gate as the other tools.
    ("product rail unit", [
        sys.executable, ".agents/tools/product/tests/test_product_rail.py"]),
    # The page generator edits eight existing files by anchors; a silent anchor
    # change must fail its own test rather than write a half-wired page.
    ("new page unit", [
        sys.executable, ".agents/tools/product/tests/test_new_page.py"]),
    ("sim receipts unit", [
        sys.executable, ".agents/tools/product/tests/test_sim_receipts.py"]),
    # Three-expert stage state: spec confirmed before build, role boundaries,
    # spec/build binding and stale downstream reports.
    ("expert flow unit", [
        sys.executable, ".agents/tools/product/tests/test_expert_flow.py"]),
    # The explicit read-only reviewer adapter validates packet binding, retries,
    # timeout classification and never promotes an adapter exit to review PASS.
    ("expert dispatch unit", [
        sys.executable, ".agents/tools/product/tests/test_expert_dispatch.py"]),
    # Writable firmware/testing experts run only in isolated worktrees; their
    # proposals are packet-bound, allowlist-checked, and never auto-applied.
    ("expert worktree unit", [
        sys.executable, ".agents/tools/product/tests/test_expert_worktree.py"]),
    # Internal delivery manifests must pin evidence and remain separate from
    # release/license approval.
    ("expert delivery unit", [
        sys.executable, ".agents/tools/product/tests/test_expert_delivery.py"]),
    # Derived block catalog + a read-only pre-build validator that reuses the
    # Makefile constraint mirror instead of duplicating its rules.
    ("block catalog", [
        sys.executable, ".agents/tools/catalog/check_blocks.py", "--check"]),
    ("block catalog unit", [
        sys.executable, ".agents/tools/catalog/tests/test_catalog.py"]),
    ("delivery coverage unit", [
        sys.executable, ".agents/tools/product/tests/test_delivery_contract.py"]),
    ("strict vibe unit", [
        sys.executable, "tools/flashtools/flash_cli/tests/test_vibe_delivery.py"]),
    # Three of these 77 tests replay a real vendor package; they are opt-in through
    # LSDK_BUNDLE_NATIVE_FIXTURE=1 and otherwise skip with a reason. Skipping them
    # left the most expensive path in the repo - the vendor tool invocation that
    # decides what gets packaged - verified only by mocks. They run in 6 s and skip
    # again, loudly, on a machine without the fixture.
    ("artifact bundle unit", [
        sys.executable, ".agents/tools/build/tests/test_artifact_bundle.py"],
     {"LSDK_BUNDLE_NATIVE_FIXTURE": "1"}),
    ("plan benchmark unit", [
        sys.executable, ".agents/tools/product/tests/test_benchmark_plan.py"]),
    ("resource audit unit", [
        sys.executable, ".agents/tools/product/tests/test_resource_audit.py"]),
    ("wish orchestration unit", [
        sys.executable, ".agents/tools/product/tests/test_wish.py"]),
    ("claims ledger", [
        sys.executable, ".agents/tools/product/check_claims.py", "--self-check"]),
    # Gates prove artifacts are legal; they cannot prove the answers got worse
    # after a rule or model change. The ledger records six golden tasks and this
    # gate keeps the ledger honest: every task has a row, every row has a date,
    # conclusion, failure mode and evidence. NOT RUN warns - a first human run
    # cannot be fabricated.
    ("golden results", [
        sys.executable, ".agents/tools/build/check_golden_results.py"]),
    # The board capability contract: the page a non-programmer reads before
    # wishing for something. Every numeric claim names the file it came from,
    # The capability table is what a writer reads first ("what can this board
    # already do?"), and it is the page most likely to rot quietly: a switch
    # renamed, a demo merged away, a case id split. Both directions are checked -
    # what it claims exists, and every demo in the tree is in it.
    ("capabilities", [
        sys.executable, ".agents/tools/build/check_capabilities.py"]),
    ("capabilities unit", [
        sys.executable, ".agents/tools/build/tests/test_check_capabilities.py"]),
    # so this gate fails when a panel swap or a renamed API makes the page lie.
    ("board contract", [
        sys.executable, ".agents/tools/product/boardcontract.py", "--check"]),
    # The app archive is what survives a session: one durable page per delivered
    # app plus an index derived from it. Catches a page whose acceptance sheet
    # or screenshot was moved, and a hand-edited index row.
    # The archive pages are copied from one template; pinning the copy step is
    # what keeps a delivered page from shipping with "{title}" still in it.
    ("archive unit", [
        sys.executable, ".agents/tools/product/tests/test_archive.py"]),
    ("archive check", [
        sys.executable, ".agents/tools/product/archive.py", "--check"]),
    # Worktree helper: two rules that each already cost time once - a recursive
    # delete must not walk through the toolchain junction, and a branch switch
    # must rebuild with `all` because `-D` changes are invisible to make.
    ("workspace unit", [
        sys.executable, ".agents/tools/product/tests/test_workspace.py"]),
    # The app-only SDK-release guard (pkgversion.py): pure logic, no hardware.
    # It is a separate gate rather than part of the L0 static run because it
    # protects the *flashing* tool, which every project in this repo uses -
    # not one board's firmware.
    ("pkgversion unit", [
        sys.executable,
        "tools/flashtools/flash_cli/tests/test_pkgversion.py"]),
    # The download-port description matcher (qdport.py): the vendor "QDLoade"
    # spelling from the driver INF plus the corrected "QDLoader" alias. Pure
    # strings, so it runs without pyserial, hardware or network.
    ("qdport unit", [
        sys.executable,
        "tools/flashtools/flash_cli/tests/test_qdport.py"]),
    ("flash CLI and standalone unit", [
        sys.executable, "-m", "unittest",
        "tools/flashtools/flash_cli/tests/test_flash_command.py",
        "tools/flashtools/flash_cli/tests/test_flash_resume_qdl.py"]),
    ("autotest QDL recovery unit", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tests/autotest/tests/test_hil_flash_recovery.py"]),
    # Documented build.bat command lines are copied verbatim, so an over-long
    # one silently teaches the next person a command that cannot build (the
    # Windows command-line length limit, see .agents/tools/gates/build_guard.py).
    ("build command lines", [
        sys.executable, ".agents/tools/gates/build_guard.py", "--check"]),
    # The docs layer (`docs/doc-conventions.md` R1-R12). Two fake greens made this
    # a gate: the index listed a file that did not exist and named a directory
    # that did not exist, while every gate stayed green because the only link
    # checker walked `.agents/` only (2026-11-24, measured). D1-D2 are the two
    # directions of the index; the rest keep plan headers and sizes honest.
    ("docs conventions", [
        sys.executable, ".agents/tools/check_docs.py"]),
    # 31 raw device logs and no index: the evidence exists, but the next person
    # cannot find it. One direction catches an unregistered log, the other an
    # index row whose file was deleted.
    ("testlog index", [
        sys.executable, ".agents/tools/build/check_testlog_index.py"]),
    # Supply chain has two severities on purpose. A floating action tag is a
    # WARN because the fix needs a verified 40-hex SHA - guessing one is worse
    # than the tag. A secret-like string is a FAIL because the tree is clean.
    ("supply chain", [
        sys.executable, ".agents/tools/build/check_supply_chain.py"]),
    # The root is where a mistyped command leaves a directory behind, and a
    # tracked stray enters every clone and every agent's directory listing.
    # Legacy entries are reported but do not fail (the tree is not clean yet).
    ("root layout", [
        sys.executable, ".agents/tools/infra/check_root_layout.py"]),
    # Negative samples for the four gates above. A gate without a failing case
    # is a green light nobody has ever tested.
    # A gate names a script; the batch runs it; the file can exist without being
    # committed. Then green is local to this machine and the failure lands on
    # whoever clones. Existence is enforced here; --strict (tracking) is run by
    # hand until the untracked gate inputs are committed - see the tool docstring.
    ("gate inputs unit", [sys.executable, ".agents/tools/gates/check_gate_inputs.py", "--selftest"]),
    ("gate inputs", [sys.executable, ".agents/tools/gates/check_gate_inputs.py", "--check"]),
    # A skip is a test that ran nothing, and unittest still says OK. The ledger
    # lists the skips this repository accepts with a reason; a new skip has to be
    # argued for, and an entry that outlives its skip is a claim about absent code.
    ("skip ledger unit", [sys.executable, ".agents/tools/gates/check_skips.py", "--selftest"]),
    ("skip ledger", [sys.executable, ".agents/tools/gates/check_skips.py", "--check"]),
    ("v6 gates unit", [
        sys.executable, ".agents/tools/build/tests/test_v6_gates.py"]),
    ("L0 static autotest", [
        sys.executable,
        "examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py",
        "--level", "static", "--report", "out/ci-static"]),
    # The answer surface reads artifacts; its own logic - five tiers always present,
    # six words, the four questions, the byte budget, the exit codes - is what a reader
    # trusts when they stop opening six files. Tested on a tree painted in a temp dir,
    # so this passes before the simulator has ever been built.
        ("lsdk ask unit", [sys.executable, ".agents/tools/lsdk/tests/test_lsdk.py"]),
    # The capability table, the DEMOS registry, the reference frames and the linker
    # probe are four artifacts that describe the same twenty pages. They drifted apart
    # before (a frame for a page the registry never heard of, a row pointing at a
    # directory that was renamed) and nothing failed, because no gate read two of them
    # at once. This one does - and it does not fail on "most modules do not link in the
    # simulator", which is the measured truth about a host with no modem.
        ("sim capability truth", [sys.executable, ".agents/tools/lsdk/caps.py", "--check"]),
    # The frames were already here and nobody could see them; `gallery --write` turns
    # them into a page, and this checks the half that can be published. The six rules
    # are recomputed from the file's own pixels, then compared with the frame the index
    # claims it came from, so a hand-edited cover fails on pixels and not on its name.
        ("gallery cover", [sys.executable, ".agents/tools/lsdk/gallery.py", "--check-covers"]),
    # The two app centres already pack `.lsdkapp` (dsh's lib/pack.js and
    # scripts/pack-firmware.mjs, the Tauri centre's tools/pack_app.py). This gate
    # keeps this repository a producer: .agents/tools/apps/ may write app.json, receipts and
    # the ledger, but no zip - a third packer here would be a third format to drift.
    ("apps policy", [sys.executable, ".agents/tools/apps/check_policy.py"]),
    # The append-only baseline: a missing gate is a regression unless `retired`
    # explicitly accounts for it. Read-only by default; <1 s.
    ("no regression baseline", [sys.executable,
        ".agents/tools/build/check_no_regression_baseline.py"]),
    # What an agent actually consumes: ctx.py output shape and no machine-specific
    # strings. Five tests, read-only, no pack writes.
    ("context consumer unit", [sys.executable,
        ".agents/tools/contextpack/tests/test_context_consumer.py"]),
    # The showcase gallery has one public generator; versioned history lives
    # in docs/internal. Guards against bringing back the shared/v4 import chain.
    ("showcase generator layout", [sys.executable,
        ".agents/tools/build/check_showcase_layout.py"]),
]


# Fast-rail tags. A gate may belong to a rail whose name it does not carry. Only the
# documentation rail needs this today: `--only docs` matched name substrings only, so
# "doc map", "context budget" and the "sim doc/plan facts" pair were unreachable from
# it. Tagging them lets the selector reach them without renaming any gate (a rename
# would break --list and every stored baseline). No gate is tagged "sim": that rail is
# still defined by the name, so `--only sim` selects exactly what it always did.
RAILS = {
    "skill toolkit": ("docs",),
    "skill links": ("docs",),
    "skill descriptions": ("docs",),
    "agent neutrality": ("docs",),
    "agent neutrality unit": ("docs",),
    "context pack drift": ("docs",),
    "context budget": ("docs",),
    "context tools unit": ("docs",),
    "context provenance unit": ("docs",),
    "doc map": ("docs",),
    "doc map unit": ("docs",),
    "build command lines": ("docs",),
    "docs conventions": ("docs",),
    "sim doc facts": ("docs",),
    "sim doc facts unit": ("docs",),
    "sim plan facts": ("docs",),
    "sim plan facts unit": ("docs",),
}


def gate_scripts(gates=None):
    """Every .py/.bat/.cmd path a gate entry names, in order, without duplicates.

    Derived from each entry's argv, never from a source regex: shape-tolerant, so a
    gate whose argv is built from a variable still contributes its script.
    """
    scripts = []
    for entry in (GATES if gates is None else gates):
        for argument in entry[1]:
            text = str(argument).replace("\\", "/")
            if text.endswith((".py", ".bat", ".cmd")) and text not in scripts:
                scripts.append(text)
    return scripts


def load_gates(gates=None):
    """The structured view: one dict per gate.

    `rails` comes from RAILS (empty when a gate belongs to no named rail); `timeout_s`
    is the batch default because no gate currently needs its own ceiling.
    """
    table = GATES if gates is None else gates
    return [{
        "name": entry[0],
        "argv": list(entry[1]),
        "env": entry[2] if len(entry) > 2 else None,
        "rails": list(RAILS.get(entry[0], ())),
        "timeout_s": DEFAULT_TIMEOUT_S,
    } for entry in table]
