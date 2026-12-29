---
title: Frame-Scoped SSTORE Write Firewall
description: Opcode that makes persistent storage slot ranges read-only for descendant call frames; transient storage is unaffected
author: Samuele Martinalli (@bernalli)
discussions-to: https://ethereum-magicians.org/t/new-eip-frame-scoped-sstore-write-firewall-sprotect/31016
status: Draft
type: Standards Track
category: Core
created: 2026-12-24
requires: 214, 1153, 2200, 2929, 6780, 7702
---

## Abstract

This EIP introduces a new opcode, `SPROTECT(first, last)`, that marks the inclusive persistent storage slot interval `[first, last]` of the executing account as read-only for all descendant call frames. Any descendant frame that executes `SSTORE` to a slot inside an inherited interval halts exceptionally, regardless of whether it entered the account via `DELEGATECALL`, `CALLCODE`, or a re-entrant `CALL`.

The declaring frame retains write permission over intervals it declares. Intervals nest monotonically across descendant frames, cannot be removed or narrowed by any opcode, expire automatically when the declaring frame exits (whether via `STOP`, `RETURN`, `REVERT`, or exceptional halt), and are never persisted to the state trie.

Only the protection is short-lived; what it protects is persistent storage. Transient storage is out of scope: `TSTORE` and `TLOAD` behave exactly as before.

## Motivation

`DELEGATECALL` grants called bytecode unrestricted write access to the caller's entire persistent storage. In smart accounts, that storage governs control over the account: owners, signing thresholds, nonces, recovery guardians, module registries, fallback handlers, and proxy implementation pointers. Modern Ethereum account architectures routinely expose this surface:

- **[ERC-7579](./eip-7579.md) modular smart accounts** support a delegatecall execution mode requested by executor modules and extensions.
- **Safe accounts** allow enabled modules to request `DELEGATECALL` operations while keeping owners and module lists in hash-indexed mappings.
- **[EIP-7702](./eip-7702.md) delegated EOAs** execute wallet bytecode directly against the EOA's storage, and that bytecode may delegate further to third-party helpers or batchers.
- **[EIP-8141](./eip-8141.md) (Frame Transactions)** splits transaction validation and execution across distinct top-level transaction frames. A `VERIFY` frame executes with `STATICCALL` semantics and can invoke the `APPROVE` opcode. A `SENDER` frame that delegates to external logic exposes its storage to that logic within the transaction frame.

### Threat model

An honest account contract delegates execution to a third-party module that is buggy, malicious, or compromised. The attacker's objective is to hijack account authority—either permanently or temporarily mid-transaction—by mutating control slots.

### Insufficiency of contract-level guards

Today, an account can read critical slots before a `DELEGATECALL`, read them again afterward, and revert on mismatch. That pre/post snapshot fails against three classes of attacks:

1. **Write, use, restore (signature spoofing).** A malicious module overwrites the owner slot with its own key, calls an external contract that authenticates the account via [ERC-1271](./eip-1271.md) (observing the forged owner), and restores the original owner slot before returning. Pre- and post-call snapshots match identically while external state has already been compromised.
2. **Hash-derived mapping slots.** Accounts such as Safe store owners and installed modules in mappings (`keccak256(key || baseSlot)`). A fixed pre/post slot list cannot enumerate arbitrary keys an attacker might insert.
3. **Re-entrant self-call.** Delegated code executes `CALL` back to `address(this)`. The account observes `msg.sender == address(this)` and authorizes privileged administrative mutations.

Storing snapshots or re-entrancy locks in transient storage ([EIP-1153](./eip-1153.md)) does not close these gaps: delegated code executes in the same storage account and shares transient storage, allowing it to overwrite a `TSTORE` snapshot or clear a `TSTORE` lock before re-entering.

### Scope

`SPROTECT` protects persistent storage integrity and therefore account control. It is **not** a general asset sandbox: delegated code still executes with the account's identity and can transfer ETH, invoke [ERC-20](./eip-20.md) transfers, grant token approvals, or mutate transaction-scoped state such as transient storage (`TSTORE`) and [EIP-8565](./eip-8565.md) vouch state (`VOUCH`, `0xa5`) without mutating protected storage slots.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Definitions

- **Call frame**: A single EVM execution context created by a top-level call, `CALL`, `CALLCODE`, `DELEGATECALL`, `STATICCALL`, `CREATE`, or `CREATE2`. This is distinct from an EIP-8141 *transaction frame*, which initiates a separate top-level call at call depth `0`.
- **Storage account**: The account whose persistent storage a call frame reads and writes (returned by `ADDRESS`).
- **Call depth**: `0` for a top-level call frame; `parent.depth + 1` for any child call frame.
- **Ancestor / Descendant**: Frame `P` is an ancestor of frame `C` if `P` is `C`'s parent or an ancestor of `C`'s parent. A frame is never its own ancestor. `C` is a descendant of `P` if `P` is an ancestor of `C`.

### Parameters

| Constant | Value | Description |
| --- | --- | --- |
| `SPROTECT_OPCODE` | `TBD` | Assigned during inclusion |
| `SPROTECT_GAS` | `100` | Gas cost of `SPROTECT` |
| `MAX_LIVE_RANGES` | `8` | Per-account cap on live intervals |
| `SSTORE_BOUND_SURCHARGE` | `20` | Additional flat gas charged on passing `SSTORE` in a bound frame (`watermark(F) > 0`) |

### Frame-scoped interval table

During execution of a top-level call, `live(A)` denotes the ordered list of intervals declared with storage account `A` by call frames that have not yet exited. Each entry is a pair `(first, last)` of unsigned 256-bit integers with `0 <= first <= last <= 2**256 - 1`. `live` denotes the collection of these lists. They define behavior only: any internal representation that produces the same halts, gas charges and state changes conforms.

- `live` MUST be empty at the start of every top-level call.
- **Frame entry**: when a call frame `F` with storage account `A` is created, before its first instruction executes, record the integer `watermark(F) = len(live(A))`. `watermark(F)` does not change while `F` exists.
- **Binding set**: `bound(F)` denotes the first `watermark(F)` entries of `live(A)`.
- **Frame exit**: when `F` exits, `live(A)` is truncated to length `watermark(F)` (see [Frame exit and `REVERT` rollback](#frame-exit-and-revert-rollback)).

Only the currently executing frame can append, and every frame truncates on exit. `bound(F)` is therefore exactly the set of intervals declared by ancestors of `F` whose storage account is `A`, and it is fixed for the lifetime of `F`.

### `SPROTECT` opcode

| Property | Value |
| --- | --- |
| Stack input 0 (top) | `first` |
| Stack input 1 | `last` |
| Stack output | none |
| Gas cost | `SPROTECT_GAS` |

Executing `SPROTECT` in call frame `F` with storage account `A`:

1. Halt exceptionally if the stack has fewer than 2 items.
2. Pop `first`, then pop `last` (both unsigned 256-bit integers).
3. Charge `SPROTECT_GAS`; halt exceptionally if insufficient gas remains.
4. Halt exceptionally if `first > last` (wrap-around intervals are forbidden).
5. Halt exceptionally if `len(live(A)) >= MAX_LIVE_RANGES`.
6. Append `(first, last)` to `live(A)`.

Bounds are inclusive: `[first, last]` is a closed interval of unsigned 256-bit slot numbers with `first <= last`. `(s, s)` protects the single slot `s`, including `s = 0` and `s = 2**256 - 1`, and `(0, 2**256 - 1)` protects all persistent storage of `A`. An interval never wraps between `2**256 - 1` and `0`, and no bound is adjusted or computed modulo `2**256` by `SPROTECT`: the interval covers slot `0` only if `first == 0`, and slot `2**256 - 1` only if `last == 2**256 - 1`.

Every successful execution of `SPROTECT` consumes one unit of the `MAX_LIVE_RANGES` quota of account `A` until the declaring frame exits, even if the declared interval overlaps or duplicates an existing entry. The quota counts declarations, not distinct slots or merged intervals.

`SPROTECT` reads and writes no account or storage state, and MUST NOT modify `accessed_storage_keys` or `accessed_addresses` ([EIP-2929](./eip-2929.md)).

### `SSTORE` enforcement

When call frame `F` (storage account `A`) executes `SSTORE(slot, value)`:

- If there exists `(first, last)` in `bound(F)` such that `first <= slot <= last`, execution MUST halt exceptionally.
- This rule applies regardless of `value`, including no-op writes where `value` equals the slot's current value.
- The protection check MUST execute **before** loading the slot from state, **before** adding `(A, slot)` to `accessed_storage_keys`, and **before** computing dynamic `SSTORE` gas.
- Relative ordering between the `SPROTECT` check, the static-context check ([EIP-214](./eip-214.md)), and the 2,300-gas stipend check ([EIP-2200](./eip-2200.md)) is unobservable because all three trigger an identical exceptional halt consuming the offending frame's remaining gas.
- A passing `SSTORE` MUST charge `SSTORE_BOUND_SURCHARGE` (`20` gas) in addition to the EIP-2200 and [EIP-2929](./eip-2929.md) gas costs when `watermark(F) > 0`. The surcharge is `0` when `watermark(F) == 0`. Refunds are unchanged.
- If the frame cannot pay the full cost including the surcharge, execution MUST halt out of gas before adding `(A, slot)` to `accessed_storage_keys`.

### Call inheritance and re-entry semantics

| Call opcode in parent `F` | Child storage account | Intervals binding child `C` |
| --- | --- | --- |
| `DELEGATECALL`, `CALLCODE` | Same as parent (`A`) | All entries in `live(A)` when `C` is entered (including `F`'s own declarations) |
| `CALL` to different account `B != A` | `B` | All entries in `live(B)` when `C` is entered (none from `live(A)`) |
| `CALL` re-entering `A` (direct or via `A -> B -> A`) | `A` | All entries in `live(A)` when `C` is entered (intermediate frames of `B` do not interrupt inheritance) |
| `STATICCALL` | Target account | Same inheritance; all `SSTORE` and `TSTORE` already halt under EIP-214 |
| `CREATE`, `CREATE2` | Newly created account | Empty (not bound by creator's intervals) |

### Frame exit and `REVERT` rollback

When any call frame `F` (storage account `A`) exits for any reason—`STOP`, `RETURN`, `REVERT`, or exceptional halt—`live(A)` MUST be truncated to its first `watermark(F)` entries. This removes exactly the entries `F` declared; entries declared by its ancestors remain intact.

Because entries are appended only by the currently active deepest frame and removed unconditionally on frame exit:

1. **Monotonic nesting**: A descendant frame can add intervals for its own descendants, but can never remove or narrow an inherited interval.
2. **Automatic rollback neutrality**: Upon return from any child call (whether success, `REVERT`, or exceptional halt), `live` is identical to its state immediately before the child call.
3. **Storage integrity**: While a frame holds a live interval covering slot `s` across a call, no descendant frame can modify `s` via `SSTORE` or account-level state destruction.

### Interaction with `TSTORE` / `TLOAD` (EIP-1153) and `STATICCALL` (EIP-214)

- **Transient storage (`TSTORE` / `TLOAD`)**: `SPROTECT` governs persistent storage exclusively. `TSTORE` and `TLOAD` operate on a separate transient key space and are **not** restricted by `bound(F)`. If a frame performs `TSTORE` and subsequently halts on a protected `SSTORE`, the `TSTORE` write is rolled back by standard EIP-1153 frame-revert semantics.
- **Static context (`STATICCALL`)**: `SPROTECT` is permitted inside a static call frame with identical gas, operand validation (`first <= last`), `MAX_LIVE_RANGES`, and frame-exit cleanup rules.

### Account-level state and code mutations

If `bound(F)` is non-empty (`watermark(F) > 0`, regardless of which slots are covered), the following opcodes MUST halt exceptionally in `F` before accessing external accounts or mutating state:

- `SELFDESTRUCT`, regardless of whether [EIP-6780](./eip-6780.md) would delete the account in the current transaction.
- `SETSELFDELEGATE`, if [EIP-7851](./eip-7851.md) is active on the network.

Transaction-scoped authorization opcodes such as EIP-8565 `VOUCH` (`0xa5`) are **not** restricted by `SPROTECT`; they do not modify persistent storage or code (see [Security Considerations](#security-considerations)).

### Interaction with EIP-7702

For an externally owned account delegated under EIP-7702, the storage account is the EOA address itself, not the target address holding the delegated bytecode. Two EOAs delegated to the same implementation maintain completely independent `live` tables and independent `MAX_LIVE_RANGES` quotas. EIP-7702 authorization tuples are processed before frame `0` begins, when `live` is empty, and are unaffected by `SPROTECT`.

### Interaction with EIP-8141 (Frame Transactions)

Under EIP-8141, a transaction executes a sequence of distinct top-level transaction frames. Each starts a new top-level EVM call at call depth `0`:

- `live` MUST start empty at the entry of every EIP-8141 transaction frame.
- Intervals declared inside one transaction frame expire when that transaction frame completes and MUST NOT carry over into subsequent transaction frames of the same transaction.

A `VERIFY` frame and its descendants already disallow `SSTORE` under EIP-8141's static execution rules. A `SENDER` frame that needs storage protection declares its own ranges before calling delegated code.

### Interaction with Block Access Lists

If [EIP-7928](./eip-7928.md) is active, `SPROTECT` MUST NOT add entries to the block access list. An `SSTORE` that halts due to `SPROTECT` MUST NOT add the target slot to `storage_reads` or `storage_changes` (prior accesses to the same slot in the transaction remain unaffected).

### Gas Cost Model

| Operation | Gas |
| --- | --- |
| `SPROTECT(first, last)` | `SPROTECT_GAS` (`100`) |
| Frame entry | `0` |
| Frame exit | `0` |
| Passing `SSTORE` surcharge (`watermark(F) == 0`) | `0` |
| Passing `SSTORE` surcharge (`watermark(F) > 0`) | `SSTORE_BOUND_SURCHARGE` (`20`), in addition to EIP-2200 and EIP-2929 gas |
| `SSTORE` halt (protected slot) | All remaining frame gas |

## Rationale

### Frame-scoped vs. transaction-scoped lifetime

| Property | `SPROTECT` (frame-scoped) | Transaction-scoped protocol lock | Contract `TSTORE` lock |
| --- | --- | --- | --- |
| Halts raw `SSTORE` in delegated code | Yes | Yes | No |
| Immune to removal by delegated code | Yes | Yes | No (`TSTORE` overwritable) |
| Declaring frame can update slots after call | Yes | No | Yes |
| Prevents module DoS lock-out of caller | Yes (expires when the frame that executed `SPROTECT` exits) | No (module can lock nonce) | No |
| Independent operations in one tx ([ERC-4337](./eip-4337.md) / EIP-8141) | Yes | No | Contract-dependent |
| Revert rollback mechanism | Free via frame exit | Requires undo journal | EIP-1153 journal |

The DoS lock-out property is decisive: under transaction-scoped locks, a malicious delegate running with the account's identity could lock the account's nonce or execution slots and brick subsequent operations in the same bundle or transaction.

### Opcode vs. precompile

A precompile runs in a child call frame, cannot naturally attach protection to its caller's frame, behaves differently under `CALL` vs. `DELEGATECALL`, and adds ABI memory-encoding and call-dispatch overhead. A native opcode binds the current frame directly.

### Inclusive intervals vs. single-slot opcodes

Single-slot locks (`SLOCK(slot)`) plus whole-storage locks (`SLOCKALL()`) cannot express *"protect all storage (including mappings) except a dedicated scratchpad window `[w0, w1]`"*. Inclusive intervals express this complement in at most two declarations. For a closed window with `w0 <= w1`:

| Window position | Declarations |
| --- | --- |
| `w0 > 0` and `w1 < 2**256 - 1` | `(0, w0 - 1)` and `(w1 + 1, 2**256 - 1)` |
| `w0 = 0` and `w1 < 2**256 - 1` | `(w1 + 1, 2**256 - 1)` only |
| `w0 > 0` and `w1 = 2**256 - 1` | `(0, w0 - 1)` only |
| `w0 = 0` and `w1 = 2**256 - 1` | none |

A side with no slots is omitted, not computed. In unchecked 256-bit arithmetic `0 - 1` is `2**256 - 1` and `(2**256 - 1) + 1` is `0`, so computing the omitted declaration yields `(0, 2**256 - 1)`. That pair satisfies `first <= last`, so `SPROTECT` does not halt: it protects all storage, including the window.

### Constant-time frame transitions

`SPROTECT_GAS` is paid once per declaration, while a warm call can cost as little as 100 gas. Suppose a client rebuilt a merged view of `live(A)` whenever a frame entered or left account `A`. An attacker could declare 8 ranges once (`800` gas at the provisional price) and then loop over cheap nested calls, each forcing 8 entries of work that no opcode paid for. The unpaid work grows with the number of calls, so no fixed `SPROTECT_GAS` would cover it.

The watermark removes this amplification. One stack per account and one integer per declaring frame suffice. A client can read the length on entry and truncate to it on exit. The `revm` v120 `B1` prototype derives the same entry watermark lazily at `SSTORE` and `SELFDESTRUCT`. It saves the pre-declaration length at a frame's first successful `SPROTECT` and truncates on exit only for declaring frames. When the current frame has made no declarations, its account's live entries all came from ancestors, so their count equals the entry watermark. Exit needs no separate rollback journal for `live`. Work that grows with the number of ranges is confined to bounded declaration maintenance, if any, and the `SSTORE` check.

The zero price of frame entry and exit assumes that an implementation does not copy, sort, merge or scan `live(A)` on either transition, and that both take time independent of `len(live(A))`. No consensus test can observe this, so it is implementation guidance rather than part of the specification, but the gas schedule is only sound if it holds.

The alternative is a per-frame surcharge proportional to the number of live ranges. It was rejected because it would make the price of a call depend on its ancestors' declarations, and would charge for work that clients do not need to do.

### Lookup structures

The simplest conforming check is a linear scan of the first `watermark(F)` entries, at most 8 interval tests.

A client can run those tests in parallel by storing the bounds as a structure of arrays. With 8 entries, each 64-bit limb of the `first` or `last` bounds takes 8 lanes of 8 bytes, which is one 64-byte cache line. The check compares `slot` with all 8 lanes using 128-bit or 256-bit SIMD instructions, one limb at a time, and ignores lanes at or above `watermark(F)`. A declaration writes one lane and a frame exit only lowers the length. Both are O(1), and there is no index to sort or prune.

A client can also use binary search without giving up constant-time transitions by keeping one sorted index per account. Any index work that grows with the number of ranges belongs in `SPROTECT`, where it is priced, so `SPROTECT_GAS` has to cover it. The index is a list of disjoint segments, each tagged with the stack position of the earliest declaration covering it:

- **`SPROTECT`** adds segments only for the parts of `[first, last]` that no existing segment covers. Existing segments are never modified.
- **`SSTORE`** finds the segment containing `slot`, if any, and halts if its tag is less than `watermark(F)`.
- **Frame entry** does not touch the index.
- **Frame exit** truncates the stack only. Segments whose tag is at least `len(live(A))` become stale, but they cannot match, because no active frame on `A` has a larger watermark. The next `SPROTECT` on `A` discards them before adding its own.

A binary search over `n` sorted disjoint intervals takes at most `floor(log2(n)) + 1` probes. For 8 intervals that is `floor(log2(8)) + 1 = 4`. Overlapping declarations can split the tagged index into at most `2 * 8 - 1 = 15` segments, for which the bound is also 4. At this size the index is optional, since a scan of 8 entries needs no maintenance.

### Cap of 8 ranges and raw-declaration accounting

Bounding `live(A)` to `MAX_LIVE_RANGES = 8` keeps per-account memory small and caps both the index work of one `SPROTECT` and the lookup work of one `SSTORE`.

An earlier draft used a cap of 64. The cap of 8 bounds the whole lookup to eight interval tests and allows declarations to append without maintaining a sorted index.

The draft prices the remaining bounded lookup at `SSTORE_BOUND_SURCHARGE = 20` for each passing write in a bound frame.

Eight ranges are enough for the layouts this EIP targets. Protecting all storage except one scratchpad window takes at most two declarations, and an account that names its control slots individually can cover separate owner, threshold, nonce, module, fallback handler and implementation slots. Adjacent slots share one range. Accounts that need more can protect a wider interval.

Accounting against raw declarations rather than merged intervals guarantees consensus determinism regardless of whether a client maintains an index or performs a linear scan.

### Cost compared with contract-level snapshots

Guarding `N` persistent slots around one `DELEGATECALL` using EIP-2929 / EIP-1153 primitives alone (excluding stack and loop overhead) costs:

| `N` slots | Memory snapshot (cold / warm) | `TSTORE` snapshot (cold / warm) | `SPROTECT` (1 range/slot) | `SPROTECT` (1 contiguous or full range) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 2,200 / 200 | 2,400 / 400 | 100 | 100 |
| 4 | 8,800 / 800 | 9,600 / 1,600 | 400 | 100 |
| 8 | 17,600 / 1,600 | 19,200 / 3,200 | 800 | 100 |
| 16 | 35,200 / 3,200 | 38,400 / 6,400 | n/a (cap = 8) | 100 |
| 32 | 70,400 / 6,400 | 76,800 / 12,800 | n/a (cap = 8) | 100 |

### Gas calibration and benchmark evidence

The constants are provisional. `SPROTECT_GAS` is modeled on `TSTORE`, since a declaration needs no state access and no rollback journal. The items below have been measured in a single `revm` v120 prototype (Apple M1 Pro, macOS, provisional constants). They have not yet been cross-checked in other production EVM clients (`geth`, `nethermind`, `besu`), which may change the constants.

| Measurement target | Sweep parameters | Question answered |
| --- | --- | --- |
| `SSTORE` hot-path check latency | `k ∈ {0, 1, 2, 3, 4, 6, 8}` active non-overlapping ranges, plus 7 disjoint ranges and one full-range declaration; hit / miss / boundary slots | Does measured throughput meet the harness target, and how does the implied surcharge compare with `20` at the harness reference rate? |
| `SPROTECT` declaration cost | `1, 4, 8` declarations and one full-range declaration on top of 7 live ranges | How does measured declaration cost compare with `100` at the harness reference rate? |
| Frame transition overhead (entry + exit) | Nesting depths `1, 2, 4, 8, 16, 64, 256, 1024`; `0, 2, 4, 8` live ranges | How does transition cost scale with depth and live ranges when `B1` derives the watermark lazily? |
| End-to-end interpreter overhead in `revm` | Full opcode dispatch + storage journal + `SPROTECT` table | Do the provisional constants hold under full execution? |

The prototype scans a bounded range table in structure-of-arrays form. The worst measured `SSTORE` throughput overhead in this suite was `3.89%` for an unbound frame with ranges on another account. The run did not separately benchmark unbound-frame hash-map lookups with live ranges on many distinct protected accounts.

The largest implied surcharge in the harness was `19.18` gas at `k = 2` sequential, using its whole-loop `TSTORE` reference of `0.5000 ns/gas`. Using the standalone warm no-op `SSTORE` opcode rate would imply roughly `1.8–1.9×` as much gas for the same time delta. The `20`-gas surcharge remains provisional.

Userspace micro-benchmarks of the interval table alone can inform data-structure design, but they **do not** substitute for full `revm` execution benchmarks.

### Halting on no-op writes (`new_value == current_value`)

Halting unconditionally on any `SSTORE` into a protected interval makes the firewall check purely a function of the slot and the frame's binding set, requiring zero state reads and ensuring cold slots are never warmed by a blocked write.

### Excluding `TSTORE`

Persistent and transient storage are distinct key spaces. Leaving `TSTORE` unrestricted preserves compatibility with delegated modules that use transient scratchpads or transient callbacks, while making the security boundary explicit: accounts must not rely on `TSTORE` for security invariants against code they `DELEGATECALL`.

### Resetting `live` across EIP-8141 transaction frames

Each EIP-8141 transaction frame starts at call depth `0`. Unlike transient storage (`TSTORE` / `TLOAD`), which is transaction-scoped across EIP-8141 transaction frames, `SPROTECT` ranges remain strictly per-transaction-frame: resetting `live` at transaction-frame boundaries preserves isolation between validation and execution frames and prevents a malicious module called in one frame from restricting later frames in the same transaction.

## Backwards Compatibility

`SPROTECT` will use an unassigned opcode byte. Contracts executing that byte today halt exceptionally. Transactions that never execute `SPROTECT` experience no behavioral or gas-schedule change. Accounts that adopt `SPROTECT` pay `SSTORE_BOUND_SURCHARGE` on passing writes in bound frames. They may also intentionally break legacy delegated modules that mutate protected control slots (such as migration helpers that write implementation or owner slots).

## Test Cases

Unless otherwise noted, account `A` declares ranges in frame depth `0`, and writes occur in a descendant frame.

| # | Scenario | Expected Result |
| ---: | --- | --- |
| 1 | `SPROTECT(10, 20)`; descendant writes slot `10`, `15`, or `20` | Exceptional halt |
| 2 | `SPROTECT(10, 20)`; descendant writes slot `9` or `21` | Success |
| 3 | `SPROTECT(0, 0)` or `SPROTECT(2**256-1, 2**256-1)`; descendant writes endpoint | Exceptional halt |
| 4 | `SPROTECT(0, 2**256-1)`; descendant writes any slot | Exceptional halt |
| 5 | `SPROTECT(first, last)` with `first > last` (e.g. `(1, 0)`, `(2**256-1, 0)`) | `SPROTECT` halts exceptionally; no wrap-around protection added |
| 6 | Fewer than 2 stack items on `SPROTECT` | Exceptional halt |
| 7 | `8` live ranges declared on `A`, then `9`th declaration on `A` | First `8` succeed; `9`th halts exceptionally |
| 8 | Overlapping/duplicate declarations on `A` | Each counts toward `MAX_LIVE_RANGES` |
| 9 | Declaring frame writes protected slot before and after calling descendant | Success |
| 10 | Descendant writes current value to protected slot (no-op `SSTORE`) | Exceptional halt; slot remains cold if previously cold |
| 11 | Descendant reaches `A` via `DELEGATECALL` or `CALLCODE` and writes protected slot | Exceptional halt |
| 12 | Delegated module calls `A` via `CALL` (self-reentry); inner `A` writes protected slot | Exceptional halt |
| 13 | `A` protects `s`, calls `B`, `B` writes its own `s`, then `B` calls `A` which writes `s` | `B`'s write succeeds; inner `A`'s write halts exceptionally |
| 14 | Write→ERC-1271→restore module writes protected owner slot | Halts at first `SSTORE`; external ERC-1271 verifier is never called |
| 15 | Child declares `[30, 40]`, grandchild writes `35` or `15` (parent `[10, 20]`) | Both halt |
| 16 | Child declares `[30, 40]` and exits (`STOP`, `REVERT`, or halt); sibling writes `35` | Success (`15` remains protected) |
| 17 | `SPROTECT` executed in `STATICCALL` | Succeeds; enforces `first <= last`, cap, and frame-exit cleanup |
| 18 | Descendant executes `TSTORE` to a slot inside protected interval | Success (rolled back if frame later halts on protected `SSTORE`) |
| 19 | Descendant executes `SELFDESTRUCT` (or `SETSELFDELEGATE`) while `bound(F)` non-empty | Exceptional halt before accessing beneficiary/target |
| 20 | Two EIP-7702 EOAs share a delegate; EOA 1 protects `s`, EOA 2 writes its own `s` | Success |
| 21 | EIP-8141 tx frame 0 protects `s`; tx frame 1 writes `s` without re-declaring | Success (live ranges reset at each transaction frame) |
| 22 | `SPROTECT(s, s)` on cold slot `s`, followed by `SLOAD(s)` | `SLOAD` charges cold cost (`2,100` gas) |

## Reference Implementation

In the style of the Ethereum Execution Specifications:

```python
MAX_LIVE_RANGES = 8
SPROTECT_GAS = 100  # provisional
SSTORE_BOUND_SURCHARGE = 20


def enter_frame(evm: Evm) -> None:
    """Invoked when a call frame is created, before its first instruction."""
    live = evm.message.tx_env.live_ranges.get(evm.message.current_target, [])
    evm.range_watermark = len(live)


def exit_frame(evm: Evm) -> None:
    """Invoked unconditionally when a call frame exits (STOP, RETURN, REVERT, or halt)."""
    live = evm.message.tx_env.live_ranges.get(evm.message.current_target)
    if live is not None:
        del live[evm.range_watermark:]
        if not live:
            del evm.message.tx_env.live_ranges[evm.message.current_target]


def sprotect(evm: Evm) -> None:
    # STACK
    first = pop(evm.stack)
    last = pop(evm.stack)

    # GAS
    charge_gas(evm, SPROTECT_GAS)

    # OPERATION
    live = evm.message.tx_env.live_ranges.get(evm.message.current_target, ())
    if first > last or len(live) >= MAX_LIVE_RANGES:
        raise ExceptionalHalt
    evm.message.tx_env.live_ranges.setdefault(
        evm.message.current_target, []
    ).append((first, last))

    # PROGRAM COUNTER
    evm.pc += Uint(1)


def is_bound_slot(evm: Evm, slot: U256) -> bool:
    live = evm.message.tx_env.live_ranges.get(evm.message.current_target, [])
    return any(
        first <= slot <= last
        for first, last in live[: evm.range_watermark]
    )


def is_bound_account(evm: Evm) -> bool:
    return evm.range_watermark > 0


# In sstore (after popping operands, before state access or dynamic gas):
#     if is_bound_slot(evm, key):
#         raise ExceptionalHalt
#
# When charging sstore gas (after the stipend check, before warming the slot):
#     if is_bound_account(evm):
#         gas_cost += SSTORE_BOUND_SURCHARGE
#     charge_gas(evm, gas_cost)
#
# In selfdestruct (and setselfdelegate if active, before beneficiary/target access):
#     if is_bound_account(evm):
#         raise ExceptionalHalt
```

Because declarations are only appended by the currently executing deepest frame, all entries of an exiting frame reside contiguously at the tail of the account's stack, from its watermark onward. The linear scan in `is_bound_slot` favors clarity; see [Lookup structures](#lookup-structures) for an indexed equivalent.

## Security Considerations

- **Assets remain exposed.** Delegated code runs as the account and can transfer ETH, move tokens, or grant approvals without touching protected storage. `SPROTECT` protects account authority, not asset custody.
- **Interval coverage is the caller's responsibility.** Protecting only fixed scalar slots leaves mapping and dynamic-array storage writable. Accounts storing authority in mappings should protect `(0, 2**256 - 1)` or exclude only an explicit scratchpad window.
- **`SPROTECT` inside a `DELEGATECALL` helper does not protect the caller.** If an account reaches a helper library or module through `DELEGATECALL` and that helper executes `SPROTECT`, the protection is bound to the helper's call frame and **expires as soon as the helper returns**. The caller's later subcalls can write the slots, and nothing halts to reveal the mistake. Callers MUST execute `SPROTECT` directly in the outer frame whose subsequent subcalls need protection, not in a setup helper reached through `DELEGATECALL`.
- **Unprotected slots are untrusted.** Values read from unprotected slots after a delegated call may have been arbitrarily chosen by the module.
- **Contract creation remains available.** A bound delegate can still execute `CREATE` or `CREATE2`, which increments the account's nonce. This does not violate storage-slot protection: the nonce is an account field rather than a storage slot, and the created account has its own storage. Accounts must not rely on `SPROTECT` to keep their account nonce, or `CREATE` addresses derived from it, unchanged.
- **Transient storage is unprotected.** Security-critical locks, cached authorizations, or snapshots stored in `TSTORE` remain writable by delegated code and must not be trusted across `DELEGATECALL`.
- **Transaction-scoped `VOUCH` is unprotected.** If EIP-8565 is active, `VOUCH` (`0xa5`) operates on transaction-scoped state outside persistent storage and is out of scope of `SPROTECT`, alongside `TSTORE` and direct ERC-20 approvals. Under the signatureless `VOUCH(hash, 1)` semantics proposed in `ethereum/EIPs#13032`, a module invoked via `DELEGATECALL` can execute `VOUCH` as the account and subsequently trigger `ecRecover`-based authorization paths (such as `permit` approvals) without touching any protected storage slot. Gating `VOUCH` under `watermark(F) > 0` is not mandated by this draft and remains an open design option for Core Dev discussion.
- **Transaction approval is unprotected.** EIP-8141 allows delegated code executing in a `VERIFY` frame to invoke the `APPROVE` opcode under that frame's approval rules. Like `VOUCH`, this affects transaction authorization outside persistent storage. Integrations must enforce their approval policy when selecting validation code to delegate to.
- **Packed storage words.** Protection operates at full 32-byte slot granularity. Security-sensitive fields must not share a packed slot with mutable module fields.
- **Upgradeable proxies.** A proxy implementation executes in a descendant frame of the proxy. If the proxy itself protects its implementation slot, legitimate upgrade logic inside the implementation will halt. Protection should be emitted by the implementation around calls to untrusted modules.
- **Gas griefing on halt.** A forbidden `SSTORE` consumes all remaining gas forwarded to the offending frame. Callers that intend to handle a module failure should cap forwarded gas explicitly rather than relying on the 1/64 retention rule.
- **Swallowed inner halts.** A malicious module can catch a halted nested call and return success. Protected storage remains intact, but a successful outer return does not prove no write was attempted.
- **Quota exhaustion within a subtree.** Descendants share the account's `MAX_LIVE_RANGES` quota. A module can fill the remaining quota before re-entering the account, causing a nested `SPROTECT` to halt. This only causes denial of service inside the module's own call subtree and never weakens ancestor protection.
- **EIP-8141 cross-frame boundary.** Ranges expire at the end of each transaction frame. A `SENDER` frame that needs to protect storage during delegated calls must declare its own ranges. EIP-8141's static execution rules already prohibit `SSTORE` in `VERIFY` frames.
- **Future state/code mutation opcodes.** Any future opcode capable of mutating an account's persistent storage or code from within a call frame must enforce the same `bound(F)` check.
- **Cheap-call amplification.** A client that rebuilds, copies, or scans an account's ranges on frame entry or exit lets an attacker pay for 8 declarations once and trigger 8-range work on every cheap nested call. Clients need constant-time transitions such as the watermark (see [Constant-time frame transitions](#constant-time-frame-transitions)). Resolving `live(A)` also needs a lookup that avoids scanning the accounts holding ranges. A hash map keyed by storage account provides expected constant-time lookup.
- **Client resource bounds.** Memory and lookup work are bounded by `MAX_LIVE_RANGES = 8` per account, call depth (`0` to `1024`, so at most `1025` frames), and transaction gas. Clients should skip the account lookup on frame entry while no range is live anywhere, so non-using transactions incur negligible overhead.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
