#!/usr/bin/env python3
"""Deterministic generator for the EIP-7851 test vectors in this folder.

Standard library only. Writes canonical JSON (sorted keys, 2-space indent, trailing newline,
no timestamps), so two runs give the same bytes.

  cases.json          cases 1 to 5, the SETSELFDELEGATE rules of ethereum/EIPs PR 12884.
                      Same bytes as the file exported by ts/scripts/export-7851-vectors.ts in
                      siriusthemaster/7702-receive.
  factory-cases.json  case 7, SETSELFDELEGATE in initcode, the factory path of
                      ethereum/EIPs PR 12947 (CREATE, CREATE2, DELEGATECALL and CALLCODE from
                      initcode, returned data, revert, zero delegate, static context).

Both are reference state machines of the spec text, not client implementations.

Usage: python3 generate_vectors.py [--check] [outDir]
  --check  regenerate in memory and fail if cases.json or factory-cases.json in outDir differ.
"""
import json
import os
import sys

ACCESS = 100
WRITE = 9000
ZERO = "0x" + "00" * 20
D0 = "0x" + "d0" * 20
D1 = "0x" + "d1" * 20
D2 = "0x" + "d2" * 20
REGULAR = "0x73" + "d1" * 20 + "a7"  # PUSH20 D1, SETSELFDELEGATE


def indicator(prefix, delegate):
    return "0x" + prefix + delegate[2:].lower()


def is_indicator(code):
    c = code.lower()
    return len(c) == 2 + 46 and (c.startswith("0xef0100") or c.startswith("0xef0101"))


def sd(delegate, static=False):
    o = {"op": "setSelfDelegate", "delegate": delegate}
    if static:
        o["static"] = True
    return o


def frame(reverts, *body):
    return {"op": "frame", "reverts": reverts, "body": list(body)}


class Halt(Exception):
    pass


# ---------------------------------------------------------------- cases 1 to 5

def run_tx(pre_code, body, root_reverts=False):
    code = pre_code.lower()
    state = {"pending": None}
    attempts = []

    def execute(ops):
        for o in ops:
            if o["op"] == "setSelfDelegate":
                d = o["delegate"].lower()
                halt = None
                if o.get("static"):
                    halt = "staticContext"
                elif not is_indicator(code):
                    halt = "notDelegationIndicator"
                elif d == ZERO:
                    halt = "zeroDelegate"
                if halt:
                    attempts.append({"delegate": d, "result": "halt", "haltReason": halt, "gas": ACCESS})
                    raise Halt(halt)
                ind = indicator("ef0101", d)
                cmp = state["pending"] if state["pending"] is not None else code
                gas = ACCESS + (WRITE if ind != cmp else 0)
                state["pending"] = ind
                attempts.append({"delegate": d, "result": "recorded", "gas": gas})
                return "ended"
            saved = state["pending"]
            try:
                if execute(o["body"]) == "done" and o["reverts"]:
                    state["pending"] = saved
            except Halt:
                state["pending"] = saved
        return "done"

    top = "success"
    try:
        if execute(body) == "done" and root_reverts:
            top = "revert"
    except Halt:
        top = "halt"
    written = top == "success" and state["pending"] is not None
    final = state["pending"] if written else code
    return {"topLevel": top, "written": written, "finalCode": final, "observedCodeDuringTx": code,
            "attempts": attempts}


SPEC = {
    "revert": "Pending delegation indicators follow normal EVM revert semantics: if a call frame reverts or halts exceptionally, each account has again the pending delegation indicator, if any, that it had when the frame was entered.",
    "write": "Pending delegation indicators are written when a top-level frame ends without reverting and without an exceptional halt.",
    "replace": "Record indicator as the pending delegation indicator of authority, replacing any recorded before.",
    "gas": "If indicator differs from the pending delegation indicator of authority, or from code if none is pending, charge SETSELFDELEGATE_WRITE_GAS.",
    "ends": "Like RETURN, it ends the current call frame, so it pushes nothing.",
    "halt": "SETSELFDELEGATE must cause an exceptional halt if: static context; code is not a 23-byte delegation indicator starting with 0xef0100 or 0xef0101 (including regular deployed contracts, empty accounts, and accounts under construction); delegate_address == address(0).",
    "atomic": "If the top-level call reverts, the sweep and pending update both roll back, and the account retains the initial 0xef0100 delegation.",
}

CASES = [
    ("c1_basic_ef0100_to_ef0101", "basic", "ECDSA-enabled delegation records ef0101||D1 in a sub-frame, top-level succeeds, write happens.", SPEC["write"], indicator("ef0100", D0), False, [frame(False, sd(D1))]),
    ("c2_topLevelRevert_keepsInitial", "atomic", "Sweep frame records ef0101||D1, top-level frame reverts: nothing written, initial ef0100||D0 kept.", SPEC["atomic"], indicator("ef0100", D0), True, [frame(False, sd(D1))]),
    ("c3a_siblingFrameRevert_keepsEarlierPending", "case3", "Frame A records D1 and exits; sibling frame B records D2 inside a child frame and then reverts; top-level succeeds: D1 is written.", SPEC["revert"], indicator("ef0100", D0), False, [frame(False, sd(D1)), frame(True, frame(False, sd(D2)))]),
    ("c3b_intermediateRevert_discardsInnerPending", "case3", "No earlier pending. Mid frame calls inner frame which records D1; mid then reverts; top-level succeeds: nothing written.", SPEC["revert"], indicator("ef0100", D0), False, [frame(True, frame(False, sd(D1)))]),
    ("c3c_innerHaltCaught_keepsPending", "case3", "Frame A records D1; frame B executes SETSELFDELEGATE(0) which halts, caller continues; top-level succeeds: D1 written.", SPEC["revert"], indicator("ef0100", D0), False, [frame(False, sd(D1)), frame(False, sd(ZERO))]),
    ("c4a_twoSetSelfDelegate_lastWins", "case4", "Two sibling frames record D1 then D2: single write of ef0101||D2, WRITE_GAS charged on both (D2 differs from pending D1).", SPEC["replace"] + " " + SPEC["gas"], indicator("ef0100", D0), False, [frame(False, sd(D1)), frame(False, sd(D2))]),
    ("c4b_sameIndicatorTwice_accessGasOnly", "case4", "D1 recorded twice: second attempt equals pending, so only ACCESS_GAS.", SPEC["gas"], indicator("ef0100", D0), False, [frame(False, sd(D1)), frame(False, sd(D1))]),
    ("c4c_backToCode_stillChargedVsPending", "case4", "Already ef0101||D1. Record D2 (write gas), then D1 again: D1 differs from pending D2, so write gas again even though it equals code; final ef0101||D1.", SPEC["gas"], indicator("ef0101", D1), False, [frame(False, sd(D2)), frame(False, sd(D1))]),
    ("c4d_sameDelegateFromEf0100_isWrite", "case4", "ef0100||D0 recording D0: indicator ef0101||D0 differs from code (prefix), WRITE_GAS charged, ECDSA disabled.", SPEC["gas"], indicator("ef0100", D0), False, [frame(False, sd(D0))]),
    ("c4e_secondOpSameFrameNotExecuted", "case4", "Two SETSELFDELEGATE in the same frame: the first ends the frame, the second never runs; final ef0101||D1.", SPEC["ends"], indicator("ef0100", D0), False, [frame(False, sd(D1), sd(D2))]),
    ("c5a_regularContract_halts", "case5", "Account holds regular deployed code (PUSH20 D1, 0xA7): exceptional halt, code unchanged.", SPEC["halt"], REGULAR, False, [sd(D1)]),
    ("c5b_emptyAccount_halts", "case5", "Account without code: exceptional halt.", SPEC["halt"], "0x", False, [sd(D1)]),
    ("c5c_zeroDelegate_halts", "case5", "Delegated account, delegate_address == 0: exceptional halt (would otherwise restore ECDSA).", SPEC["halt"], indicator("ef0101", D1), False, [sd(ZERO)]),
    ("c5d_staticContext_halts", "case5", "Executed under STATICCALL: exceptional halt.", SPEC["halt"], indicator("ef0100", D0), False, [sd(D1, True)]),
    ("c5e_unknownIndicatorVersion_halts", "case5", "Code 0xef0102||D0 is not an ef0100/ef0101 indicator: exceptional halt.", SPEC["halt"], "0xef0102" + D0[2:], False, [sd(D1)]),
]


def ecdsa_disabled(code):
    return is_indicator(code) and code.lower().startswith("0xef0101")


def build_cases():
    cases = {}
    for cid, group, desc, spec, pre, rr, body in CASES:
        out = run_tx(pre, body, rr)
        exp = dict(out)
        exp["ecdsaDisabled"] = ecdsa_disabled(out["finalCode"])
        exp["totalGas"] = sum(a["gas"] for a in out["attempts"])
        cases[cid] = {"group": group, "description": desc, "spec": spec, "pre": {"code": pre},
                      "tx": {"rootReverts": rr, "body": body}, "expected": exp}
    return {
        "eip": 7851,
        "specSource": "https://github.com/ethereum/EIPs/pull/12884",
        "version": 1,
        "model": "ts/src/eip7851Model.ts (reference state machine, not a client)",
        "note": "Gas is the opcode charge only (ACCESS 100, WRITE 9000); a halting attempt also consumes the rest of its frame's gas. Forge harness cross-checks a subset; revm cannot hold 0xef0101 code, so the Solidity harness keeps written indicators in storage.",
        "cases": cases,
    }


# ---------------------------------------------------------------- keccak-256 (for CREATE2 addresses)

_RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000, 0x000000000000808B,
       0x0000000080000001, 0x8000000080008081, 0x8000000000008009, 0x000000000000008A, 0x0000000000000088,
       0x0000000080008009, 0x000000008000000A, 0x000000008000808B, 0x800000000000008B, 0x8000000000008089,
       0x8000000000008003, 0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
       0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = (1 << 64) - 1


def _rol(x, n):
    return ((x << n) | (x >> (64 - n))) & _M if n else x


def _f(s):
    for rc in _RC:
        c = [s[x][0] ^ s[x][1] ^ s[x][2] ^ s[x][3] ^ s[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        s = [[s[x][y] ^ d[x] for y in range(5)] for x in range(5)]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rol(s[x][y], _ROT[x][y])
        s = [[b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
        s[0][0] ^= rc
    return s


def keccak256(data):
    rate = 136
    data = bytearray(data)
    data.append(0x01)
    while len(data) % rate:
        data.append(0)
    data[-1] |= 0x80
    s = [[0] * 5 for _ in range(5)]
    for off in range(0, len(data), rate):
        for i in range(rate // 8):
            s[i % 5][i // 5] ^= int.from_bytes(data[off + 8 * i: off + 8 * i + 8], "little")
        s = _f(s)
    out = b"".join(s[i % 5][i // 5].to_bytes(8, "little") for i in range(4))
    return out[:32]


def create2_address(sender, salt, initcode):
    h = keccak256(b"\xff" + bytes.fromhex(sender[2:]) + bytes.fromhex(salt[2:]) + keccak256(bytes.fromhex(initcode[2:])))
    return "0x" + h[12:].hex()


# ---------------------------------------------------------------- case 7: SETSELFDELEGATE in initcode (PR 12947)
#
# Initcode ops:
#   {op: setSelfDelegate, delegate, context: initcode | delegatecall | callcode | staticcall, static?}
#       context names how the frame that executes SETSELFDELEGATE was entered from the initcode.
#       initcode, delegatecall and callcode execute as the account under construction;
#       staticcall is a static context.
#   {op: frame, reverts, body}: a sub-frame of the account under construction.
#   {op: return, data}: sets the data the initcode returns.
#   {op: revert}: the initcode reverts.

FSPEC = {
    "allow": "SETSELFDELEGATE must cause an exceptional halt if any of the following hold: Executed in a static context. code is not a 23-byte delegation indicator starting with 0xef0100 or 0xef0101 (including regular deployed contracts and empty accounts), unless code is empty and authority is under construction. delegate_address == address(0).",
    "under": "An account is under construction while the initcode of the CREATE, CREATE2, or contract-creation transaction that creates it executes, including in frames that the initcode enters with DELEGATECALL or CALLCODE.",
    "deposit": "When that initcode completes successfully and an indicator is pending for authority, the creation deposits the pending indicator as code(authority) in place of the returned data, with the code deposit cost of its 23 bytes.",
    "nonempty": "If the returned data is not empty, the creation fails as for invalid code.",
    "revert": "Pending delegation indicators follow normal EVM revert semantics: if a call frame reverts or halts exceptionally, each account has again the pending delegation indicator, if any, that it had when the frame was entered.",
    "create2": "A CREATE2 address commits to the initcode, so a factory that puts the account's public key, or the hash of its signer configuration, into the initcode and writes it to storage there binds the address to that key: nobody can deploy the same address with another key.",
    "once": "Otherwise, let indicator be 0xef0101 || delegate_address. If indicator differs from the pending delegation indicator of authority, or from code if none is pending, charge SETSELFDELEGATE_WRITE_GAS.",
}


def run_creation(body):
    """Run the initcode of one creation. Returns the outcome for the created account."""
    attempts = []
    st = {"pending": None, "returned": "0x", "reverted": False}

    def ssd(o, code_empty_under_construction, static):
        d = o["delegate"].lower()
        halt = None
        if static:
            halt = "staticContext"
        elif not code_empty_under_construction:
            halt = "notDelegationIndicator"
        elif d == ZERO:
            halt = "zeroDelegate"
        if halt:
            attempts.append({"delegate": d, "result": "halt", "haltReason": halt, "gas": ACCESS})
            raise Halt(halt)
        ind = indicator("ef0101", d)
        # code is empty, so with nothing pending the comparison value is empty code
        cmp = st["pending"]
        gas = ACCESS + (WRITE if ind != cmp else 0)
        st["pending"] = ind
        attempts.append({"delegate": d, "result": "recorded", "gas": gas})

    def execute(ops):
        for o in ops:
            op = o["op"]
            if op == "setSelfDelegate":
                ctx = o.get("context", "initcode")
                ssd(o, True, ctx == "staticcall")
                return "ended"
            if op == "return":
                st["returned"] = o["data"]
                return "returned"
            if op == "revert":
                st["reverted"] = True
                return "reverted"
            if op == "frame":
                saved = st["pending"]
                try:
                    r = execute(o["body"])
                    if o["reverts"] and r != "ended":
                        st["pending"] = saved
                except Halt:
                    st["pending"] = saved
                continue
            raise ValueError(op)
        return "done"

    halted = False
    try:
        execute(body)
    except Halt:
        halted = True
    if halted or st["reverted"]:
        result, code = "creationFailed", "0x"
    elif st["pending"] is not None and st["returned"] != "0x":
        result, code = "creationFailed", "0x"
    elif st["pending"] is not None:
        result, code = "created", st["pending"]
    else:
        result, code = "created", st["returned"]
    return {"creation": result, "finalCode": code, "returnedData": st["returned"], "attempts": attempts,
            "totalGas": sum(a["gas"] for a in attempts),
            "ecdsaDisabled": ecdsa_disabled(code)}


def push_initcode(delegate, tail_hex):
    # PUSH20 delegate, SETSELFDELEGATE, then tail
    return "0x73" + delegate[2:] + "a7" + tail_hex


LIB = "0x" + "1b" * 20


def lib_call(opcode_hex, tail_hex):
    # PUSH20 D1, PUSH1 0, PUSH1 0, PUSH1 0, PUSH1 0, PUSH20 LIB, GAS, <opcode>, then tail
    return "0x73" + D1[2:] + "600060006000600073" + LIB[2:] + "5a" + opcode_hex + tail_hex


FACTORY = "0x" + "fa" * 20
SALT = "0x" + "00" * 31 + "01"
PK_COMMIT = keccak256(bytes.fromhex("02" + "11" * 32)).hex()  # stands for the account's public key commitment

F_OK = push_initcode(D1, "00")  # PUSH20 D1, SETSELFDELEGATE, STOP


def fcase(cid, desc, spec, create_op, initcode, body, extra=None):
    c = {"group": "case7", "description": desc, "spec": spec,
         "creation": {"op": create_op, "factory": FACTORY, "initcode": initcode},
         "initcodeBody": body}
    if create_op == "CREATE2":
        c["creation"]["salt"] = SALT
        c["creation"]["create2Address"] = create2_address(FACTORY, SALT, initcode)
    if extra:
        c.update(extra)
    c["expected"] = run_creation(body)
    return cid, c


def build_factory_cases():
    # initcode that embeds a 32-byte commitment and returns nothing: PUSH32 k, PUSH1 0, MSTORE, STOP
    ic_pk = push_initcode(D1, "7f" + PK_COMMIT + "60005200")
    ic_other = push_initcode(D1, "7f" + keccak256(bytes.fromhex("02" + "22" * 32)).hex() + "60005200")
    rows = [
        fcase("f01_create2_initcode_depositsIndicator", "CREATE2 from the factory, initcode PUSH20 D1, SETSELFDELEGATE, STOP: the new account's code is ef0101||D1.",
              FSPEC["allow"] + " " + FSPEC["deposit"], "CREATE2", F_OK, [sd(D1)]),
        fcase("f02_create_initcode_depositsIndicator", "Same initcode deployed with CREATE: same result. A CREATE address does not commit to the initcode.",
              FSPEC["deposit"], "CREATE", F_OK, [sd(D1)]),
        fcase("f03_delegatecallFromInitcode_records", "The initcode DELEGATECALLs a library that executes SETSELFDELEGATE(D1): the account is still under construction, recorded, deposited.",
              FSPEC["under"], "CREATE2", lib_call("f4", "00"), [dict(sd(D1), context="delegatecall")]),
        fcase("f04_callcodeFromInitcode_records", "The initcode CALLCODEs a library that executes SETSELFDELEGATE(D1): recorded and deposited.",
              FSPEC["under"], "CREATE2", lib_call("f2", "00"), [dict(sd(D1), context="callcode")]),
        fcase("f05_nonEmptyReturnedData_creationFails", "The initcode DELEGATECALLs a library that records D1, then the initcode returns one byte: the creation fails as for invalid code, no account.",
              FSPEC["nonempty"], "CREATE2", lib_call("f4", "600060005360016000f3"), [frame(False, dict(sd(D1), context="delegatecall")), {"op": "return", "data": "0x01"}]),
        fcase("f06_initcodeReverts_creationFails", "The initcode DELEGATECALLs a library that records D1, then the initcode reverts: creation fails, pending indicator discarded.",
              FSPEC["revert"], "CREATE2", lib_call("f4", "60006000fd"), [frame(False, dict(sd(D1), context="delegatecall")), {"op": "revert"}]),
        fcase("f07_innerFrameReverts_pendingDiscarded", "A library frame entered by DELEGATECALL records D1 and exits, then the initcode frame that called it reverts and the initcode catches that: nothing pending, the account is created with empty code.",
              FSPEC["revert"], "CREATE2", lib_call("f4", "00"), [frame(True, frame(False, dict(sd(D1), context="delegatecall")))]),
        fcase("f08_zeroDelegate_creationFails", "Initcode executes SETSELFDELEGATE(0): exceptional halt of the initcode, creation fails.",
              FSPEC["allow"], "CREATE2", push_initcode(ZERO, "00"), [sd(ZERO)]),
        fcase("f09_staticcallFromInitcode_halts", "The initcode STATICCALLs a library that executes SETSELFDELEGATE(D1): static context, exceptional halt of that frame; the initcode continues and STOPs, the account is created with empty code.",
              FSPEC["allow"], "CREATE2", lib_call("fa", "00"), [frame(False, dict(sd(D1), context="staticcall"))]),
        fcase("f10_twoRecords_lastWins", "Initcode records D1 in a sub-frame, then D2, and STOPs: the deposited indicator is ef0101||D2. The second record differs from the pending one, so it charges 100 + 9000.",
              FSPEC["once"], "CREATE2", lib_call("f4", "73" + D2[2:] + "a700"), [frame(False, dict(sd(D1), context="delegatecall")), sd(D2)]),
        fcase("f11_sameRecordTwice_accessGasOnly", "Initcode records D1 twice: the second record equals the pending one, so it charges 100 only.",
              FSPEC["once"], "CREATE2", lib_call("f4", "73" + D1[2:] + "a700"), [frame(False, dict(sd(D1), context="delegatecall")), sd(D1)]),
        fcase("f12_create2_pkCommitmentInInitcode_bindsAddress", "The initcode carries a 32-byte commitment to the account's public key. The CREATE2 address commits to the initcode, so another commitment gives another address.",
              FSPEC["create2"], "CREATE2", ic_pk, [sd(D1)], {"publicKeyCommitment": "0x" + PK_COMMIT}),
        fcase("f13_create2_otherPkCommitment_otherAddress", "Same initcode as f12 with a different public key commitment: a different CREATE2 address.",
              FSPEC["create2"], "CREATE2", ic_other, [sd(D1)], {"publicKeyCommitment": "0x" + keccak256(bytes.fromhex("02" + "22" * 32)).hex()}),
        fcase("f14_noSetSelfDelegate_returnedCodeDeployed", "Initcode without SETSELFDELEGATE that returns runtime code: normal creation, the returned code is deployed.",
              FSPEC["deposit"], "CREATE2", "0x6003600c60003960036000f3", [{"op": "return", "data": "0x600160"}]),
    ]
    cases = dict(rows)
    assert cases["f12_create2_pkCommitmentInInitcode_bindsAddress"]["creation"]["create2Address"] != cases["f13_create2_otherPkCommitment_otherAddress"]["creation"]["create2Address"]
    return {
        "eip": 7851,
        "specSource": "https://github.com/ethereum/EIPs/pull/12947",
        "version": 1,
        "model": "generate_vectors.py (reference state machine of the PR 12947 text, not a client)",
        "note": "Case 7: SETSELFDELEGATE in initcode. Gas is the opcode charge only (ACCESS 100, WRITE 9000); the code deposit cost of the 23 bytes is not included, and PR 12947 notes that the write may be charged twice. A halting attempt also consumes the rest of its frame's gas. CREATE2 addresses use keccak256(0xff || factory || salt || keccak256(initcode)).",
        "cases": cases,
    }


def canon(doc):
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def main():
    args = [a for a in sys.argv[1:] if a != "--check"]
    check = "--check" in sys.argv
    out = args[0] if args else os.path.dirname(os.path.abspath(__file__))
    os.makedirs(out, exist_ok=True)
    files = {"cases.json": canon(build_cases()), "factory-cases.json": canon(build_factory_cases())}
    bad = False
    for name, text in files.items():
        path = os.path.join(out, name)
        if check:
            same = os.path.exists(path) and open(path).read() == text
            print(name, "identical" if same else "DIFFERS")
            bad |= not same
        else:
            open(path, "w").write(text)
            print("wrote", path)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
