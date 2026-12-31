# Changelog

All notable changes to the `L_CT4IT02_1698W` project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Short commit IDs refer to commits on the `L_CT4IT02_1698W` release branch.

## [1.0.3] - 2026-12-31

Candidate update for the factory V02 package. The published `1.0.2` package and its hashes remain pinned for rollback.

### Added

- Factory V02 one-shot Lierda boot animation: 30-frame / 3-second GIF (394,837 B) (commit `a0a6de58`).
- On-device Xiaozhi activation code with ~3-second status polling, HTTP timeouts, OTA token refresh before reconnect, and return to activation after unbind (commits `6fee2fe5`, `42a37028`, `bf0e9966`).

### Changed

- Board map Settings opens from the PWRKEY block; the extra Settings gear is opt-in and off by default (`APP_BOARD_MAP_SETTINGS_ICON_EN=n`). The PWRKEY hint now sits flush with the card left edge (commits `a0a6de58`, `57d76f10`).
- Boot/display handoff reuses the boot-splash LCD handle, keeps exact inverted-PWM off during initialization, waits 33 ms before first light, skips the handoff white clear, and unifies brightness mapping (commit `a0a6de58`).
- Shared default volume increased from 60% to 70% (commit `fc1ff022`).
- Build and release tooling: reviewed local Board map/boot-splash switches now invalidate only their own objects and header dependencies drive incremental builds (unreviewed inputs still require `all`); release-doc consistency preflight and 1.0.3 candidate staging added (commits `3ce47886`, `6cc7b2c2`, `b5d28e7c`).

### Fixed

- App exit releases shared resources and cancels Recorder bring-up; GNSS and Location services start lazily and park on exit. A refused Xiaozhi entry returns home instead of a blank screen (commits `dd9c4fff`, `fdd20b10`).
- PWRKEY now launches Settings; startup black screen, handoff white flash, pre-animation snow and V02 backlight timing are fixed (commit `a0a6de58`).
- Board map hint clipping was fixed; Recorder playback progress and One-cell lifecycle issues were fixed (commit `a0a6de58`).

## [1.0.2] - 2026-12-31

This entry records the December 2026 public release and the previously published factory V02 package.

### Added

- Miss messaging app with editable UI overlay, GIF reactions and photo background support (commit `c0379b9a`).
- Factory V02 default: Board map + One-cell home with seven entries, 12-frame Lierda boot animation, Opus recorder, 60% shared volume and factory acceptance tooling.
- Public app suite, SDK integration documentation, simulator baselines and rounded-panel support (commit `c0379b9a`).

### Changed

- Public tree boundary tightened; generated context and assets were refreshed (commit `c0379b9a`).

### Removed

- Retired obsolete app recipes and tests; moved internal-only control material outside the public tree (commit `c0379b9a`).
