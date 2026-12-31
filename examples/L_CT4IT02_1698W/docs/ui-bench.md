# Host UI bench: one entry for touch and screenshots

`tools/ui_bench.py` is the host-side facade for two existing bench capabilities:
synthetic touch and a verified device frame. It does not add an AT command and
does not merge the two device input queues.

## Input paths

| `--stack` | Device command | Delivered through |
| --- | --- | --- |
| `lvgl` | `AT+TOUCH`, `AT+SWIPE` | `lvgl.c` indev queue; the app shell path |
| `ui-core` | `AT+UI` | demo-only `ui_touch` queue |

The stack is required. Unsupported parameters (for example `--hold-ms` on
`ui-core`) are refused before a port is opened. A normal tap or swipe never
falls back to the other stack.

Current demo builds register `AT+TOUCH` on the LVGL path but not `AT+SWIPE`;
use `--stack lvgl` for app pages, and use `--stack ui-core` for a demo page only
when its `ui_touch` path and `HWDEMO_ATCMD_UI_EN` are enabled.

## Commands

```powershell
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json health
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json tap 180 294 --stack lvgl --expect "[pomodoro]"
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json swipe 180 300 180 60 --stack ui-core
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json shot --out out/frame.png --scale 2
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json run --file out/ui-plan.json
```

`--dry-run` prints the command and expected acknowledgement without opening a
port. `--log` selects the raw touch log; if omitted one is created under
`out/ui-bench/`. `--verbose` forwards child output to stderr.

Exit codes: `0` success; `1` the device did not confirm the gesture or the
explicit `--expect` text did not follow the command; `2` usage, port,
transport or screenshot-environment failure.

## Multi-step scenarios

`run --file <json>` composes the existing `health`, `tap`, `swipe` and `shot`
actions; it is not a second protocol or a daemon. The scenario schema is
`lsdk-ui-bench-scenario/1`:

```json
{
  "schema": "lsdk-ui-bench-scenario/1",
  "stack": "lvgl",
  "steps": [
    {"action": "health"},
    {"action": "shot", "out": "out/before.png", "scale": 2},
    {"action": "tap", "x": 180, "y": 294, "expect": "[pomodoro]"},
    {"action": "shot", "out": "out/after.png", "scale": 2}
  ]
}
```

The scenario-level `stack` is required and applies to every gesture step.
The whole document is validated before the first serial command is sent:
unknown actions/fields, invalid coordinates or unsupported combinations (for
example `hold_ms` on `ui-core`) fail with exit `2` and no step runs.

- Steps run in file order; the first failed step stops the run.
- `--dry-run` validates and prints every planned step without opening a port.
- `--report <json>` selects the aggregate report path; without it a real run
  writes `out/ui-bench/run-<timestamp>.json`.
- The aggregate report keeps each child result in `steps`, along with its
  `log` or `out` path and exit code. Nothing is retried or sent to an
  alternate stack.

## Evidence rules

- A successful touch acknowledgement only proves that the command was accepted.
  Page behaviour still needs an explicit log expectation or a before/after frame.
- `shot` delegates to `screen_shot.py`, so a truncated envelope, a row error or
  a missing `sum32` is not a successful frame. Full resolution (`--scale 1`)
  must be requested explicitly and uses a longer default timeout.
- There is no automatic retry and no reset. If the AT port does not answer,
  stop and inspect/replug the board rather than sending a burst of touch or
  screenshot commands.
- Long presses and swipes extend the capture window enough for the synchronous
  handler delay; `--timeout` remains a minimum.

## App input ownership

App pages use `app/src/common/app_ui_input.*`, an app-only bridge over the
shell's LVGL input device. Shared `ui/ui_input.*` has been removed. Demo and
simulator pages keep `ui_touch`/`ui_swipe`; app builds do not link them.

`AT+UI=box` was an unwired geometry query and has been removed. It had no page
exporting geometry in current builds.

Offline checks:

```powershell
python examples/L_CT4IT02_1698W/tools/ui_bench.py --selftest
python examples/L_CT4IT02_1698W/sim/tools/build.py --selftest
```
