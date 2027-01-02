/* Linker script for running the measurement binaries under SP1 (v6,
 * RV64IM).  SP1's loader takes PT_LOAD segments only, wants every
 * segment readable and at or above 0x78000000, in ascending order, and
 * decodes every word of an executable segment as an instruction.  So:
 * code alone in the first segment, constants and data after it, each
 * on its own page.  The stack grows down from 0x78000000 (set in
 * _start).  Follows sp1/zkevm/zkvm.ld.  Requires -mcmodel=medany. */
OUTPUT_ARCH("riscv")
ENTRY(_start)

MEMORY {
  ram (rwxa) : ORIGIN = 0x78000000, LENGTH = 0x08000000
}
PHDRS {
  text   PT_LOAD FLAGS(5);
  rodata PT_LOAD FLAGS(4);
  data   PT_LOAD FLAGS(6);
}
SECTIONS
{
  /DISCARD/ : { *(.note .note.*) *(.comment) *(.riscv.attributes) *(.eh_frame .eh_frame.*) }
  .text : { *(.text.init) *(.text .text.*) . = ALIGN(4); } >ram :text
  . = ALIGN(0x1000);
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) } >ram :rodata
  .init_array : {
    __init_array_start = .;
    KEEP(*(.init_array .init_array.*))
    __init_array_end = .;
  } >ram :rodata
  . = ALIGN(0x1000);
  .data : { *(.data .data.* .sdata .sdata.* .got .got.*) } >ram :data
  .bss : { *(.bss .bss.* .sbss .sbss.* COMMON) . = ALIGN(8); } >ram :data
  _end = .;
}
