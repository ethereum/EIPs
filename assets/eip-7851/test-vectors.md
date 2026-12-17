# EIP-7851 test vectors: atomic delegate + sweep

These cases cover the EIP-7851 semantics added in PR 12884: an EIP-7702 authorization installed in the same transaction, a sweep, and `SETSELFDELEGATE` (`0xA7`, access gas 100, write gas 9000). The pending indicator is written when the top-level frame ends and follows normal revert semantics.

Status of each case:

- Cases 1 to 5 have been checked against a small reference model of the `SETSELFDELEGATE` rules and in a local Foundry harness. revm cannot hold `0xef0101` code yet, so that harness models the pending indicator in storage inside the same call tree. It is not a client implementation. The one exception is case 5 with a regular contract (`PUSH20 D, 0xA7`), which also runs on the real EVM and halts there.
- Case 6 is a wallet rule, not consensus. It is listed for information.

Actors: `A` an undelegated EOA (the stealth output) holding value; `D` the initial delegate (a sweep delegate whose code can execute `SETSELFDELEGATE`); `D2` the new delegate; `R` the relayer that sends the type-4 transaction; `T` the sweep destination. `D.sweepAndLock(T, D2, mode)` sweeps A's balance to `T`, then in a sub-call executes `SETSELFDELEGATE(D2)`, then behaves per `mode`.

| # | Case | Transaction | Expected post-state of `A` | Other expectations |
|---|---|---|---|---|
| 1 | atomic success | type 4 from `R`, authorization (A -> D, nonce 0), call `A.sweepAndLock(T, D2, ok)` | code `0xef0101 || D2`; nonce 1 | `T` holds the swept value; receipt status 1 |
| 2 | top-level revert after SETSELFDELEGATE | same, `mode = revert at top level` | code `0xef0100 || D` (authorization survives the revert, as under EIP-7702); nonce 1; no pending indicator | sweep rolled back: `A` keeps its value, `T` unchanged; receipt status 0 |
| 3 | SETSELFDELEGATE inside an intermediate frame that later reverts, outer call succeeds | same; `SETSELFDELEGATE` ends its own frame successfully, the intermediate frame that called it then reverts, the outer call catches that and returns | code `0xef0100 || D` | sweep stays applied; receipt status 1 |
| 4 | two SETSELFDELEGATE in one tx (D2, then D3), both succeed | same, two sub-calls | code `0xef0101 || D3` (last pending wins) | each execution that records a new indicator charges 100 + 9000; recording the same indicator again charges 100 only |
| 5 | account without a delegation indicator | a regular contract executes `0xA7` | code unchanged | exceptional halt of that frame |
| 6 | wallet rule (EIPs PR 12884), not consensus | wallet asked to `SETSELFDELEGATE(D2)` where `D2` authorizes sweeps only by `ecrecover` of the one-time key | wallet refuses to build the transaction | consensus would accept it; with EIP-8151 active the funds could lock, so this case belongs in wallet test suites, not in client state tests |

## Machine readable vectors

`cases.json` holds 15 sub-cases for cases 1 to 5 (case 6 is a wallet rule and stays in the table only), and `schema.json` describes the format. Each sub-case lists the starting code of `A`, the call tree (which frames revert), every `SETSELFDELEGATE` attempt with its expected result and opcode gas (100, or 100 + 9000 for a write), the final code of `A` and whether ECDSA ends up disabled. Gas covers the opcode charge only; a halting attempt also consumes the rest of its frame's gas.

The file is canonical JSON (sorted keys, no timestamps), so regenerating it gives the same bytes. A client or execution-spec-tests filler can read it without any of our code.

## Detector vectors: 0xef0100 and 0xef0101

`detector-cases.json` (format in `detector-schema.json`) has 9 cases for code that inspects another account's code, for example a wallet, a facts lens or a relayer that wants to know whether an address is delegated and whether its ECDSA key still works. EIP-7851 requires `0xef0101 || delegate_address` to execute like `0xef0100 || delegate_address`, and `EXTCODESIZE`, `EXTCODEHASH` and `EXTCODECOPY` see the indicator without following it. A detector written for EIP-7702 that matches only `0xef0100`, or only `keccak256(0xef0100 || D)`, reports an `0xef0101` account as a regular contract.

- d01: `0xef0100 || D`, delegated, ECDSA enabled.
- d02: `0xef0101 || D`, same delegate, delegated, ECDSA disabled. Different code hash from d01.
- d03: `0xef0101 || D2`, the delegate is read from bytes 3 to 22 for both prefixes.
- d04, d05: empty code and a regular contract, not delegated.
- d06 to d09: `0xef0102 || D`, 22 and 24 byte `0xef0101` codes and a bare `0xef01`. These cannot exist in state, and a detector must still reject them (exact length 23, third byte 0x00 or 0x01).

Each case lists the expected kind, prefix, delegate, `ecdsaDisabled`, `EXTCODESIZE`, `EXTCODEHASH` and the first 3 bytes of `EXTCODECOPY`. `ef0100OnlyDetectorAgrees` is false exactly for d02 and d03, so a harness can show that a 0xef0100-only detector fails them. Code hashes were checked with `cast keccak`. A matching Solidity check:

```solidity
function delegation(address a) view returns (bool delegated, bool ecdsaDisabled, address d) {
    bytes memory c = a.code;
    if (c.length != 23 || c[0] != 0xef || c[1] != 0x01 || uint8(c[2]) > 1) return (false, false, address(0));
    assembly { d := shr(96, mload(add(c, 35))) }
    return (true, c[2] == 0x01, d);
}
```


## Case 7: SETSELFDELEGATE in initcode (EIPs PR 12947)

[PR 12947](https://github.com/ethereum/EIPs/pull/12947) lets `SETSELFDELEGATE` run while the account is under construction, so a factory can create an account that starts as an ECDSA-disabled delegation. `factory-cases.json` (format in `factory-schema.json`) has 14 sub-cases for this path. The account is created by the factory `0xfafa...fafa`, with salt 1 for `CREATE2`.

| Sub-case | What happens | Expected |
|---|---|---|
| f01 | `CREATE2`, initcode `PUSH20 D1, SETSELFDELEGATE, STOP` | created, code `0xef0101 || D1` |
| f02 | same initcode with `CREATE` | created, code `0xef0101 || D1` |
| f03, f04 | the initcode reaches `SETSELFDELEGATE` through `DELEGATECALL` or `CALLCODE` | recorded and deposited |
| f05 | D1 recorded through `DELEGATECALL`, then the initcode returns one byte | creation fails as for invalid code |
| f06 | D1 recorded through `DELEGATECALL`, then the initcode reverts | creation fails |
| f07 | the frame that recorded D1 reverts, the initcode catches it and stops | created with empty code |
| f08 | `SETSELFDELEGATE(0)` in initcode | halt, creation fails |
| f09 | `SETSELFDELEGATE` through `STATICCALL` from initcode | halt of that frame, created with empty code |
| f10 | D1 recorded, then D2 | deposited `0xef0101 || D2`, 9100 + 9100 gas |
| f11 | D1 recorded twice | second record 100 gas |
| f12, f13 | the initcode carries a 32-byte public key commitment, two different commitments | two different `CREATE2` addresses |
| f14 | initcode without `SETSELFDELEGATE` that returns runtime code | normal creation |

Status: checked against the reference state machine in `generate_vectors.py` only. revm does not implement `SETSELFDELEGATE`, so these sub-cases have not run on an EVM or a client that implements PR 12947. The `CREATE2` addresses are cross-checked with `cast create2` and with the Solidity formula.

Gas is the opcode charge only (100, or 100 + 9000 for a write). The code deposit cost of the 23 bytes is not included. PR 12947 notes that the write may be charged twice and leaves that open.

## Generator

`generate_vectors.py` (standard library only) regenerates `cases.json` and `factory-cases.json` byte for byte:

```
python3 assets/eip-7851/generate_vectors.py --check
```
