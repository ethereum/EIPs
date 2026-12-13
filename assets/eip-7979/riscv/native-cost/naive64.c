/* The naive 64-bit translator of naive.py (Translate64), in C, kept for one
   purpose: measuring what translation costs natively.  It reads the tables
   validation leaves behind (written by tables.py from naive.annotate) and
   emits, byte for byte, the assembly text naive.py emits.

     naive64 TABLES          print the assembly
     naive64 TABLES REPS     time REPS translations; print ns per code byte  */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef int64_t i64;
#define NONE (-1)             /* OUTER as an entry; no source for an enter */
#define FALSE_ (-2)
#define NO_NET ((i64)1 << 40)

static i64 N, gas_limit, start_enter, maxh_outer;
static i64 *code, *isin, *offset, *entry, *cst, *flags, *gasof, *need,
           *callsite, *entj, *entf, *inputs, *net, *maxh, *before, *size;
static i64 twin[256], pops[256];
static char *out, *p;
static long uniq;
static int careful;

static const char *REG[] = {"a0","a1","a2","a3","a4","a5","a6","a7","s3","s4",
    "s5","s6","s7","s8","s9","s10","s11","t0","t1","t2","t3"};

#define LIT(s) (memcpy(p, s, sizeof(s) - 1), p += sizeof(s) - 1)
static inline void str(const char *s) { size_t n = strlen(s); memcpy(p, s, n); p += n; }
static inline void num(i64 v)
{
    char t[24]; int n = 0; uint64_t u = v < 0 ? (uint64_t)-v : (uint64_t)v;
    if (v < 0) *p++ = '-';
    do { t[n++] = '0' + u % 10; u /= 10; } while (u);
    while (n) *p++ = t[--n];
}
static inline void unum(uint64_t u)
{
    char t[24]; int n = 0;
    do { t[n++] = '0' + u % 10; u /= 10; } while (u);
    while (n) *p++ = t[--n];
}
static inline void reg(i64 idx)
{
    if (idx < 0 || idx >= 21) { fprintf(stderr, "frame needs slot %ld: too deep\n", (long)idx); exit(3); }
    str(REG[idx]);
}
static inline i64 in_of(i64 e) { return e == NONE ? 0 : inputs[e]; }
static inline i64 maxh_of(i64 e) { return e == NONE ? maxh_outer : maxh[e]; }

static void here(i64 dest) { *p++ = careful ? 'K' : 'L'; num(dest); }

static void epilogue(void)
{
    LIT("\tld ra, 0(sp)\n\taddi sp, sp, 8\n\taddi s1, s1, -1\n\tret\n");
}
static void room(i64 pc)
{
    LIT("\tli t6, "); num(1024 - (inputs[pc] + maxh[pc]));
    LIT("\n\tbgtu s0, t6, K"); num(pc); *p++ = '\n';
}
static void slide(i64 k, i64 i)
{
    for (i64 j = 0; j < i; j++) { LIT("\tmv "); reg(j); LIT(", "); reg(k + j); *p++ = '\n'; }
    LIT("\taddi s0, s0, "); num(k); *p++ = '\n';
}
static void call_emit(i64 dest, i64 k, i64 i, i64 nt)
{
    if (k) {
        LIT("\taddi sp, sp, "); num(-8 * k); *p++ = '\n';
        for (i64 j = 0; j < k; j++) { LIT("\tsd "); reg(j); LIT(", "); num(8 * j); LIT("(sp)\n"); }
        LIT("\taddi s0, s0, "); num(k); *p++ = '\n';
        for (i64 j = 0; j < i; j++) { LIT("\tmv "); reg(j); LIT(", "); reg(k + j); *p++ = '\n'; }
    }
    LIT("\tjal ra, F"); num(dest); *p++ = '\n';
    if (nt == NO_NET) { LIT("\tj __trap_unimp\n"); return; }
    if (k) {
        for (i64 j = i + nt - 1; j >= 0; j--) { LIT("\tmv "); reg(k + j); LIT(", "); reg(j); *p++ = '\n'; }
        for (i64 j = 0; j < k; j++) { LIT("\tld "); reg(j); LIT(", "); num(8 * j); LIT("(sp)\n"); }
        LIT("\taddi sp, sp, "); num(8 * k); LIT("\n\taddi s0, s0, "); num(-k); *p++ = '\n';
    }
}
static void enter(i64 src, i64 dest, i64 off)
{
    i64 e = src == NONE ? NONE : entry[src];
    i64 i = inputs[dest], nt = net[dest], k = in_of(e) + off - i;
    if (k < 0) { fprintf(stderr, "enter: k < 0\n"); exit(3); }
    if (nt != NO_NET && k) {
        LIT("\taddi s1, s1, -1\n");
        call_emit(dest, k, i, nt);
        LIT("\taddi s1, s1, 1\n");
        epilogue();
        return;
    }
    if (k) slide(k, i);
    room(dest);
    LIT("\tj L"); num(dest); *p++ = '\n';
}
static void expand(const char *done)
{
    LIT("\tbgeu tp, t6, "); str(done);
    LIT("\n\tsub t6, t6, tp\n\tadd tp, tp, t6\n\tsub s2, s2, t6\n\tsub s2, s2, t6\n"
        "\tsub s2, s2, t6\n\tsub t6, tp, t6\n\tmul t6, t6, t6\n\tsrli t6, t6, 9\n"
        "\tadd s2, s2, t6\n\tmul t6, tp, tp\n\tsrli t6, t6, 9\n\tsub s2, s2, t6\n"
        "\tbltz s2, __trap_gas\n");
}
static void expand_word(void)
{
    LIT("\taddi t6, t4, 63\n\tsrli t6, t6, 5\n"); expand("1f"); LIT("1:\n");
}
static void label_uniq(const char *hint, char *buf)
{
    uniq++;
    char *q = p; p = buf; LIT(".L"); str(hint); *p++ = '_'; num(uniq); *p = 0; p = q;
}
static void alu(i64 pc, i64 op, i64 at)
{
    i64 base = twin[op], a = at - 1, b2 = pops[op] == 2 ? at - 2 : a, r = b2;
    const char *three = 0;
    switch (base) {
    case 0x01: three = "add"; break;
    case 0x02: three = "mul"; break;
    case 0x03: three = "sub"; break;
    case 0x10: three = "sltu"; break;
    case 0x12: three = "slt"; break;
    case 0x16: three = "and"; break;
    case 0x17: three = "or"; break;
    case 0x18: three = "xor"; break;
    }
    if (three) {
        *p++ = '\t'; str(three); *p++ = ' '; reg(r); LIT(", "); reg(a); LIT(", "); reg(b2); *p++ = '\n';
        return;
    }
    switch (base) {
    case 0x04: case 0x06: {
        char skip[32], done[32];
        label_uniq("dz", skip); label_uniq("dd", done);
        LIT("\tbeqz "); reg(b2); LIT(", "); str(skip);
        str(base == 0x04 ? "\n\tdivu " : "\n\tremu "); reg(r); LIT(", "); reg(a); LIT(", "); reg(b2);
        LIT("\n\tj "); str(done); *p++ = '\n'; str(skip); LIT(":\n\tli "); reg(r); LIT(", 0\n");
        str(done); LIT(":\n");
        return; }
    case 0x11: LIT("\tsltu "); reg(r); LIT(", "); reg(b2); LIT(", "); reg(a); *p++ = '\n'; return;
    case 0x13: LIT("\tslt "); reg(r); LIT(", "); reg(b2); LIT(", "); reg(a); *p++ = '\n'; return;
    case 0x14: LIT("\txor t6, "); reg(a); LIT(", "); reg(b2); LIT("\n\tseqz "); reg(r); LIT(", t6\n"); return;
    case 0x15: LIT("\tseqz "); reg(a); LIT(", "); reg(a); *p++ = '\n'; return;
    case 0x19: LIT("\tnot "); reg(a); LIT(", "); reg(a); *p++ = '\n'; return;
    case 0x1B: case 0x1C:
        LIT("\tsltiu t6, "); reg(a); LIT(", 64\n\tneg t6, t6\n");
        str(base == 0x1B ? "\tsll " : "\tsrl "); reg(r); LIT(", "); reg(b2); LIT(", "); reg(a);
        LIT("\n\tand "); reg(r); LIT(", "); reg(r); LIT(", t6\n");
        return;
    }
    if (op == 0xE0 || op == 0xE1) {
        LIT("\tmv t4, "); reg(a); str(op == 0xE0 ? "\n\tcall __cdload64\n\tmv " : "\n\tcall __mload64\n\tmv ");
        reg(a); LIT(", t4\n");
    } else if (op == 0xE2) {
        LIT("\tmv t4, "); reg(a); LIT("\n\tmv t5, "); reg(b2); LIT("\n\tcall __mstore64\n");
    } else { fprintf(stderr, "opcode %#lx at 64-bit width\n", (long)op); exit(3); }
    (void)pc;
}
static void instr(i64 pc, i64 op)
{
    i64 h = offset[pc], b = in_of(entry[pc]), at = b + h;
    if (op >= 0x5F && op <= 0x7F) {
        LIT("\tli "); reg(at); LIT(", "); unum((uint64_t)cst[pc]); *p++ = '\n';
    } else if (op >= 0x80 && op <= 0x8F) {
        LIT("\tmv "); reg(at); LIT(", "); reg(at - (op - 0x7F)); *p++ = '\n';
    } else if (op >= 0x90 && op <= 0x9F) {
        i64 a = at - 1, bd = at - 1 - (op - 0x8F);
        LIT("\tmv t6, "); reg(a); LIT("\n\tmv "); reg(a); LIT(", "); reg(bd);
        LIT("\n\tmv "); reg(bd); LIT(", t6\n");
    } else if (op == 0x50 || op == 0x5B) {
    } else if (op == 0x56) {
        i64 dest = cst[before[pc]];
        if (entj[pc] >= 0) enter(pc, dest, entj[pc]);
        else { LIT("\tj "); here(dest); *p++ = '\n'; }
    } else if (op == 0x57) {
        i64 dest = cst[before[pc]];
        if (entj[pc] >= 0) {
            char skip[32];
            label_uniq("stay", skip);
            LIT("\tbeqz "); reg(at - 2); LIT(", "); str(skip); *p++ = '\n';
            enter(pc, dest, entj[pc]);
            str(skip); LIT(":\n");
        } else { LIT("\tbnez "); reg(at - 2); LIT(", "); here(dest); *p++ = '\n'; }
    } else if (op == 0xBC) {
        i64 dest = callsite[pc], i = inputs[dest], k = b + (h - 1) - i;
        if (k < 0) { fprintf(stderr, "call reaches below caller frame\n"); exit(3); }
        call_emit(dest, k, i, net[dest]);
    } else if (op == 0xBF) {
        epilogue();
    } else if (op == 0xF3) {
        LIT("\tmv t4, "); reg(at - 1); LIT("\n\tmv t5, "); reg(at - 2);
        LIT("\n\tbeqz t5, 1f\n\tadd t6, t4, t5\n\taddi t6, t6, 31\n\tsrli t6, t6, 5\n");
        expand("1f");
        LIT("1:\n\tla a0, MEM\n\tadd a0, a0, t4\n\tmv a1, t5\n\tcall __rt_return\n");
    } else if (op == 0xFD) {
        LIT("\tcall __rt_revert\n");
    } else if (op == 0x00) {
        LIT("\tcall __rt_stop\n");
    } else if (op == 0x36) {
        LIT("\tla t6, CALLDATA_LEN\n\tld "); reg(at); LIT(", 0(t6)\n");
    } else
        alu(pc, op, at);
}
static void walk(void)
{
    for (i64 pc = 0; pc < N; pc++) {
        if (!isin[pc] || (careful && entry[pc] == NONE)) continue;
        i64 op = code[pc];
        if ((flags[pc] & 4) && op != 0xBB) { here(pc); LIT(":\n"); }
        if (op == 0xBB) {
            i64 src = FALSE_, off = 0;
            if (pc == 0 && start_enter >= 0) { if (!careful) { src = NONE; off = start_enter; } }
            else {
                i64 s = before[pc];
                if (s >= 0 && entf[s] >= 0 && code[s] != 0x56 && !(careful && entry[s] == NONE)) {
                    src = s; off = entf[s];
                }
            }
            if (src != FALSE_) enter(src, pc, off);
            if (careful) { *p++ = 'C'; num(pc); LIT(":\nK"); num(pc); LIT(":\n"); }
            else {
                *p++ = 'F'; num(pc);
                LIT(":\n\taddi sp, sp, -8\n\tsd ra, 0(sp)\n\taddi s1, s1, 1\n\tli t6, 1024\n"
                    "\tbgtu s1, t6, __trap_depth\n\tli t6, ");
                num(1024 - (inputs[pc] + maxh[pc]));
                LIT("\n\tbgtu s0, t6, C"); num(pc); LIT("\nL"); num(pc); LIT(":\n");
            }
        }
        if (gasof[pc] >= 0) {
            if (careful) { LIT("\tli t6, "); num(1024 - need[pc]); LIT("\n\tbgtu s0, t6, __trap_ovf\n"); }
            LIT("\taddi s2, s2, "); num(-gasof[pc]); LIT("\n\tbltz s2, __trap_gas\n");
        }
        if (op == 0xBB || (flags[pc] & 2)) continue;
        instr(pc, op);
    }
}
static void routines(void)
{
    LIT("__cdload64:\n\taddi sp, sp, -16\n\tsd s2, 0(sp)\n\tsd s3, 8(sp)\n\tla s3, CALLDATA\n"
        "\tla t5, CALLDATA_LEN\n\tld t5, 0(t5)\n\taddi t4, t4, 24\n\tli s2, 0\n");
    for (int b = 0; b < 8; b++) {
        LIT("\tslli s2, s2, 8\n\taddi t6, t4, "); num(b);
        LIT("\n\tbgeu t6, t5, 1f\n\tadd t6, s3, t6\n\tlbu t6, 0(t6)\n\tor s2, s2, t6\n1:\n");
    }
    LIT("\tmv t4, s2\n\tld s2, 0(sp)\n\tld s3, 8(sp)\n\taddi sp, sp, 16\n\tret\n");
    LIT("__mstore64:\n\tli t6, "); num((1 << 20) - 32); LIT("\n\tbgtu t4, t6, __trap_mem\n");
    expand_word();
    LIT("\tla t6, MEM\n\tadd t4, t6, t4\n");
    for (int b = 0; b < 24; b++) { LIT("\tsb zero, "); num(b); LIT("(t4)\n"); }
    for (int b = 0; b < 8; b++) { LIT("\tsrli t6, t5, "); num(8 * (7 - b)); LIT("\n\tsb t6, "); num(24 + b); LIT("(t4)\n"); }
    LIT("\tret\n__mload64:\n\tli t6, "); num((1 << 20) - 32); LIT("\n\tbgtu t4, t6, __trap_mem\n");
    expand_word();
    LIT("\tla t5, MEM\n\tadd t4, t5, t4\n\tli t5, 0\n");
    for (int b = 0; b < 8; b++) { LIT("\tslli t5, t5, 8\n\tlbu t6, "); num(24 + b); LIT("(t4)\n\tor t5, t5, t6\n"); }
    LIT("\tmv t4, t5\n\tret\n");
}
static void traps(void)
{
    static const char *nm[] = {"depth", "ovf", "gas", "mem", "unimp"};
    static const char *msg[] = {"return stack overflow", "stack overflow", "out of gas",
        "memory out of range", "unimplemented in translator subset"};
    for (int i = 0; i < 5; i++) {
        LIT("__trap_"); str(nm[i]); LIT(":\n\tla a0, .Lmsg_"); str(nm[i]); LIT("\n\tcall __rt_trap\n");
    }
    LIT(".section .rodata\n");
    for (int i = 0; i < 5; i++) { LIT(".Lmsg_"); str(nm[i]); LIT(":\n.asciz \""); str(msg[i]); LIT("\"\n"); }
    LIT(".text\n");
}
static size_t translate(void)
{
    p = out; uniq = 0;
    LIT(".text\n.globl evm_entry\nevm_entry:\n\tli s0, 0\n\tli s1, 0\n\tli s2, "); num(gas_limit); LIT("\n\tli tp, 0\n");
    careful = 0; walk();
    careful = 1; walk();
    careful = 0;
    routines();
    traps();
    return p - out;
}
static i64 *arr(FILE *f, size_t n)
{
    i64 *a = malloc(n * sizeof(i64));
    if (fread(a, sizeof(i64), n, f) != n) { fprintf(stderr, "short table\n"); exit(2); }
    return a;
}
int main(int argc, char **argv)
{
    FILE *f = fopen(argv[1], "rb");
    i64 *h = arr(f, 4);
    N = h[0]; gas_limit = h[1]; start_enter = h[2]; maxh_outer = h[3];
    code = arr(f, N); isin = arr(f, N); offset = arr(f, N); entry = arr(f, N); cst = arr(f, N);
    flags = arr(f, N); gasof = arr(f, N); need = arr(f, N); callsite = arr(f, N);
    entj = arr(f, N); entf = arr(f, N); inputs = arr(f, N); net = arr(f, N); maxh = arr(f, N);
    i64 *t = arr(f, 256), *q = arr(f, 256);
    memcpy(twin, t, sizeof twin); memcpy(pops, q, sizeof pops);
    /* derived, as Translator.__init__ derives `before`: the instruction just before each */
    before = malloc(N * sizeof(i64)); size = malloc(N * sizeof(i64));
    i64 prev = -1;
    for (i64 pc = 0; pc < N; pc++) {
        before[pc] = -1;
        if (!isin[pc]) continue;
        size[pc] = code[pc] > 0x5F && code[pc] <= 0x7F ? code[pc] - 0x5E : 1;
        if (prev >= 0 && prev + size[prev] == pc) before[pc] = prev;
        prev = pc;
    }
    out = malloc(4096 + (size_t)N * 1024);
    if (argc < 3) { size_t n = translate(); fwrite(out, 1, n, stdout); return 0; }
    long reps = atol(argv[2]);
    double best = 1e30; size_t n = 0;
    for (int round = 0; round < 7; round++) {
        struct timespec a, b;
        clock_gettime(CLOCK_MONOTONIC, &a);
        for (long r = 0; r < reps; r++) n = translate();
        clock_gettime(CLOCK_MONOTONIC, &b);
        double ns = ((b.tv_sec - a.tv_sec) * 1e9 + (b.tv_nsec - a.tv_nsec)) / reps;
        if (ns < best) best = ns;
    }
    printf("%ld code bytes  %zu bytes of assembly  %.1f ns/translation  %.2f ns/byte\n",
           (long)N, n, best, best / N);
    return 0;
}
