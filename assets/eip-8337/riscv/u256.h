/* 256-bit arithmetic, written once: the interpreter (interp.c) uses it
 * in line, and the advanced compiler's 256-bit code calls it through
 * u256.c.  Four 64-bit limbs, little-endian. */
#ifndef U256_H
#define U256_H

typedef struct { u64 w[4]; } u256;     /* little-endian limbs */

/* ---- 256-bit helpers ---------------------------------------------- */

static inline int zero256(const u256 *a)
{
    return !(a->w[0] | a->w[1] | a->w[2] | a->w[3]);
}

static inline int lt256(const u256 *a, const u256 *b)
{
    if (a->w[3] != b->w[3]) return a->w[3] < b->w[3];
    if (a->w[2] != b->w[2]) return a->w[2] < b->w[2];
    if (a->w[1] != b->w[1]) return a->w[1] < b->w[1];
    return a->w[0] < b->w[0];
}

static inline int slt256(const u256 *a, const u256 *b)
{
    u64 sa = a->w[3] >> 63, sb = b->w[3] >> 63;
    if (sa != sb) return sa;
    return lt256(a, b);
}

/* Straight-line: r may be a or b. */
static inline void add256(u256 *r, const u256 *a, const u256 *b)
{
    u64 r0, r1, r2, r3, c, t;
    r0 = a->w[0] + b->w[0]; c = r0 < b->w[0];
    t = a->w[1] + c; c = t < c; r1 = t + b->w[1]; c |= r1 < t;
    t = a->w[2] + c; c = t < c; r2 = t + b->w[2]; c |= r2 < t;
    r3 = a->w[3] + b->w[3] + c;
    r->w[0] = r0; r->w[1] = r1; r->w[2] = r2; r->w[3] = r3;
}

static inline void sub256(u256 *r, const u256 *a, const u256 *b)
{
    u64 r0, r1, r2, r3, c, t;
    r0 = a->w[0] - b->w[0]; c = a->w[0] < b->w[0];
    t = a->w[1] - c; c = a->w[1] < c; r1 = t - b->w[1]; c |= t < b->w[1];
    t = a->w[2] - c; c = a->w[2] < c; r2 = t - b->w[2]; c |= t < b->w[2];
    r3 = a->w[3] - b->w[3] - c;
    r->w[0] = r0; r->w[1] = r1; r->w[2] = r2; r->w[3] = r3;
}

/* a by one limb */
static inline void mul256x64(u256 *r, const u256 *a, u64 m)
{
    u128 t = (u128)a->w[0] * m;
    u64 r0 = (u64)t;
    t = (u128)a->w[1] * m + (u64)(t >> 64);
    u64 r1 = (u64)t;
    t = (u128)a->w[2] * m + (u64)(t >> 64);
    u64 r2 = (u64)t;
    u64 r3 = a->w[3] * m + (u64)(t >> 64);
    r->w[0] = r0; r->w[1] = r1; r->w[2] = r2; r->w[3] = r3;
}

/* The low 256 bits of a * b: by one limb when a factor fits one, the
 * common case; else column by column. */
static inline void mul256(u256 *r, const u256 *a, const u256 *b)
{
    if (!(b->w[1] | b->w[2] | b->w[3])) { mul256x64(r, a, b->w[0]); return; }
    if (!(a->w[1] | a->w[2] | a->w[3])) { mul256x64(r, b, a->w[0]); return; }
    u64 a0 = a->w[0], a1 = a->w[1], a2 = a->w[2], a3 = a->w[3];
    u64 b0 = b->w[0], b1 = b->w[1], b2 = b->w[2], b3 = b->w[3];
    u128 p = (u128)a0 * b0, q = (u128)a0 * b1, s = (u128)a1 * b0;
    u128 t = (p >> 64) + (u64)q + (u64)s;
    u64 r0 = (u64)p, r1 = (u64)t;
    u128 c = (t >> 64) + (q >> 64) + (s >> 64);
    p = (u128)a0 * b2; q = (u128)a1 * b1; s = (u128)a2 * b0;
    t = (u128)(u64)c + (u64)p + (u64)q + (u64)s;
    u64 r2 = (u64)t;
    u64 r3 = (u64)(t >> 64) + (u64)(c >> 64) + (u64)(p >> 64)
           + (u64)(q >> 64) + (u64)(s >> 64)
           + a0 * b3 + a1 * b2 + a2 * b1 + a3 * b0;
    r->w[0] = r0; r->w[1] = r1; r->w[2] = r2; r->w[3] = r3;
}

/* Shifts by s: nothing is left at 256 or more. */
static inline void shl256(u256 *r, const u256 *a, u64 s)
{
    u64 w0 = a->w[0], w1 = a->w[1], w2 = a->w[2], w3 = a->w[3];
    u64 bit = s & 63, back = (64 - bit) & 63, m = bit ? ~0UL : 0;
    u64 x0 = w0 << bit, x1 = w1 << bit | (w0 >> back & m),
        x2 = w2 << bit | (w1 >> back & m), x3 = w3 << bit | (w2 >> back & m);
    switch (s >> 6) {
    case 0: break;
    case 1: x3 = x2; x2 = x1; x1 = x0; x0 = 0; break;
    case 2: x3 = x1; x2 = x0; x1 = x0 = 0; break;
    case 3: x3 = x0; x2 = x1 = x0 = 0; break;
    default: x3 = x2 = x1 = x0 = 0;
    }
    r->w[0] = x0; r->w[1] = x1; r->w[2] = x2; r->w[3] = x3;
}

static inline void shr256(u256 *r, const u256 *a, u64 s)
{
    u64 w0 = a->w[0], w1 = a->w[1], w2 = a->w[2], w3 = a->w[3];
    u64 bit = s & 63, back = (64 - bit) & 63, m = bit ? ~0UL : 0;
    u64 x3 = w3 >> bit, x2 = w2 >> bit | (w3 << back & m),
        x1 = w1 >> bit | (w2 << back & m), x0 = w0 >> bit | (w1 << back & m);
    switch (s >> 6) {
    case 0: break;
    case 1: x0 = x1; x1 = x2; x2 = x3; x3 = 0; break;
    case 2: x0 = x2; x1 = x3; x2 = x3 = 0; break;
    case 3: x0 = x3; x1 = x2 = x3 = 0; break;
    default: x0 = x1 = x2 = x3 = 0;
    }
    r->w[0] = x0; r->w[1] = x1; r->w[2] = x2; r->w[3] = x3;
}

/* Long division: fast path when both operands fit one limb (the
 * common case on mainnet), 256-step shift-subtract otherwise. */
static void divmod256(u256 *q, u256 *rem, const u256 *a, const u256 *b)
{
    static const u256 z = {{0, 0, 0, 0}};
    if (zero256(b)) { *q = z; *rem = z; return; }
    if (!(a->w[1] | a->w[2] | a->w[3] | b->w[1] | b->w[2] | b->w[3])) {
        *q = z; *rem = z;
        q->w[0] = a->w[0] / b->w[0];
        rem->w[0] = a->w[0] % b->w[0];
        return;
    }
    u256 r = z, qq = z;
    for (int i = 255; i >= 0; i--) {
        shl256(&r, &r, 1);
        r.w[0] |= (a->w[i >> 6] >> (i & 63)) & 1;
        if (!lt256(&r, b)) {
            sub256(&r, &r, b);
            qq.w[i >> 6] |= 1UL << (i & 63);
        }
    }
    *q = qq; *rem = r;
}

/* ---- memory and calldata (big-endian words) ------------------------ */

static inline void load_word(u256 *r, const u8 *base, u64 len,
                             const u256 *idx)
{
    u64 i = idx->w[0];
    int far = (idx->w[1] | idx->w[2] | idx->w[3]) != 0;
    for (int limb = 3; limb >= 0; limb--) {
        u64 v = 0;
        for (int b = 0; b < 8; b++) {
            u64 at = i + (3 - limb) * 8 + b;
            v = (v << 8) | ((!far && at < len) ? base[at] : 0);
        }
        r->w[limb] = v;
    }
}

#endif
