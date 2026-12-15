/* The value instructions of the advanced compiler at 256 bits (opt.py,
 * Opt256), for values too wide for a machine register: each is a
 * call to one of these, on values held in memory.
 * The arithmetic is u256.h's, which the interpreter uses too. */
typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned char u8;
typedef unsigned __int128 u128;

#include "u256.h"

extern const u8 CALLDATA[];
extern const u64 CALLDATA_LEN;

/* The value registers, in memory: the twenty of the compiler's pool,
 * its four scratch registers, and one that is always zero. */
u256 __vreg[25];

static void wide(u256 *r, long v)               /* sign-extended */
{
    r->w[0] = (u64)v;
    r->w[1] = r->w[2] = r->w[3] = v < 0 ? ~0UL : 0;
}

/* Each returns zero if its result fits 64 bits: the compiler then
 * keeps the result in a machine register. */
#define HIGH(r) ((r)->w[1] | (r)->w[2] | (r)->w[3])

u64 __u256_add(u256 *r, const u256 *a, const u256 *b) { add256(r, a, b); return HIGH(r); }
u64 __u256_sub(u256 *r, const u256 *a, const u256 *b) { sub256(r, a, b); return HIGH(r); }
u64 __u256_mul(u256 *r, const u256 *a, const u256 *b) { mul256(r, a, b); return HIGH(r); }
u64 __u256_divu(u256 *r, const u256 *a, const u256 *b)
{
    u256 q, m;
    divmod256(&q, &m, a, b);
    *r = q;
    return HIGH(r);
}
u64 __u256_remu(u256 *r, const u256 *a, const u256 *b)
{
    u256 q, m;
    divmod256(&q, &m, a, b);
    *r = m;
    return HIGH(r);
}
#define EACH(expr) do { u64 x0, x1, x2, x3, i; \
    i = 0; x0 = (expr); i = 1; x1 = (expr); i = 2; x2 = (expr); i = 3; x3 = (expr); \
    r->w[0] = x0; r->w[1] = x1; r->w[2] = x2; r->w[3] = x3; \
    return x1 | x2 | x3; } while (0)
u64 __u256_and(u256 *r, const u256 *a, const u256 *b) { EACH(a->w[i] & b->w[i]); }
u64 __u256_or(u256 *r, const u256 *a, const u256 *b) { EACH(a->w[i] | b->w[i]); }
u64 __u256_xor(u256 *r, const u256 *a, const u256 *b) { EACH(a->w[i] ^ b->w[i]); }
u64 __u256_not(u256 *r, const u256 *a) { EACH(~a->w[i]); }

/* with one operand that fits 64 bits, passed as it is */
u64 __u256_add64(u256 *r, const u256 *a, u64 b)
{
    u64 r0 = a->w[0] + b, c = r0 < b;
    u64 r1 = a->w[1] + c; c = r1 < c;
    u64 r2 = a->w[2] + c; c = r2 < c;
    u64 r3 = a->w[3] + c;
    r->w[0] = r0; r->w[1] = r1; r->w[2] = r2; r->w[3] = r3;
    return r1 | r2 | r3;
}
u64 __u256_sub64(u256 *r, const u256 *a, u64 b)
{
    u64 r0 = a->w[0] - b, c = a->w[0] < b;
    u64 r1 = a->w[1] - c; c = a->w[1] < c;
    u64 r2 = a->w[2] - c; c = a->w[2] < c;
    u64 r3 = a->w[3] - c;
    r->w[0] = r0; r->w[1] = r1; r->w[2] = r2; r->w[3] = r3;
    return r1 | r2 | r3;
}
u64 __u256_mul64(u256 *r, const u256 *a, u64 b) { mul256x64(r, a, b); return HIGH(r); }

/* with a small constant */
u64 __u256_andi(u256 *r, const u256 *a, long c) { u256 t; wide(&t, c); return __u256_and(r, a, &t); }
u64 __u256_ori(u256 *r, const u256 *a, long c) { u256 t; wide(&t, c); return __u256_or(r, a, &t); }
u64 __u256_xori(u256 *r, const u256 *a, long c) { u256 t; wide(&t, c); return __u256_xor(r, a, &t); }

/* shifts: by a constant under 256, or by a value */
u64 __u256_slli(u256 *r, const u256 *a, u64 n) { shl256(r, a, n); return HIGH(r); }
u64 __u256_srli(u256 *r, const u256 *a, u64 n) { shr256(r, a, n); return HIGH(r); }
/* by a constant under 64, and not zero: no limb moves whole */
u64 __u256_sllb(u256 *r, const u256 *a, u64 n)
{
    u64 w0 = a->w[0], w1 = a->w[1], w2 = a->w[2], w3 = a->w[3];
    u64 x1 = w1 << n | w0 >> (64 - n), x2 = w2 << n | w1 >> (64 - n),
        x3 = w3 << n | w2 >> (64 - n);
    r->w[0] = w0 << n; r->w[1] = x1; r->w[2] = x2; r->w[3] = x3;
    return x1 | x2 | x3;
}
u64 __u256_srlb(u256 *r, const u256 *a, u64 n)
{
    u64 w0 = a->w[0], w1 = a->w[1], w2 = a->w[2], w3 = a->w[3];
    u64 x1 = w1 >> n | w2 << (64 - n), x2 = w2 >> n | w3 << (64 - n),
        x3 = w3 >> n;
    r->w[0] = w0 >> n | w1 << (64 - n); r->w[1] = x1; r->w[2] = x2; r->w[3] = x3;
    return x1 | x2 | x3;
}
static int big(const u256 *n) { return (n->w[1] | n->w[2] | n->w[3]) || n->w[0] > 255; }
static u64 none(u256 *r) { r->w[0] = r->w[1] = r->w[2] = r->w[3] = 0; return 0; }
u64 __u256_sll(u256 *r, const u256 *a, const u256 *n)
{
    if (big(n)) return none(r);
    shl256(r, a, n->w[0]);
    return HIGH(r);
}
u64 __u256_srl(u256 *r, const u256 *a, const u256 *n)
{
    if (big(n)) return none(r);
    shr256(r, a, n->w[0]);
    return HIGH(r);
}

/* comparisons: a machine word, one or zero */
long __u256_ltu(const u256 *a, const u256 *b) { return lt256(a, b); }
long __u256_lt(const u256 *a, const u256 *b) { return slt256(a, b); }
long __u256_ltiu(const u256 *a, long c) { u256 t; wide(&t, c); return lt256(a, &t); }
long __u256_lti(const u256 *a, long c) { u256 t; wide(&t, c); return slt256(a, &t); }
long __u256_eq(const u256 *a, const u256 *b)
{
    return !((a->w[0] ^ b->w[0]) | (a->w[1] ^ b->w[1]) |
             (a->w[2] ^ b->w[2]) | (a->w[3] ^ b->w[3]));
}

/* memory and calldata: 32 bytes, big-endian */
static inline u64 be64(const u8 *p)
{
    return (u64)p[0] << 56 | (u64)p[1] << 48 | (u64)p[2] << 40 | (u64)p[3] << 32
         | (u64)p[4] << 24 | (u64)p[5] << 16 | (u64)p[6] << 8 | p[7];
}
static inline void put64(u8 *p, u64 v)
{
    p[0] = v >> 56; p[1] = v >> 48; p[2] = v >> 40; p[3] = v >> 32;
    p[4] = v >> 24; p[5] = v >> 16; p[6] = v >> 8; p[7] = v;
}
u64 __u256_mload(u256 *r, const u8 *p)
{
    r->w[3] = be64(p); r->w[2] = be64(p + 8);
    r->w[1] = be64(p + 16); r->w[0] = be64(p + 24);
    return HIGH(r);
}
void __u256_mstore(u8 *p, const u256 *v)
{
    put64(p, v->w[3]); put64(p + 8, v->w[2]);
    put64(p + 16, v->w[1]); put64(p + 24, v->w[0]);
}
u64 __u256_cdload(u256 *r, const u256 *off)
{
    load_word(r, CALLDATA, CALLDATA_LEN, off);
    return HIGH(r);
}
