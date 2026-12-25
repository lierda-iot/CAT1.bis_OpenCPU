#include "mem_map.h"

MEMORY
{
  FLASH (rx) : ORIGIN = PKGFLXAPP_CUR_LNA, LENGTH = PKGFLXAPP_CUR_SIZE
  RAM (rwx)  : ORIGIN = PKGFLXAPP_CUR_RAM_ADDR, LENGTH = PKGFLXAPP_CUR_RAM_SIZE
}

SECTIONS
{
  .app_header : ALIGN(4)
  {
    KEEP(*(.app_header))
    KEEP(*(.iomap))
    KEEP(*(.cfgmap))
    KEEP(*(.app_info))
  } > FLASH

  .app_nvram : ALIGN(0x1000)
  {
    KEEP(*(.nvramcfg))
  } > FLASH

  .app_funcs : ALIGN(4)
  {
    __app_funcs_start = .;
    KEEP(*(.app_funcs))
    __app_funcs_stop = .;
  } > FLASH

	.text :
	{
		*(.text.startup.main)
		*(.text*)
		*(.rodata*)
	} > FLASH

  .data : ALIGN(4)
  {
    . = ALIGN(4);
    Load$$LOAD_DRAM_SHARED$$Base = LOADADDR(.data);
    Image$$LOAD_DRAM_SHARED$$Base = .;
    *(.data*)
    *(.sect_ap_psram_p0_data.*)
    *(.sect_ap_ps_psram_p0_data.*)
    *(.sect_platFPSRAMRamcode_text_cust.*)
    *(.sect_platFPSRAMRWData_data_cust.*)
    *(.sect_platFMRamcode_text.*)
    . = ALIGN(4);
  } >RAM AT>FLASH

  Image$$LOAD_DRAM_SHARED$$Length = SIZEOF(.data);

  .load_dram_shared_zi (NOLOAD):
  {
    . = ALIGN(4);
    Image$$LOAD_DRAM_SHARED$$ZI$$Base = .;
		__bss_start__ = .;
		*(.bss*)
    *(.sect_platFMZIData_bss.*)
    *(.sect_*_bss* .bss*)
    *(.sect_ap_psram_p0_bss.*)
    *(.sect_ap_ps_psram_p0_bss.*)
    *(COMMON)	
    *(.sect_decompress_bss.*)
    . = ALIGN(4);
    *(.stack*)               /* stack should be 4 byte align */ 
    __bss_end__ = .;
    Image$$LOAD_DRAM_SHARED$$ZI$$Limit = .;
    *(.USB_NOINIT_DATA_BUF)
  } >RAM
}
