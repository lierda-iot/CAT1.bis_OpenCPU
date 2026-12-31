#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host unit tests for sync_skill_roots.py (stdlib only, no hardware, no serial).

Covers the pure decision core: skill discovery, file enumeration, and the
ok / missing / stale classification plus the copy-mode apply path.

    python .agents/tools/contextpack/tests/test_sync_skill_roots.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, TOOLS)

from contextpack import sync_skill_roots as S  # noqa: E402

FAILS = []


def check(name, cond):
    print("%s  %s" % ("ok  " if cond else "FAIL", name))
    if not cond:
        FAILS.append(name)


def make_fake_repo():
    tmp = tempfile.mkdtemp(prefix="lsdk-sync-")
    src = os.path.join(tmp, ".agents", "skills")
    for name in ("lsdk-alpha", "lsdk-beta"):
        d = os.path.join(src, name)
        os.makedirs(os.path.join(d, "references"), exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: %s\n---\nbody\n" % name)
        with open(os.path.join(d, "references", "deep.md"), "w", encoding="utf-8") as fh:
            fh.write("deep\n")
        # dot-files and caches must never be projected
        os.makedirs(os.path.join(d, "__pycache__"), exist_ok=True)
        with open(os.path.join(d, ".hidden"), "w", encoding="utf-8") as fh:
            fh.write("x\n")
    return tmp


def main():
    check("no default projection roots", S.DEFAULT_ROOTS == [])

    # client presets: documented roots, no duplicates, honest onboard view
    names = set(S.CLIENTS)
    check("clients include documented roots",
          {"codex", "claude", "cursor", "copilot", "gemini", "trae", "cline", "roo", "dsh"} <= names)
    check("client rows are sorted and carry a status",
          [r["name"] for r in S.client_rows()] == sorted(names)
          and all(r["status"] in ("documented", "measured") for r in S.client_rows()))
    check("client roots follow CLI order and deduplicate",
          S.client_roots(["cursor", "cline", "cursor"]) == [".cursor/skills", ".cline/skills"])
    check("codex needs no projection root", S.client_roots(["codex"]) == [])
    lines = S.onboard_lines(["cursor"])
    check("onboard is read-only guidance",
          lines and any("do not copy" in line.lower() for line in lines)
          and any("docs/internal" in line for line in lines))
    check("onboard names the selected client", any("cursor" in line for line in lines))
    tmp = make_fake_repo()
    try:
        names = S.discover_skills(tmp)
        check("discover both skills", names == ["lsdk-alpha", "lsdk-beta"])
        check("discover skips dirs without SKILL.md",
              S.discover_skills(tempfile.mkdtemp()) == [])

        files = S.list_skill_files(tmp, "lsdk-alpha")
        rel = [f.replace("\\", "/") for f in files]
        check("enumerate only tracked files",
              rel == [".agents/skills/lsdk-alpha/SKILL.md",
                      ".agents/skills/lsdk-alpha/references/deep.md"])

        # `.agents/skills` is the source now; projections go to client roots
        root = os.path.join(".claude", "skills")
        check("classify missing", S.classify(tmp, root, "lsdk-alpha") == "missing")

        S.do_apply(tmp, [root], names, "copy", exclude=False)
        check("classify ok after copy", S.classify(tmp, root, "lsdk-alpha") == "ok")
        check("classify ok for second skill", S.classify(tmp, root, "lsdk-beta") == "ok")
        check("copy did not carry dot-files",
              not os.path.exists(os.path.join(tmp, root, "lsdk-alpha", ".hidden")))
        check("copy did not carry pycache",
              not os.path.exists(os.path.join(tmp, root, "lsdk-alpha", "__pycache__")))

        with open(os.path.join(tmp, root, "lsdk-alpha", "SKILL.md"), "a", encoding="utf-8") as fh:
            fh.write("drift\n")
        check("classify stale on drift", S.classify(tmp, root, "lsdk-alpha") == "stale")

        ok, rows, hint = S.do_check(tmp, [root], names, "copy")
        check("do_check reports failure", ok is False)
        check("do_check hint is a runnable command", hint.startswith("python .agents/tools/contextpack/sync_skill_roots.py --apply"))
        check("do_check rows count", len(rows) == 2)

        S.do_apply(tmp, [root], names, "copy", exclude=False)
        ok2, _, _ = S.do_check(tmp, [root], names, "copy")
        check("re-apply heals drift", ok2 is True)
        # rule bridges: deterministic body, missing detection, apply + verify
        spec = S.BRIDGES[0]
        body = S.bridge_body(spec)
        check("bridge body carries the generated tag", S.GEN_TAG in body)
        check("bridge body is deterministic", body == S.bridge_body(spec))
        ok_b, rows_b, hint_b = S.bridge_check(tmp)
        check("bridges missing on a fresh tree", ok_b is False)
        check("bridge hint is runnable", hint_b.startswith("python .agents/tools/contextpack/"))
        S.bridge_apply(tmp)
        ok_b2, rows_b2, _ = S.bridge_check(tmp)
        check("bridges ok after apply", ok_b2 is True)
        check("bridge rows cover every client", len(rows_b2) == len(S.BRIDGES))

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n== %d failed ==" % len(FAILS))
    for f in FAILS:
        print("  - %s" % f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
