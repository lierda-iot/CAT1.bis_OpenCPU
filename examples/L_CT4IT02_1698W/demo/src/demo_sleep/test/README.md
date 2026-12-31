# demo_sleep host unit tests

Host (developer machine) unit tests for the pure-logic seam in
`../demo_sleep_core.h`. Unity plus the host `gcc`; no firmware toolchain and no
module hardware needed.

## Running

```bash
cd examples/L_CT4IT02_1698W/demo/src/demo_sleep/test
make test          # build and run every case
make smoke-test    # only the decisive cases (wake-up plan + status string)
make list-tests    # list case names
make clean
```

If the host has no `gcc` on PATH, point `make` at one:

```bash
make test CC=/path/to/gcc
```

From the project aggregation target (Linux, or Windows via `build.bat -C`):

```bash
make -C examples/L_CT4IT02_1698W/tests host-test MODULE=sleep
```

`MODULE=sleep` maps to `demo/src/demo_sleep/test` through `MODULE_MAP` in
`examples/L_CT4IT02_1698W/tests/Makefile`.

## What the cases pin down (21)

| Case | Covered behaviour |
| --- | --- |
| `test_mode_names_and_validity` | `normal`/`low`/`deep_low` names, out-of-range names stay readable |
| `test_mode_parse_boundaries` | parse accepts 0..2, rejects 3 / -1 / 100 / NULL, no write on reject |
| `test_mode_is_deep` | only `DEEP_LOW` counts as deep sleep (RAM loss) |
| `test_timer_sec_bounds` | 0 = unused is legal; 1..3600 accepted; above 3600 rejected |
| `test_wake_source_names_and_validity` | wake-source names, `unknown` fallback, range check |
| `test_state_init_defaults` | init resets mode/prev/timer/wake and is NULL safe |
| `test_state_set_mode_tracks_prev_and_noop` | `prev_mode` tracking, same-value NOOP, invalid keeps value |
| `test_state_arm_rejects_and_noops` | arming, same-value NOOP, out-of-range keeps old value, clear |
| `test_state_note_wake` | wake counter increments, NULL safe |
| `test_boot_plan_cold_boot_stays_awake` | POR + autostart 0 -> no sleep at boot |
| `test_boot_plan_cold_boot_autostart` | POR + autostart N -> arm N s, then enter configured mode |
| `test_boot_plan_any_wake_stays_awake` | every non-POR wake -> NORMAL, no re-sleep, `report_wake` set |
| `test_boot_plan_rejects_bad_input` | NULL, bad wake enum, bad mode, autostart above ceiling |
| `test_format_status_and_ranges` | `mode=..,sec=..,wake=..,prev=..`, `(0-2)`, `(0,1-3600)`, short-buffer errors |
| `test_pwr_step_names_and_masks` | six step names, range check, `ALL` = 0x3F, default never cuts the rail |
| `test_pwr_mask_validity` | mask 0..63 accepted, 64 / all-ones rejected, invalid step is never "enabled" |
| `test_pwr_rail_decision` | rail decision truth table: legacy SLEEP1, AON keep + main cut, DEEP_LOW ignores keep |
| `test_pwr_plan_order` | full mask expands to audio, gsensor, extflash, lcd, batadc, **rail last** |
| `test_pwr_plan_subsets` | default mask = 5 steps, mask 0 = no step, single/high-bit order preserved |
| `test_pwr_plan_rejects` | bad mask / NULL out -> `ERR_PARAM`, too small cap -> `ERR_BUFFER` |
| `test_format_pwr` | `mask=..,audio=..,...` text for 31/63/0, short buffer and bad mask rejected |

## Conventions

- The tests never touch hardware: the seam is pure logic, so a host build is a
  complete check of it.
- `make` compiles `demo_sleep_core.c` as well as the test. If the seam ever grows
  an `#include "liot_*.h"`, this build breaks — that is the intended guard, not
  an accident.
- The boot wake-up plan is the expensive logic here (wrong = never sleeps, or
  never returns). Every branch of `demo_sleep_boot_plan()` has an explicit
  assertion, including the `UNKNOWN` wake source.
