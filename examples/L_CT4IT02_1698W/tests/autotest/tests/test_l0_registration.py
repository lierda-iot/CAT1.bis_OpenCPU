#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The L0 case registry must stay honest as it grows.

L0 is the layer that grows with every feature: each new switch, AT command or
port-model entry is supposed to come with a contract case (project rule), and
the cases are appended to a module that is already thousands of lines long. The
failure mode is silent and cheap to make: write `def case_new_thing`, forget the
`Case("l0_new_thing", "L0", case_new_thing)` line, and the case simply never runs
- the gate stays green because nothing checked that the function was reachable.

So this test locks the two halves of the registry together:

  * every `case_*` function defined in an L0 module is registered exactly once;
  * no case is registered twice (same function or same name), and every entry is
    level "L0" with a name that matches its function;
  * the case count only goes up - a drop means someone deleted assertions, and
    that should be a deliberate edit of FLOOR, visible in review.

Run with: python examples/L_CT4IT02_1698W/tests/autotest/tests/test_l0_registration.py
"""
import inspect
import sys
import unittest
from pathlib import Path

AUTOTEST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AUTOTEST))

import l0  # noqa: E402
from l0 import assets, atcmd, battery, infra, layer, pages, sleep, storage  # noqa: E402

# Every module that publishes CASES for level L0: the package itself (which
# concatenates the subsystem modules) plus each subsystem, so a module can be
# checked for orphans without going through the aggregate list.
L0_MODULES = [atcmd, sleep, storage, battery, pages, assets, infra,
              layer, l0]
# Floor, not a target: bump it when cases are added, never lower it to make the
# test pass - a shrinking registry is the thing this test exists to catch.
FLOOR = 75


def registrations(module):
    """(Case object, index) for everything the module hands to the runner."""
    cases = getattr(module, "CASES", [])
    return list(enumerate(cases))


class RegistrationTests(unittest.TestCase):
    def test_every_subsystem_contributes(self):
        """A module that exists but exports nothing is a silent hole."""
        for module in (atcmd, sleep, storage, battery, pages, assets, infra,
                       layer):
            with self.subTest(module=module.__name__):
                self.assertTrue(module.CASES, module.__name__ + " exports no cases")

    def test_registry_is_not_empty(self):
        for module in L0_MODULES:
            with self.subTest(module=module.__name__):
                self.assertTrue(getattr(module, "CASES", None))

    def test_every_case_function_is_registered(self):
        for module in L0_MODULES:
            cases = getattr(module, "CASES", [])
            registered = {c.fn for c in cases if getattr(c, "fn", None)}
            defined = {obj for name, obj in inspect.getmembers(module, inspect.isfunction)
                       if name.startswith("case_")}
            missing = sorted(f.__name__ for f in defined - registered)
            with self.subTest(module=module.__name__):
                self.assertEqual([], missing,
                                 "case function(s) defined but never registered: %s" % missing)

    def test_nothing_is_registered_twice(self):
        for module in L0_MODULES:
            cases = getattr(module, "CASES", [])
            funcs = [id(c.fn) for c in cases if getattr(c, "fn", None)]
            names = [c.id for c in cases]
            with self.subTest(module=module.__name__):
                self.assertEqual(len(funcs), len(set(funcs)), "a case function is registered twice")
                self.assertEqual(len(names), len(set(names)), "two cases share a name")

    def test_entries_are_level_l0_and_named_consistently(self):
        for module in L0_MODULES:
            for case in getattr(module, "CASES", []):
                with self.subTest(case=case.id):
                    self.assertEqual("L0", case.layer)
                    # l0_<something>_<something>: the prefix is what lets a
                    # report reader tell the layer without a lookup table.
                    self.assertTrue(case.id.startswith("l0_"), case.id)
                    if getattr(case, "fn", None):
                        self.assertEqual("case_" + case.id[3:], case.fn.__name__, case.id)

    def test_case_count_did_not_shrink(self):
        total = sum(len(getattr(m, "CASES", [])) for m in L0_MODULES)
        self.assertGreaterEqual(total, FLOOR,
                                "L0 registry shrank below %d; if the deletion was "
                                "intentional, lower FLOOR in this test on purpose" % FLOOR)


if __name__ == "__main__":
    unittest.main(verbosity=2)
