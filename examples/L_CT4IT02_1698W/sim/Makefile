# Host simulator for L_CT4IT02_1698W.
#
# Thin wrapper: the flags and the source list live in tools/build.py, so that
# `make`, build.bat and CI cannot drift apart.  Targets mirror the plan's
# section 5 tree.
PY ?= python

.PHONY: all clean run snapshot

all:
	@$(PY) tools/build.py

clean:
	@$(PY) tools/build.py --clean

run: all
	@build/sim.exe --stats

snapshot: all
	@build/sim.exe --snapshot out/p0.ppm --stats
