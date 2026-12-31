"""L0 contract cases, one module per subsystem.

The layer grows with every feature (each new switch or AT command owes a case), so
it is split by *failure surface* rather than by application: a switch-table or
port-model assertion belongs to infra, not to whichever demo happened to add it.

Which module do I touch?
    a new AT command or a sound/audio change ......... atcmd.py
    sleep, wake, a power rail ....................... sleep.py
    extflash, the LittleFS window ................... storage.py
    a page (battery, button, progress bar) .......... pages.py
    boot splash or another baked-in asset ........... assets.py
    build modes, port model, AI gates, flashing ..... infra.py
    who may include whom (driver / ui / app) ........ layer.py

Order here is explicit, not alphabetical: L0 runs in this order for every level, and
a stable order keeps the report diffable. `cases_l0_boot_assets` stays its own module
(the payload-layout cases share their own fixtures) and is appended after assets.
"""
from cases_l0_boot_assets import CASES as BOOT_ASSET_CASES

from . import (assets, atcmd, battery, device_expect, device_plan, infra, layer, pack, pack_deps,
               page_artifacts_coverage, pages, plan_counts, sleep, storage, visual, visual_args)

# Explicit order: it decides the order cases run in every L0 report.
CASES = (atcmd.CASES + sleep.CASES + storage.CASES + battery.CASES + pages.CASES
         + assets.CASES + BOOT_ASSET_CASES + infra.CASES
         + layer.CASES
          + pack.CASES
          + pack_deps.CASES
          + visual.CASES
          + visual_args.CASES
+ device_plan.CASES
+ plan_counts.CASES
+ device_expect.CASES
+ page_artifacts_coverage.CASES)
