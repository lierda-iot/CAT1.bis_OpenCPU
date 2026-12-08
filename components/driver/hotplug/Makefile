HOTPLUGDRV_DIR := $(DRIVER_DIR)/hotplug
HOTPLUGDRV_SRC := $(HOTPLUGDRV_DIR)/src

CFLAGS_INC	+= -I $(TOP)/$(HOTPLUGDRV_DIR)/inc

HOTPLUGDRV_COBJS += $(HOTPLUGDRV_SRC)/hotplug.o

HOTPLUGDRV_COBJS := $(addprefix $(BUILDDIR)/, $(HOTPLUGDRV_COBJS))

ifeq ($(TOOLCHAIN),GCC)
libusr-y += lib_hotplugdrv.a

$(BUILDDIR)/lib/libusr/lib_hotplugdrv.a: $(HOTPLUGDRV_COBJS)
	@mkdir -p $(dir $@)
	$(ECHO) AR $@
	$(Q)$(AR) -cr $@ $^
endif
