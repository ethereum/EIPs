# EIP-7851 test vectors: atomic delegate + sweep

These cases cover the EIP-7851 semantics added in PR 12884: an EIP-7702 authorization installed in the same transaction, a sweep, and `SETSELFDELEGATE` (`0xA7`, access gas 100, write gas 9000). The pending indicator is written when the top-level frame ends and follows normal revert semantics.

Status of each case:

- Cases 1 to 5 have been checked against a small reference model of the `SETSELFDELEGATE` rules and in a local Foundry harness. revm cannot hold `0xef0101` code yet, so that harness models the pending indicator in storage inside the same call tree. It is not a client implementation. The one exception is case 5 with a regular contract (`PUSH20 D, 0xA7`), which also runs on the real EVM and halts there.
- Case 6 is a wallet rule, not consensus. It is listed for information.

Actors: `A` an undelegated EOA (the stealth output) holding value; `D` the initial delegate (a sweep delegate whose code can execute `SETSELFDELEGATE`); `D2` the new delegate; `R` the relayer that sends the type-4 transaction; `T` the sweep destination. `D.sweepAndLock(T, D2, mode)` sweeps A's balance to `T`, then in a sub-call executes `SETSELFDELEGATE(D2)`, then behaves per `mode`.

| # | Case | Transaction | Expected post-state of `A` | Other expectations |
|---|---|---|---|---|
| 1 | atomic success | type 4 from `R`, authorization (A -> D, nonce 0), call `A.sweepAndLock(T, D2, ok)` | code `0xef0101 \|\| D2`; nonce 1 | `T` holds the swept value; receipt status 1 |
| 2 | top-level revert after SETSELFDELEGATE | same, `mode = revert at top level` | code `0xef0100 \|\| D` (authorization survives the revert, as under EIP-7702); nonce 1; no pending indicator | sweep rolled back: `A` keeps its value, `T` unchanged; receipt status 0 |
| 3 | SETSELFDELEGATE inside an intermediate frame that later reverts, outer call succeeds | same; `SETSELFDELEGATE` ends its own frame successfully, the intermediate frame that called it then reverts, the outer call catches that and returns | code `0xef0100 \|\| D` | sweep stays applied; receipt status 1 |
| 4 | two SETSELFDELEGATE in one tx (D2, then D3), both succeed | same, two sub-calls | code `0xef0101 \|\| D3` (last pending wins) | each execution that records a new indicator charges 100 + 9000; recording the same indicator again charges 100 only |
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

