/* Freestanding runtime shared by the interpreters and the translators.
 *
 * No libc: _start, two syscalls, a hex printer.  The program's code
 * and calldata are linked in from a generated prog_data.c.  Keeping
 * the runtime this small makes the instruction counts pure: the
 * count is the EVM execution and nothing else.
 *
 * Four targets from one file.  Default: Linux user mode under
 * qemu-riscv64 (write and exit syscalls).  With -DZISK (and zisk.ld,
 * -mcmodel=medany): the Zisk zkVM emulator, where output is a
 * memory-mapped UART at 0xa0400200, exit is the same ecall 93, and
 * _start must set up its own stack.  With -DSP1 (and sp1.ld,
 * -mcmodel=medany): the SP1 zkVM, whose system calls take their number
 * in t0, which halts by its own protocol, and where _start must set up
 * its own stack.  With -DNATIVE: x86-64 Linux with no emulator, timed.
 */
typedef unsigned long u64;

extern void evm_entry(void);

unsigned char MEM[1 << 20]             /* EVM memory; aligned so the   */
    __attribute__((aligned(32)));      /* LLVM cell may load words     */
unsigned char FRAME[1024 * 32];        /* 256-bit translated data stack */

#ifdef SP1
/* SP1's system calls: the number goes in t0, not a7, and the arguments
 * in a0.. (sp1/crates/zkvm/entrypoint/src/syscalls). */
static long sys(long n, long a, long b, long c)
{
    register long t0 asm("t0") = n;
    register long a0 asm("a0") = a;
    register long a1 asm("a1") = b;
    register long a2 asm("a2") = c;
    asm volatile("ecall" : "+r"(a0), "+r"(t0) : "r"(a1), "r"(a2) : "memory");
    return a0;
}

/* WRITE to descriptor 1: the executor passes it to the host. */
static void out(const char *s, u64 n) { sys(0x02, 1, (long)s, n); }

/* SP1 halts on HALT, and expects the digest of the public values and
 * the digest of the deferred proofs committed first, eight words each.
 * Nothing here writes public values, so the first is SHA-256 of the
 * empty string; no proof is verified, so the second is zero.  The
 * sequence is that of sp1-zkvm's syscall_halt. */
static void halt(long code)
{
    static const unsigned int empty[8] = {
        0x42c4b0e3, 0x141cfc98, 0xc8f4fb9a, 0x24b96f99,
        0xe441ae27, 0x4c939b64, 0x1b9995a4, 0x55b85278 };
    for (long i = 0; i < 8; i++)
        sys(0x10, i, empty[i], 0);
    for (long i = 0; i < 8; i++)
        sys(0x1A, i, 0, 0);
    sys(0x00, code, 0, 0);
    for (;;) ;
}
#elif defined(NATIVE)
/* x86-64 Linux, run by the processor itself: for wall-clock time
 * (native.py).  The run is timed from the entry to the exit, by the
 * monotonic clock, and the time is the last line written. */
static long sys(long n, long a, long b, long c)
{
    long r;
    asm volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c)
                 : "rcx", "r11", "memory");
    return r;
}

static void out(const char *s, u64 n) { sys(1, 1, (long)s, n); }

static u64 now(void)
{
    u64 ts[2];
    sys(228, 1, (long)ts, 0);           /* clock_gettime(CLOCK_MONOTONIC) */
    return ts[0] * 1000000000 + ts[1];
}

static u64 started;
void __rt_note(u64 v);

static void halt(long code)
{
    u64 ns = now() - started;
    out("ns ", 3);
    __rt_note(ns);
    sys(60, code, 0, 0);
    for (;;) ;
}
#else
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

static void halt(long code) { sys(93, code, 0, 0); }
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
    halt(0);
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

void __rt_stop(void) { out("stop\n", 5); halt(0); }

void __rt_revert(void) { out("revert\n", 7); halt(2); }

void __rt_trap(const char *msg)
{
    out("trap: ", 6);
    out(msg, slen(msg));
    out("\n", 1);
    halt(1);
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

#if defined(SP1)
/* SP1 enters at the ELF's entry with no stack: the stack grows down
 * from 0x78000000, below the loaded image (sp1.ld). */
asm(".section .text.init, \"ax\"\n"
    ".globl _start\n"
    "_start:\n"
    "\tli sp, 0x78000000\n"
    "\tcall sp1_start\n"
    "1:\tj 1b\n"
    ".text\n");

void sp1_start(void)
{
    evm_entry();
    __rt_trap("fell off the end of evm_entry");
}
#elif defined(ZISK)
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
#elif defined(NATIVE)
/* The kernel enters with the stack aligned; a call leaves it as the
 * ABI expects a function to find it. */
asm(".globl _start\n"
    "_start:\n"
    "\txor %ebp, %ebp\n"
    "\tcall native_start\n"
    "\thlt\n");

void native_start(void)
{
    started = now();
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
