"""Programs the fuzzer found, reduced: each failed in some cell once, or
was declined by one that now takes it.

    python3 fuzz.py regress

runs every one through every cell, as fuzz.py runs a random program.
Each entry: a name, the calldata word, the program, and what was wrong.
"""

CASES = [
    ('an argument already in its register is still read', 7, '''{
    let a := calldataload(0)
    if a {
        a := eq(or(rec2(and(a, 7), a), a), a)
    }
    return(0, 32)
    function rec2(n, x) -> y {
        if iszero(n) { y := x leave }
        y := rec2(sub(n, 1), or(4, and(x, n)))
        y := add(y, rec2(sub(n, 1), x))
    }
}
''',
     '''The JIT's look-ahead missed the read of an argument that was already in
its register, thought the value dead, and did not save it across a call.'''),

    ('a branch on a constant that is true', 7, '''{
    let a := calldataload(0)
    if f0(mload(192), a) {
        let v1_2 := gt(slt(a, f1(a, a)), gt(a, a))
    }
    return(0, 32)
    function f0(p0, p1) -> y {
    }
    function f1(p0, p1) -> y {
    }
}
''',
     '''The ahead-of-time compiler at 64 bits emitted a branch never taken for a
JUMPI whose condition folds to a nonzero constant.'''),

    ('one value as both operands', 7, '''{
    let a := calldataload(0)
    if f0(mload(192), a) {
        let v1_2 := gt(slt(a, f1(a, a)), gt(a, a))
    }
    return(0, 32)
    function f0(p0, p1) -> y {
        let v2_2 := not(xor(xor(p1, p1), p1))
    }
    function f1(p0, p1) -> y {
    }
}
''',
     '''At 256 bits the ahead-of-time compiler lost its second operand when both
were one value in one group, and refused when that group was a loop's.'''),

    ('a loop variable entering with one limb known', 2, '''{
    let v1_1 := mload(32)
    if 257 {
        let v2_2 := sgt(mod(and(xor(0, 0x26c1028f078a16f63a9bc7f9f515f1d980a9291554947cac8ff0c3ca39b1112), 18446744073709551615), and(v1_1, 18446744073709551615)), mload(224))
        v2_2 := sub(0x9882d7ce9956dbc6, slt(not(3), iszero(v1_1)))
    }
    mstore(0, lt(mload(0), f0(257)))
    return(0, 32)
    function f0(p0) -> y {
        for { let i2 := 0 } lt(i2, 4) { i2 := add(i2, 1) } {
        }
    }
}
''',
     '''At 256 bits a group held only the limbs known significant, and the loop
head read all four: the loop ran the wrong number of times.'''),

    ('a value stored while an operation is in hand', 255, '''{
    let a := calldataload(0)
    if mload(128) {
        let v1_2 := eq(gt(eq(a, a), gt(a, a)), div(and(f0(a), 18446744073709551615), and(slt(a, a), 18446744073709551615)))
    }
    return(0, 32)
    function f0(p0) -> y {
        for { let i2 := 0 } lt(i2, 4) { i2 := add(i2, 1) } {
            y := sub(p0, 4)
            mstore(96, sub(div(and(i2, 18446744073709551615), and(0xb9acdc4aa60b1c95, 18446744073709551615)), iszero(p0)))
        }
    }
}
''',
     '''At 256 bits a group evicted during an operation was still listed among
the values that outlive it, and evicted again.'''),

    ('a shift of a value still needed', 1, '''{
    let a := calldataload(0)
    a := shr(a, 5)
    mstore(0, sgt(iszero(a), shr(a, a)))
    return(0, 32)
}
''',
     '''At 256 bits the shift routines wrote over an operand that a later
instruction still read.'''),

    ('two cycles among the arguments of a call', 18446744073709551615, '''{
    let a := calldataload(0)
    let v1_1 := gt(and(not(a), 1), mload(64))
    if f2() {
    }
    if mload(224) {
        for { let i2 := 0 } lt(i2, 2) { i2 := add(i2, 1) } {
            let v3_3 := add(v1_1, f0(i2, sgt(i2, a), sgt(v1_1, a)))
        }
    }
    mstore(0, v1_1)
    return(0, 32)
    function f0(p0, p1, p2) -> y {
        for { let i2 := 0 } lt(i2, 5) { i2 := add(i2, 1) } {
            p2 := or(p1, mload(and(div(and(0xd3737290e912f95c, 18446744073709551615), and(32, 18446744073709551615)), 0xff)))
        }
    }
    function f1(p0, p1) -> y {
        if p0 {
            let v2_3 := sub(0x42d143318699f69fba82ddb559a2097263119285ff9ec25dfd1970d6378c1584, gt(and(p0, p0), f0(0xc378f8253040ec20, p1, 3)))
        }
    }
    function f2() -> y {
        for { let i2 := 0 } lt(i2, 2) { i2 := add(i2, 1) } {
            let v1_3 := f0(f0(f1(0x3397e938fa790db2, 8), f1(i2, i2), f1(i2, i2)), f0(f1(i2, i2), mod(and(i2, 18446744073709551615), and(i2, 18446744073709551615)), i2), iszero(not(0x349387a09e9d255d77fbc46a73dfa8a544d494ccdc86a1d79dbe4282d96f0adc)))
        }
    }
}
''',
     '''The advanced compiler declined the program: moving a call's arguments
to their registers met a second cycle while the scratch register that
breaks a cycle still held a value.  It now takes a free register.'''),

]
