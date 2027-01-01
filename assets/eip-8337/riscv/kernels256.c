/* The kernels written directly in C, at 256 bits: the `c/256` row.  As
   kernels.c, with the same gas and depth limit, but every value may be
   256 bits wide.

   Each kernel is written twice.  The first is the 64-bit kernel with
   every operation that could pass 64 bits tested: if one does, the run
   is abandoned where it stands and begun again in the second, which
   keeps its values in four limbs (u256.h, the arithmetic the
   interpreter uses).  The gas the first spent is given back, so the
   charges are the second's.

   -DFOUR begins in the second, so that it can be tested where the
   first would not give way.

   A count of iterations or of steps is a machine word in both.  Each
   one charges gas, and the gas runs out long before a word does: a
   count given as more than a word is taken as the greatest word. */
typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned char u8;
typedef unsigned __int128 u128;

#include "u256.h"

extern const unsigned char CALLDATA[];
void __rt_return(const unsigned char *p, u64 n);
void __rt_trap(const char *msg) __attribute__((noreturn));

long gas = 10000000000L;
long depth;
#define CHARGE(n) do { if ((gas -= (n)) < 0) __rt_trap("out of gas"); } while (0)
#define ENTER() do { if (++depth > 1024) __rt_trap("call depth"); } while (0)
#define LEAVE() (depth--)

/* ---- in 64 bits, as long as that holds ---------------------------- */

static void WIDE(void) __attribute__((noreturn, cold));    /* begin again */

static inline u64 add(u64 a, u64 b)
{
    u64 r;
    if (__builtin_add_overflow(a, b, &r))
        WIDE();
    return r;
}
static inline u64 mul(u64 a, u64 b)
{
    u64 r;
    if (__builtin_mul_overflow(a, b, &r))
        WIDE();
    return r;
}
static inline u64 shl(u64 a, unsigned n)
{
    if (a >> (64 - n))
        WIDE();
    return a << n;
}

static u256 words[4096];                    /* store and sum: its memory */

static u64 chain(u64 n)                     /* mul chain */
{
    u64 r = 0;
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        r = add(mul(r, 31), i);
    }
    return r;
}

static u64 f0(u64 x) { return add(x, 1); }  /* call tree */
static u64 f1(u64 x) { return f0(f0(x)); }
static u64 f2(u64 x) { return f1(f1(x)); }
static u64 run(u64 n)
{
    u64 r = 0;
    for (u64 i = 0; i < n; i++) {
        CHARGE(9);
        r = add(r, f2(i));
    }
    return r;
}

static u64 mix(u64 n)                       /* xorshift */
{
    u64 x = 0x5851f42d4c957f2dUL;
    for (u64 i = 0; i < n; i++) {
        CHARGE(7);
        x ^= shl(x, 13);
        x ^= x >> 7;
        x ^= shl(x, 17);
    }
    return x;
}

static u64 gcd(u64 a, u64 b)                /* euclid */
{
    while (b) {
        CHARGE(4);
        u64 t = a % b;
        a = b;
        b = t;
    }
    return a;
}
static u64 gcds(u64 n)
{
    u64 s = 0;
    for (u64 i = 1; i < n; i++) {
        CHARGE(6);
        s = add(s, gcd(add(mul(i, i), 1), add(mul(i, 3), 7)));
    }
    return s;
}

static u64 sum(u64 n)                       /* store and sum */
{
    u64 s = 0;
    if (n > 4096)
        n = 4096;
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        u256 w = {{i + 1, 0, 0, 0}};
        words[i] = w;
    }
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        if (words[i].w[1] | words[i].w[2] | words[i].w[3])
            WIDE();
        s = add(s, words[i].w[0]);
    }
    return s;
}

static u64 walks(u64 n)                     /* state machine */
{
    u64 total = 0;
    for (u64 i = n; i != 0; i--) {
        u64 x = i, s = 0;
        CHARGE(3);
        while (x > 1) {
            CHARGE(4);
            x = x & 1 ? add(mul(x, 3), 1) : x >> 1;
            s++;
        }
        total += s;
    }
    return total;
}

static u64 fib(u64 n)                       /* fibonacci */
{
    u64 r;
    CHARGE(5);
    if (n < 2)
        return n;
    ENTER();
    r = add(fib(n - 1), fib(n - 2));
    LEAVE();
    return r;
}

/* ---- in four limbs ------------------------------------------------ */

static inline u256 lit(u64 x) { u256 v = {{x, 0, 0, 0}}; return v; }
static inline void add64(u256 *r, u64 b)
{
    u64 c = (r->w[0] += b) < b;
    c = (r->w[1] += c) < c;
    c = (r->w[2] += c) < c;
    r->w[3] += c;
}
static inline void shr1(u256 *x)
{
    x->w[0] = x->w[0] >> 1 | x->w[1] << 63;
    x->w[1] = x->w[1] >> 1 | x->w[2] << 63;
    x->w[2] = x->w[2] >> 1 | x->w[3] << 63;
    x->w[3] >>= 1;
}

static u256 chain_w(u64 n)
{
    u256 r = lit(0);
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        mul256x64(&r, &r, 31);
        add64(&r, i);
    }
    return r;
}

static inline void f0_w(u256 *x) { add64(x, 1); }
static inline void f1_w(u256 *x) { f0_w(x); f0_w(x); }
static inline void f2_w(u256 *x) { f1_w(x); f1_w(x); }
static u256 run_w(u64 n)
{
    u256 r = lit(0);
    for (u64 i = 0; i < n; i++) {
        CHARGE(9);
        u256 x = lit(i);
        f2_w(&x);
        add256(&r, &r, &x);
    }
    return r;
}

static u256 mix_w(u64 n)
{
    u64 a = 0x5851f42d4c957f2dUL, b = 0, c = 0, d = 0, t;   /* a the least */
    for (u64 i = 0; i < n; i++) {
        CHARGE(7);
#define XOR_SHL(k) (d ^= d << k | c >> (64 - k), c ^= c << k | b >> (64 - k), \
                    b ^= b << k | a >> (64 - k), a ^= a << k)
        XOR_SHL(13);
        t = a ^ (a >> 7 | b << 57);         /* ^= x >> 7: upward, each limb */
        a = t;                              /* reads the one above as it is */
        t = b ^ (b >> 7 | c << 57);
        b = t;
        t = c ^ (c >> 7 | d << 57);
        c = t;
        d ^= d >> 7;
        XOR_SHL(17);
    }
    u256 x = {{a, b, c, d}};
    return x;
}

static u256 gcd_w(u256 a, u256 b)
{
    u256 q, t;
    while (!zero256(&b)) {
        CHARGE(4);
        divmod256(&q, &t, &a, &b);
        a = b;
        b = t;
    }
    return a;
}
static u256 gcds_w(u64 n)
{
    u256 s = lit(0);
    for (u64 i = 1; i < n; i++) {
        CHARGE(6);
        u256 a = lit(i), b = lit(i);
        mul256x64(&a, &a, i);
        add64(&a, 1);
        mul256x64(&b, &b, 3);
        add64(&b, 7);
        a = gcd_w(a, b);
        add256(&s, &s, &a);
    }
    return s;
}

static u256 sum_w(u64 n)
{
    u256 s = lit(0);
    if (n > 4096)
        n = 4096;
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        words[i] = lit(i);
        add64(&words[i], 1);
    }
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        add256(&s, &s, &words[i]);
    }
    return s;
}

static u256 walks_w(u64 n)
{
    static const u256 one = {{1, 0, 0, 0}};
    u64 total = 0;
    for (u64 i = n; i != 0; i--) {
        u256 x = lit(i);
        u64 s = 0;
        CHARGE(3);
        while (lt256(&one, &x)) {
            CHARGE(4);
            if (x.w[0] & 1) {
                mul256x64(&x, &x, 3);
                add64(&x, 1);
            } else
                shr1(&x);
            s++;
        }
        total += s;
    }
    return lit(total);
}

static u256 fib_w(u64 n)
{
    u256 a, b;
    CHARGE(5);
    if (n < 2)
        return lit(n);
    ENTER();
    a = fib_w(n - 1);
    b = fib_w(n - 2);
    add256(&a, &a, &b);
    LEAVE();
    return a;
}

static u64 count;                           /* the argument */
static long gas0;                           /* and the gas at the start */

static void finish(const u256 *r) __attribute__((noreturn));
static void finish(const u256 *r)
{
    unsigned char out[32];
    for (int i = 0; i < 32; i++)
        out[31 - i] = r->w[i / 8] >> (8 * (i % 8));
    __rt_return(out, 32);
    __rt_trap("returned");
}

static void WIDE(void)
{
    static u256 (*const four[])(u64) = {chain_w, run_w, mix_w, gcds_w, sum_w,
                                        walks_w, fib_w};
    gas = gas0;
    depth = 0;
    u256 r = four[KERNEL](count);
    finish(&r);
}

void evm_entry(void)
{
    static u64 (*const narrow[])(u64) = {chain, run, mix, gcds, sum, walks, fib};
    u256 arg;
    for (int limb = 0; limb < 4; limb++) {
        arg.w[3 - limb] = 0;
        for (int i = 0; i < 8; i++)
            arg.w[3 - limb] = arg.w[3 - limb] << 8 | CALLDATA[8 * limb + i];
    }
    count = arg.w[1] | arg.w[2] | arg.w[3] ? ~0UL : arg.w[0];
    gas0 = gas;
#ifdef FOUR                                 /* to test the second writing */
    WIDE();
#endif
    arg = lit(narrow[KERNEL](count));
    finish(&arg);
}
