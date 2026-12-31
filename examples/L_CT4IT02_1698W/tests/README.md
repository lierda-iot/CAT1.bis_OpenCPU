# L_CT4IT02_1698W tests

This directory is the project entry for host tests.

- `make -C examples/L_CT4IT02_1698W/tests host-test` runs the host test suites.
- `make -C examples/L_CT4IT02_1698W/tests host-test-smoke` runs each module's
  smoke target, which can reuse its full suite when the suite is small.
- `make -C examples/L_CT4IT02_1698W/tests list-tests` lists host test cases.
- Module tests live next to their code (for example `ui/watch_earth_2015/test`
  and `app/src/app_mp3/test`). Use `MODULE=watchface` to select one module.

On Windows, use `.\build.bat` in place of `make` in these commands.

## 1. Adding a new module to the host test line

1. Add the module's test directory to `MODULE_MAP` in `tests/Makefile`.
2. Co-locate Unity tests next to the production seam, for example
   `app/src/app_baji/test/` or `app/src/app_mp3/test/`.
3. Keep the module test target self-contained: `test`, `smoke-test` and
   `list-tests` so the project-level wrapper can drive it unchanged.

Do not add per-module registry files or fixture directories until the unified
gate entry itself is re-implemented, otherwise they stay dead code.
