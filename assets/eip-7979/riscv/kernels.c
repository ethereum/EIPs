/* The kernels written directly in C, at 64 bits: the `c/64` row.  No EVM
   code and no EVM memory, but the rules a chain would still impose: gas,
   and a limit on the depth of calls.  They are kept as a compiler for a
   chain would keep them, and as this harness's compilers do: one charge
   and one test each time around a loop and at each call that is not
   inlined, and a depth test at each such call.  The amounts charged are
   arbitrary; the count is of the instructions spent charging.

   Built like every other cell: -DKERNEL=n picks the kernel, the count
   comes from the same calldata, and the result goes out through the
   same runtime. */
typedef unsigned long u64;
extern const unsigned char CALLDATA[];
void __rt_return(const unsigned char *p, u64 n);
void __rt_trap(const char *msg) __attribute__((noreturn));

long gas = 10000000000L;
long depth;
#define CHARGE(n) do { if ((gas -= (n)) < 0) __rt_trap("out of gas"); } while (0)
#define ENTER() do { if (++depth > 1024) __rt_trap("call depth"); } while (0)
#define LEAVE() (depth--)

static u64 chain(u64 n)                     /* mul chain */
{
    u64 r = 0;
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        r = r * 31 + i;
    }
    return r;
}

static u64 f0(u64 x) { return x + 1; }      /* call tree */
static u64 f1(u64 x) { return f0(f0(x)); }
static u64 f2(u64 x) { return f1(f1(x)); }
static u64 run(u64 n)
{
    u64 r = 0;
    for (u64 i = 0; i < n; i++) {
        CHARGE(9);
        r += f2(i);
    }
    return r;
}

static u64 mix(u64 n)                       /* xorshift */
{
    u64 x = 0x5851f42d4c957f2dUL;
    for (u64 i = 0; i < n; i++) {
        CHARGE(7);
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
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
        s += gcd(i * i + 1, i * 3 + 7);
    }
    return s;
}

static u64 words[4096];                     /* store and sum */
static u64 sum(u64 n)
{
    u64 s = 0;
    if (n > 4096)
        n = 4096;
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        words[i] = i + 1;
    }
    for (u64 i = 0; i < n; i++) {
        CHARGE(3);
        s += words[i];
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
            x = x & 1 ? 3 * x + 1 : x >> 1;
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
    r = fib(n - 1) + fib(n - 2);
    LEAVE();
    return r;
}

void evm_entry(void)
{
    static u64 (*const kernel[])(u64) = {chain, run, mix, gcds, sum, walks, fib};
    unsigned char out[32] = {0};
    u64 n = 0, r;
    for (int i = 24; i < 32; i++)
        n = n << 8 | CALLDATA[i];
    r = kernel[KERNEL](n);
    for (int i = 0; i < 8; i++)
        out[31 - i] = r >> (8 * i);
    __rt_return(out, 32);
}
