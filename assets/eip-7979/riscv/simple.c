/* The simplest EVM interpreter: the floor of the tables, the simple row.
 *
 * One loop and one switch.  It does what a client must and nothing
 * more: it finds the jump destinations before it starts, and then for
 * each instruction it charges the gas, checks the stack, and checks a
 * jump's destination when the jump is taken.  Words are 256 bits, in
 * four 64-bit limbs (u256.h).  Every other way of running code in
 * these tables is faster than this.
 *
 * It runs the instructions the yul-compiler emits, and EIP-7979's:
 * CALLSUB and RETURNSUB are a push and a pop of the return stack.
 * Anything else is an invalid instruction.  interp.c does the same
 * work, with a jump table in place of the switch, and the 64-bit
 * instructions besides.
 */
typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned char u8;
typedef unsigned __int128 u128;
#include "u256.h"                      /* u256 and its arithmetic */

extern const u8 CODE[];
extern const u64 CODE_LEN;
extern const u8 CALLDATA[];
extern const u64 CALLDATA_LEN;
extern u8 MEM[];
#define MEM_SIZE (1UL << 20)

void __rt_return(const u8 *p, u64 n);
void __rt_stop(void);
void __rt_revert(void);
void __rt_note(u64 v);
void __rt_trap(const char *msg);

#ifdef REPORT_GAS                      /* print the gas used: for the tests */
#define DONE() __rt_note(gas)
#else
#define DONE() ((void)0)
#endif

#define GAS_LIMIT 10000000000UL
#define STACK_LIMIT 1024

static u256 stack[STACK_LIMIT];
static u32 returns[STACK_LIMIT];       /* the return stack */
static u8 is_dest[65536];              /* 1 at each JUMPDEST and CALLDEST */

static const u8 GAS[256] = {
    [0 ... 255] = 3,                   /* PUSH, DUP, SWAP and most others */
    [0x00] = 0, [0x02] = 5, [0x04] = 5, [0x06] = 5, [0x36] = 2, [0x50] = 2,
    [0x56] = 8, [0x57] = 10, [0x5B] = 1, [0x5F] = 2,
    [0xBB] = 1, [0xBC] = 8, [0xBF] = 5, [0xF3] = 0, [0xFD] = 0,
};

static int wide(const u256 *v) { return (v->w[1] | v->w[2] | v->w[3]) != 0; }

void evm_entry(void)
{
    u64 pc = 0, gas = 0, sp = 0, rsp = 0, words = 0;

#define NEED(n) if (sp < (n)) __rt_trap("stack underflow")
#define ROOM()  if (sp >= STACK_LIMIT) __rt_trap("stack overflow")
#define A       stack[sp - 1]          /* the top of the stack */
#define B       stack[sp - 2]          /* the item under it */
#define SMALL(v) (u256){{(v), 0, 0, 0}}
/* Memory up to byte `end`: 3 gas a word, and the square of the words
 * over 512, charged as it grows. */
#define GROW(end) do { u64 w = ((end) + 31) >> 5; if (w > words) { \
    gas += 3 * (w - words) + w * w / 512 - words * words / 512; words = w; \
    if (gas > GAS_LIMIT) __rt_trap("out of gas"); } } while (0)

    /* Before the first instruction: where a jump may land. */
    for (u64 i = 0; i < CODE_LEN; i++) {
        u8 op = CODE[i];
        if (op == 0x5B || op == 0xBB) is_dest[i] = 1;
        if (op >= 0x60 && op <= 0x7F) i += op - 0x5F;      /* skip PUSH data */
    }

    for (;;) {
        if (pc >= CODE_LEN) { DONE(); __rt_stop(); }
        u8 op = CODE[pc++];
        gas += GAS[op];
        if (gas > GAS_LIMIT) __rt_trap("out of gas");

        switch (op) {
        case 0x00: DONE(); __rt_stop();                            /* STOP */

        case 0x01: NEED(2); add256(&B, &A, &B); sp--; break;       /* ADD */
        case 0x02: NEED(2); mul256(&B, &A, &B); sp--; break;       /* MUL */
        case 0x03: NEED(2); sub256(&B, &A, &B); sp--; break;       /* SUB */
        case 0x04: case 0x06: {                                    /* DIV, MOD */
            u256 q, r;
            NEED(2); divmod256(&q, &r, &A, &B);
            B = op == 0x04 ? q : r; sp--; break;
        }

        case 0x10: NEED(2); B = SMALL(lt256(&A, &B)); sp--; break;   /* LT */
        case 0x11: NEED(2); B = SMALL(lt256(&B, &A)); sp--; break;   /* GT */
        case 0x12: NEED(2); B = SMALL(slt256(&A, &B)); sp--; break;  /* SLT */
        case 0x13: NEED(2); B = SMALL(slt256(&B, &A)); sp--; break;  /* SGT */
        case 0x14: NEED(2); sub256(&B, &A, &B);                      /* EQ */
                   B = SMALL(zero256(&B)); sp--; break;
        case 0x15: NEED(1); A = SMALL(zero256(&A)); break;           /* ISZERO */

        case 0x16: NEED(2); for (int i = 0; i < 4; i++) B.w[i] &= A.w[i];
                   sp--; break;                                      /* AND */
        case 0x17: NEED(2); for (int i = 0; i < 4; i++) B.w[i] |= A.w[i];
                   sp--; break;                                      /* OR */
        case 0x18: NEED(2); for (int i = 0; i < 4; i++) B.w[i] ^= A.w[i];
                   sp--; break;                                      /* XOR */
        case 0x19: NEED(1); for (int i = 0; i < 4; i++) A.w[i] = ~A.w[i];
                   break;                                            /* NOT */
        case 0x1B: case 0x1C:                                        /* SHL, SHR */
            NEED(2);
            if (wide(&A) || A.w[0] >= 256) B = SMALL(0);
            else if (op == 0x1B) shl256(&B, &B, A.w[0]);
            else shr256(&B, &B, A.w[0]);
            sp--; break;

        case 0x35: {                                               /* CALLDATALOAD */
            u256 v;
            NEED(1); load_word(&v, CALLDATA, CALLDATA_LEN, &A); A = v; break;
        }
        case 0x36: ROOM(); stack[sp++] = SMALL(CALLDATA_LEN); break; /* CALLDATASIZE */
        case 0x50: NEED(1); sp--; break;                             /* POP */

        case 0x51: case 0x52: {                                    /* MLOAD, MSTORE */
            NEED(op == 0x51 ? 1 : 2);
            if (wide(&A) || A.w[0] + 32 > MEM_SIZE) __rt_trap("memory out of range");
            u64 at = A.w[0];
            GROW(at + 32);
            if (op == 0x51) {
                u256 v, where = SMALL(at);
                load_word(&v, MEM, MEM_SIZE, &where); A = v;
            } else {
                for (int i = 0; i < 32; i++)         /* most significant byte first */
                    MEM[at + i] = (u8)(B.w[3 - i / 8] >> (8 * (7 - i % 8)));
                sp -= 2;
            }
            break;
        }

        case 0x56: case 0x57: {                                    /* JUMP, JUMPI */
            NEED(op == 0x56 ? 1 : 2);
            int taken = op == 0x56 || !zero256(&B);
            if (taken && (wide(&A) || A.w[0] >= CODE_LEN || !is_dest[A.w[0]]))
                __rt_trap("bad jump destination");
            if (taken) pc = A.w[0];
            sp -= op == 0x56 ? 1 : 2; break;
        }
        case 0x5B: case 0xBB: break;                               /* JUMPDEST, CALLDEST */

        case 0x5F ... 0x7F: {                                      /* PUSH0 to PUSH32 */
            u256 v = SMALL(0);
            ROOM();
            for (u64 n = op - 0x5F; n; n--, pc++) {  /* shift in a byte at a time */
                for (int i = 3; i > 0; i--) v.w[i] = v.w[i] << 8 | v.w[i - 1] >> 56;
                v.w[0] = v.w[0] << 8 | (pc < CODE_LEN ? CODE[pc] : 0);
            }
            stack[sp++] = v; break;
        }
        case 0x80 ... 0x8F: {                                      /* DUP1 to DUP16 */
            u64 n = op - 0x7F;
            NEED(n); ROOM(); stack[sp] = stack[sp - n]; sp++; break;
        }
        case 0x90 ... 0x9F: {                                      /* SWAP1 to SWAP16 */
            u64 n = op - 0x8F;
            NEED(n + 1);
            u256 v = A; A = stack[sp - 1 - n]; stack[sp - 1 - n] = v; break;
        }

        case 0xBC:                                                 /* CALLSUB */
            NEED(1);
            /* a CALLDEST that is an instruction: a 0xBB in PUSH data is not */
            if (wide(&A) || A.w[0] >= CODE_LEN || !is_dest[A.w[0]]
                || CODE[A.w[0]] != 0xBB)
                __rt_trap("CALLSUB to non-CALLDEST");
            if (rsp >= STACK_LIMIT) __rt_trap("return stack overflow");
            returns[rsp++] = (u32)pc;                /* the next instruction */
            pc = A.w[0]; sp--; break;
        case 0xBF:                                                 /* RETURNSUB */
            if (!rsp) __rt_trap("return stack underflow");
            pc = returns[--rsp]; break;

        case 0xF3: {                                               /* RETURN */
            NEED(2);
            u64 n = B.w[0];
            if (wide(&A) || A.w[0] + n > MEM_SIZE) __rt_trap("memory out of range");
            if (n) GROW(A.w[0] + n);
            DONE(); __rt_return(MEM + A.w[0], n);
        }
        case 0xFD: __rt_revert();                                  /* REVERT */
        default: __rt_trap("invalid opcode");
        }
    }
}
