# Unity Port Notes

This directory vendors the upstream Unity core from the local `esp-idf`
installation already present on the development machine. The first-stage SDK
gate only uses the core runner on the host via `examples/L_CT4IT02_1698W/tests`;
default product builds remain unaffected because `BUILD_THPART_UNITY_ENABLE`
stays disabled unless explicitly enabled.
