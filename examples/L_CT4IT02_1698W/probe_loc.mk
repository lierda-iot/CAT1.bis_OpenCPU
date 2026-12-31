probe_loc:
	@echo LOC=$(APP_LOCATION_EN) TETRIS=$(APP_TETRIS_EN)
	@echo DEFS=$(filter %APP_LOCATION_EN%, $(CFLAGS_DEFS))
