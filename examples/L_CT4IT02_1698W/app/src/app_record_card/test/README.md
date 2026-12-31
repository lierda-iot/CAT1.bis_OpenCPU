# Record card core host tests

Run from the repository root with the project MSYS make:

```bash
make -C examples/L_CT4IT02_1698W/app/src/app_record_card/test test
```

The cases cover the pure state machine, PCM/Opus duration arithmetic, file
header/footer encoding and CRC32. They do not touch audio, LVGL or the
filesystem.
