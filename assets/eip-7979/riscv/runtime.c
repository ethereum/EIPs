/* Freestanding runtime shared by the interpreters and the translators.
 *
 * No libc: _start, two syscalls, a hex printer.  The program's code
 * and calldata are linked in from a generated prog_data.c.  Keeping
 * the runtime this small makes the instruction counts pure: the
 * count is the EVM execution and nothing else.
 *
 * Two targets from one file.  Default: Linux user mode under
 * qemu-riscv64 (write and exit syscalls).  With -DZISK (and zisk.ld,
 * -mcmodel=medany): the Zisk zkVM emulator, where output is a
 * memory-mapped UART at 0xa0400200, exit is the same ecall 93, and
 * _start must set up its own stack.
 */
typedef unsigned long u64;

extern void evm_entry(void);

unsigned char MEM[1 << 20]             /* EVM memory; aligned so the   */
    __attribute__((aligned(32)));      /* LLVM cell may load words     */
unsigned char FRAME[1024 * 32];        /* 256-bit translated data stack */

static long sys(long n, long a, long b, long c)
{
    register long a7 asm("a7") = n;
    register long a0 asm("a0") = a;
    register long a1 asm("a1") = b;
    register long a2 asm("a2") = c;
    asm volatile("ecall" : "+r"(a0) : "r"(a7), "r"(a1), "r"(a2) : "memory");
    return a0;
}

#ifdef ZISK
static void out(const char *s, u64 n)
{
    volatile unsigned char *uart = (volatile unsigned char *)0xa0400200;
    for (u64 i = 0; i < n; i++)
        *uart = (unsigned char)s[i];
}
#else
static void out(const char *s, u64 n) { sys(64, 1, (long)s, n); }
#endif

static u64 slen(const char *s) { u64 n = 0; while (s[n]) n++; return n; }

/* Terminate with the EVM's result: RETURN prints returndata as hex. */
void __rt_return(const unsigned char *p, u64 n)
{
    static const char hex[] = "0123456789abcdef";
    static char buf[4096];
    u64 i;
    if (n > 2047) n = 2047;
    for (i = 0; i < n; i++) {
        buf[2 * i] = hex[p[i] >> 4];
        buf[2 * i + 1] = hex[p[i] & 15];
    }
    buf[2 * n] = '\n';
    out(buf, 2 * n + 1);
    sys(93, 0, 0, 0);
}

/* A number in hex on a line of its own, without terminating: the
   interpreter built with -DREPORT_GAS says what gas a run used. */
void __rt_note(u64 v)
{
    static const char hex[] = "0123456789abcdef";
    char buf[17];
    int i;
    for (i = 0; i < 16; i++)
        buf[i] = hex[(v >> (4 * (15 - i))) & 15];
    buf[16] = '\n';
    out(buf, 17);
}

void __rt_stop(void) { out("stop\n", 5); sys(93, 0, 0, 0); }

void __rt_revert(void) { out("revert\n", 7); sys(93, 2, 0, 0); }

void __rt_trap(const char *msg)
{
    out("trap: ", 6);
    out(msg, slen(msg));
    out("\n", 1);
    sys(93, 1, 0, 0);
}

/* A compiler may call these for a loop it recognizes, and there is no
 * libc: one byte at a time, and not themselves turned into calls. */
#define PLAIN __attribute__((optimize("no-tree-loop-distribute-patterns")))
PLAIN void *memset(void *p, int c, u64 n)
{
    for (unsigned char *q = p; n--; )
        *q++ = (unsigned char)c;
    return p;
}
PLAIN void *memcpy(void *to, const void *from, u64 n)
{
    unsigned char *q = to;
    for (const unsigned char *f = from; n--; )
        *q++ = *f++;
    return to;
}

#ifdef ZISK
/* ziskemu enters at 0x90000000 with no stack: point sp at the top
 * zisk.ld names, then proceed as usual. */
asm(".section .text.init, \"ax\"\n"
    ".globl _start\n"
    "_start:\n"
    "\tla sp, __zstack_top\n"
    "\tcall zisk_start\n"
    "1:\tj 1b\n"
    ".text\n");

void zisk_start(void)
{
    evm_entry();
    __rt_trap("fell off the end of evm_entry");
}
#else
void _start(void)
{
    /* The linker may address data near __global_pointer$ by gp. */
    asm(".option push\n.option norelax\nla gp, __global_pointer$\n"
        ".option pop");
    evm_entry();
    __rt_trap("fell off the end of evm_entry");
}
#endif
