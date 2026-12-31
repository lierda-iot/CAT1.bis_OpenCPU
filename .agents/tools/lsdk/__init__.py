#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The answer surface: one question, one command, one object.

Every subcommand either runs an existing tool or reads an artifact an existing tool
wrote. Nothing here re-implements rendering, comparison or gate execution: a second
implementation is a second answer to the same question, and this repository already
pays that price once (see docs/internal/plans/vibecoding_agent_evidence_plan_v10.md,
section 1.2, for the six places the same fact is currently written down).

Modules:
    answer.py  the shape of an answer: five levels, six words, deterministic bytes
    ask.py     reads the registry, the probe table, the snapshots and the records
    gates.py   reads the gate table and the last batch result
    cli.py     the only entry point: `python .agents/tools/lsdk/cli.py ask ...`
"""

__all__ = ["answer", "ask", "gates"]
