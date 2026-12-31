# tetris core host tests

Pure rules tests for the falling-block page. Build and run from the project
root:

```bat
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=tetris
```

or directly:

```bat
.\build.bat -C examples\L_CT4IT02_1698W\demo\src\tetris\test test
```

`list-tests` prints the names the gate parses; `smoke-test` runs one
representative case and fails if it is skipped or missing.
