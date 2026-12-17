/* Linker script for running the measurement binaries under the Zisk
 * zkVM emulator (ziskemu 1.4): code and constants in ROM at
 * 0x90000000, in separate segments so that only code is transpiled;
 * data after Zisk's reserved system area at 0xa0430000; the stack in
 * Zisk's own stack region, topping out at 0xa0400000.
 * Follows ziskbuild/zisk_linker_script.ld.  Requires -mcmodel=medany. */
OUTPUT_ARCH("riscv")
ENTRY(_start)

MEMORY {
  rom (xa)  : ORIGIN = 0x90000000, LENGTH = 0x08000000
  ram (wxa) : ORIGIN = 0xa0430000, LENGTH = 0x1fb90000
}
PHDRS {
  text   PT_LOAD FLAGS(1);
  rodata PT_LOAD FLAGS(4);
  data   PT_LOAD FLAGS(6);
}
SECTIONS
{
  /DISCARD/ : { *(.note .note.*) }
  .text : { *(.text.init) *(.text .text.*) } >rom :text
  . = ALIGN(8);
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) } >rom :rodata
  .init_array : {
    __init_array_start = .;
    KEEP(*(.init_array .init_array.*))
    __init_array_end = .;
  } >rom :rodata
  .data : { *(.data .data.* .sdata .sdata.* .got .got.*) } >ram :data
  .bss : { *(.bss .bss.* .sbss .sbss.* COMMON) } >ram :data
  PROVIDE(__zstack_top = 0xa0400000);
  _end = .;
}
