# quiz core host tests

Pure state-machine tests for the "one question a day" page. Build and run from
the project root:

```bat
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=quiz
```

or directly:

```bat
.\build.bat -C examples\L_CT4IT02_1698W\demo\src\quiz\test test
```

`list-tests` prints the test names the gate parses; `smoke-test` runs one
representative case and fails if it is skipped or missing.
