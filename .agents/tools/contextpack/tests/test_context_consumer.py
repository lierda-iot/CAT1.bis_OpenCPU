#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Consumer-side shape tests for the context pack (V9-04, stage 1).

The pack has generator-side gates (drift / budget / provenance) but nothing
watched the *consumer*: ctx.py is what an agent actually reads. These tests
run the real command against the real pack and assert the output shape, plus
two negative cases proving the shape checkers actually reject bad payloads.

STAGE 1 SCOPE
    New file only, NOT registered in GATES. Read-only: it never writes to the
    pack or any other file. Rollback = delete this file.

RUN
    python .agents/tools/contextpack/tests/test_context_consumer.py
    python -m unittest discover -s .agents/tools/contextpack/tests -p test_context_consumer.py
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CTX = ROOT / ".agents" / "tools" / "contextpack" / "ctx.py"

ABS_PATH = re.compile(r"[A-Za-z]:[\\/]")
FIXED_COM = re.compile(r"\bCOM(?!x\b)\d+\b", re.IGNORECASE)


def run_ctx(*args):
    proc = subprocess.run(
        [sys.executable, str(CTX), *args],
        cwd=str(ROOT),
        capture_output=True,
    )
    out = (proc.stdout or b"").decode("utf-8", errors="replace")
    err = (proc.stderr or b"").decode("utf-8", errors="replace")
    return proc.returncode, out, err


def board_shape_ok(text):
    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        return False
    return isinstance(payload, dict) and "identity" in payload


def brief_shape_ok(text):
    lines = [line for line in text.splitlines() if line.strip()]
    return len(lines) > 1 and "id" in lines[0] and "switch" in lines[0]


class ConsumerShapeTests(unittest.TestCase):
    def test_board_json_has_identity(self):
        code, out, err = run_ctx("--json", "board")
        self.assertEqual(code, 0, err)
        self.assertTrue(board_shape_ok(out), "board payload lost its identity block")

    def test_capabilities_brief_shape(self):
        code, out, err = run_ctx("capabilities", "--brief")
        self.assertEqual(code, 0, err)
        self.assertTrue(brief_shape_ok(out), "capabilities brief lost its header/rows")

    def test_outputs_have_no_machine_specific_strings(self):
        for args in (("--json", "board"), ("capabilities", "--brief")):
            with self.subTest(args=args):
                code, out, err = run_ctx(*args)
                self.assertEqual(code, 0, err)
                blob = out + err
                self.assertIsNone(ABS_PATH.search(blob), "absolute path leaked")
                self.assertIsNone(FIXED_COM.search(blob), "fixed COM port leaked")

    def test_board_shape_checker_rejects_bad_payload(self):
        self.assertFalse(board_shape_ok("{}"))
        self.assertFalse(board_shape_ok("not json"))
        self.assertFalse(board_shape_ok("[]"))

    def test_brief_shape_checker_rejects_bad_output(self):
        self.assertFalse(brief_shape_ok(""))
        self.assertFalse(brief_shape_ok("id switch grade\n"))
        self.assertFalse(brief_shape_ok("garbled output with no table"))


if __name__ == "__main__":
    unittest.main()
