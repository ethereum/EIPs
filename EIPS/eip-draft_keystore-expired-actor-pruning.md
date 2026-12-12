---
eip: TBD
title: Keystore Expired Actor Pruning
description: Consensus garbage-collection of expired EIP-8130 actors via a seeded sweep of the Keystore storage trie, with no layout change
author: Chris Hunter (@chunter-cb) <chris.hunter@coinbase.com>
discussions-to: TBD
status: Draft
type: Standards Track
category: Core
created: 2026-08-23
requires: 8130
---

## Abstract

This proposal reclaims the storage that expired [EIP-8130](./eip-8130.md) actors leave behind. Each
block, the protocol walks a bounded number of leaves (`MAX_ACTOR_CHECKS_PER_BLOCK`) of the Keystore's
storage trie, starting from a **deterministic pseudo-random** position seeded by the block, and
deletes any leaf holding an expired actor. Every EIP-8130 actor is a single self-describing storage
word, so the decision is made from the leaf value alone and the deletion addresses the leaf by its
trie key: no preimage, no index, and no change to the Keystore layout. The sweep works on the current
hexary Merkle Patricia Trie and on any future state tree.

Deletion is sound because an expired actor authorizes nothing: EIP-8130 validation treats an expired
actor, a revoked actor, and one that was never created identically, all returning *unauthorized*.
Reaping maps "expired" onto "never-created" while returning state that short-lived actors (session
keys, subscriptions, JIT grants) would otherwise leave in the trie forever. The sweep is
**best-effort**: authorization never depends on a record having been reaped, so the per-block work is
a hard bound, not a correctness parameter.

## Motivation

EIP-8130 authorizes an actor by writing one `actor_config` slot, and an actor MAY carry an `expiry`.
After `expiry` the actor can no longer authenticate, but its slot is never reclaimed: EIP-8130
deletes it only on an explicit revocation, which needs `CONFIG` authority and a transaction no
account will send for a key it already considers dead. Session keys, subscription keys, and JIT grants
are exactly the actors that carry a short `expiry` and are expected in volume; each leaves a permanent
slot. That is unbounded state growth for authority that no longer exists.

Two properties of EIP-8130 make consensus cleanup uniquely safe here, unlike arbitrary contract
storage:

- **One place, protocol-defined.** Authority lives in a flat `actor_config` slot the protocol reads
  directly, and the liveness rule (`expiry == 0 || now <= expiry`) is part of the protocol, so
  "expired" is well-defined for every account without executing wallet code.
- **Expired, revoked, and never-created are indistinguishable** to authorization. An `actor_config`
  read resolves to *unauthorized* in all three cases, so deleting an expired record changes no
  authorization result.

## Specification

The key words "MUST", "MUST NOT", "SHOULD", "SHOULD NOT", and "MAY" in this document are to be
interpreted as described in RFC 2119 and RFC 8174.

### Why not a scan or an index

The Keystore holds no on-chain actor enumeration (EIP-8130 enumerates via logs, off-chain), and
storage keys are hashed into the trie, so records have no expiry order and cannot be range-queried by
expiry. A full scan is O(all Keystore state) per block; a maintained expiry index adds one persistent
entry per live expiring actor, which is state added to remove state, carried for the actor's whole
life (an actor may expire years out). This EIP instead samples existing leaves with a bounded,
deterministic walk and keeps **zero** persistent bookkeeping beyond an optional single cursor word.

### The Pruned Domain

The sweep walks only the storage trie of `KEYSTORE_ADDRESS`. This EIP targets the EIP-8130 Keystore
layout in which every actor, including a policy grant (a zero-scope actor), is one word, so the
Keystore's storage is exactly two mappings of single 32-byte words. EIP-8130 packs each word from its
least-significant end; bit ranges refer to the stored value as a `uint256`:

```
_actors[actorId][account]   authenticator: bits 0..159    expiry: bits 160..207
                            scope:         bits 208..215  reserved: bits 216..255
_accountState[account]      multichainSequence: bits 0..63    localSequence: bits 64..127
                            flags:              bits 128..135 reserved:      bits 136..255
```

Bits 160..207 of an `actor_config` word are its `expiry`. Bits 160..207 of an account-state word fall
inside its `reserved` region, which EIP-8130 requires to be zero.

This EIP adds one normative constraint: **every word in the storage of `KEYSTORE_ADDRESS` that is not
an `actor_config` MUST have bits 160..207 equal to zero.** EIP-8130 already satisfies it. Any future
Keystore field MUST respect it, and any structure that cannot (for example a sweep cursor, whose value
is a full-entropy trie key) MUST live outside `KEYSTORE_ADDRESS`.

### Record Identification

A trie walk yields a leaf's value and its hashed key, not the `(actorId, account)` preimage. The
reaper therefore decides from the value alone. For a leaf with value `w` (as a `uint256`):

```
authenticator(w) = w & (2**160 - 1)
expiry(w)        = (w >> 160) & (2**48 - 1)

reapable(w)      = authenticator(w) != 0  and  expiry(w) != 0  and  block.timestamp > expiry(w)
```

The decision is exact:

- An `actor_config` word encodes its actor's liveness directly, so `reapable` is true exactly when
  the actor is expired, whatever its scope (keys and policy grants alike).
- Every other word has `expiry(w) == 0` by the domain constraint, so it is never reaped. This covers
  account-state words, including accounts with only sequences or flags set.
- Non-expiring actors (`expiry == 0`) are never reaped.

No marker bit, type tag, or alignment is needed, because every record kind in the domain is one word
and the only kind that can be expired carries its expiry at a position every other kind keeps zero.

### Reaping a Record

Reaping a leaf deletes it from the storage trie of `KEYSTORE_ADDRESS` at its trie key. This is
equivalent to setting the underlying slot to zero. Because each actor is exactly one word, the leaf is
the whole record: there are no sibling words to locate, so no preimage is required. Reaping is
protocol work performed outside the EVM: it charges no gas, yields no refund, and emits no log.

### Deterministic Seeded Sweep

During each block's processing, after all transactions, the protocol runs the sweep:

1. Derive a start key from the block:
   `start_key = keccak256(SWEEP_DOMAIN ‖ block.prevRandao ‖ block.number)`. The walk begins at the
   first existing leaf whose trie key is `>= start_key`, wrapping cyclically to the smallest key at
   the end of the key space. Using a key, not an ordinal `seed mod M`, means the sweep needs no record
   count `M` and has no empty-domain edge case.
2. Visit up to `MAX_ACTOR_CHECKS_PER_BLOCK` leaves in **trie-key order** from the start (sequential
   and cyclic, so the touched set is one contiguous key window: cheap to iterate in database order
   and provable as one range proof).
3. Reap each visited leaf for which `reapable` holds; skip the rest.

The sweep MUST NOT touch any account other than `KEYSTORE_ADDRESS`. It is deterministic: every node
replaying the block reproduces the identical start key, window, and reaped set.

A chain MAY maintain a single global cursor `sweep_next`, the last trie key reached (one word, O(1)
chain state, not per-actor, stored outside `KEYSTORE_ADDRESS`), and start each block's window there
instead of reseeding. A key-space cursor advances monotonically and does not drift as records are
inserted or deleted, giving gapless coverage. Chains whose `block.prevRandao` (or equivalent per-block
entropy) is weak or operator-controlled, as on many L2 sequencers, MUST use the cursor: with a static
seed the start key is identical every block and the walk never advances past its first window. Where
per-block entropy is strong, the cursor is optional and the per-block seed makes the walk stateless.

The per-block cost is bounded **work**, not only witness: up to `MAX_ACTOR_CHECKS_PER_BLOCK` leaf
visits and up to `clears_per_block` leaf deletions every block, unpriced protocol work each node
performs during block processing. `n` MUST be sized to this as well as to the witness (see
[Coverage and Tuning](#coverage-and-tuning)).

### Client Implementation Notes

The sweep is defined on the storage trie, which every client can iterate in hashed-key order. Clients
that additionally key their flat state by unhashed slot (rather than by hashed slot) need the slot for
each reaped leaf in order to delete the flat entry. Such clients SHOULD maintain a hashed-to-unhashed
slot index for `KEYSTORE_ADDRESS` only. Every Keystore slot is written through an EVM `SSTORE` with
its unhashed key, so the index can be populated at write time, and its size is bounded by the live
Keystore slot count. Clients that key flat state by hashed slot need nothing extra.

### Constants

| Name | Value | Comment |
| ---- | ----- | ------- |
| `MAX_ACTOR_CHECKS_PER_BLOCK` | chain parameter (see [Coverage and Tuning](#coverage-and-tuning)); `0` disables the sweep | Leaves visited per block. Bounds reaper work and witness per block; **not** a correctness parameter |
| `SWEEP_DOMAIN` | ASCII `"KEYSTORE_ACTOR_SWEEP"` | Domain separator for the seed |

Under the [EIP-8130](./eip-8130.md) L1 profile, `MAX_ACTOR_CHECKS_PER_BLOCK` is a protocol constant;
under the L2 profile it is a chain-configurable parameter, like the intrinsic-gas schedule.

### Coverage and Tuning

Let `n = MAX_ACTOR_CHECKS_PER_BLOCK`, `M` the number of leaves in the Keystore storage trie, `p` the
expired fraction of `M`, and `E` the number of actors entering expiry per block. Then:

```
// full-sweep length (every leaf visited once)
blocks_per_sweep          = ceil(M / n)                 // with the O(1) global cursor
blocks_per_sweep (seeded) ≈ (M / n) * ln(M / n)         // stateless reseed; coupon-collector factor

reclaim_latency (worst)   = blocks_per_sweep            // ~half on average
clears_per_block          = n * p
standing_dead (steady)    ≈ E * M / n                   // dead records not yet reclaimed

// to bound a full sweep to T blocks:
n >= M / T
```

`n` is chosen from the work and witness budget, then `T = M / n` is the resulting sweep period. Leaf
keys are `keccak`-scattered, so a window of `n` leaves costs about `n` leaf openings; the window being
one contiguous key range lets its proof share upper internal trie nodes, which is a modest constant
factor. A large `n` fits an L2's budget comfortably but may be too heavy for L1, so L1 will run a
smaller `n` (longer `T`) than an L2.

**Worked example.** `M = 100,000,000`, 12-second blocks, global cursor:

| `n` | `blocks_per_sweep` | wall-clock per sweep |
| --- | --- | --- |
| 1,000 | 100,000 | ~13.9 days |
| 10,000 | 10,000 | ~1.4 days |
| 100,000 | 1,000 | ~3.3 hours |

A daily full sweep of 100M leaves needs `n >= 100M / 7200 ≈ 13,889`, which suits an L2 far better than
L1. Stateless reseed (no cursor) multiplies the sweep length by `ln(M/n)` (~9× at `n = 10,000`), the
price of holding zero state.

## Rationale

**Best-effort is the enabling property.** Authorization correctness never depends on a record having
been reaped: an expired actor is *unauthorized* whether or not its slot still exists. So `n` can be a
hard per-block bound, the sweep can lag during expiration spikes, and it can take many blocks. None of
this touches validity, which is what lets the mechanism be bounded and cheap.

**Single-word records make the value self-describing.** An earlier design of this EIP targeted an
actor record spread over three words (configuration, policy manager, policy commitment). Reaping that
record meant addressing words the walk had not visited, which on the hexary trie requires the slot
preimage, so it needed a state tree that groups adjacent slots, plus alignment and a marker bit to
keep the full-entropy commitment from being misread. EIP-8130 now represents a policy grant as an
ordinary zero-scope actor whose `actorId` commits to the policy, so every actor is one word, and that
whole apparatus falls away: the visited leaf is the record, and its value states whether it is
expired. Expiring policy grants are reclaimed by the same rule as expiring keys.

**No marker bit.** The account-state word keeps its bits 160..207 zero, so it can never satisfy
`expiry != 0`. Reusing an existing zero invariant avoids repurposing a reserved bit and leaves the
EIP-8130 layout untouched.

**No launch coupling.** Because the layout is unchanged, a chain MAY activate the sweep at any fork
after EIP-8130, and MAY tune or disable it later, with no migration.

**Deterministic pseudo-random.** Consensus cannot be truly random. Seeding from `prevRandao` makes
every node reap the same set. A proposer can grind RANDAO, but since only already-expired
(unauthorized) records are ever deleted, grinding can at most *avoid* cleaning, which griefs
reclamation but never security.

**Sequential window, not random probes.** Independent random probes are coupon-collector
(`~(M/n)·ln M` to cover everything) and cause random I/O and `n` unrelated proofs. A sequential window
from a seeded start covers the trie in `M/n` with a key-space cursor and iterates the database in key
order, and its proof is one contiguous key range.

**No stored index.** An expiry index would carry one entry per live expiring actor for that actor's
whole life, including far-future expiries, adding the very state this EIP removes. Sampling existing
leaves needs nothing persistent (or one global cursor word, at chain option).

## Backwards Compatibility

This EIP changes no EIP-8130 storage layout, encoding, or authorization rule, and requires no
migration. It is a consensus change to block processing: from activation, nodes delete reapable
Keystore leaves during each block. A chain that sets `MAX_ACTOR_CHECKS_PER_BLOCK` to `0` never reaps.

An expired actor behaves identically for authorization before and after it is reaped. After reaping,
its slot reads as empty, which is observable only to later Keystore writes for the same
`(actorId, account)`:

- A later revocation finds no stored actor, so it emits no `ActorRevoked` log and performs no clear.
- A later authorization writes a fresh slot rather than overwriting an existing one, with the
  corresponding storage gas.

Indexers already treat an actor as dead once `now > expiry`, so a missing `ActorRevoked` for a reaped
actor loses no information.

## Security Considerations

**No authority is removed.** A leaf is reaped only when `block.timestamp > expiry`; such an actor
cannot authenticate a transaction, config change, or [ERC-1271](./eip-1271.md) signature, so no
capability is taken and a *usable* key cannot be pruned. This holds for every scope, including an
expired `CONFIG` actor, which can no longer authorize a config change whether or not it is reaped.

**No implicit authority is restored.** Deleting an explicit self-actor does not revive the implicit
EOA self-actor: that path is gated on the account's code (an [EIP-7851](./eip-7851.md) `0xef0101`
designator, which is irreversible, closes it), and the sweep never modifies code.

**No false positives.** The decision reads only bits 0..207 of the visited value. By the domain
constraint every non-actor word has bits 160..207 zero, so it is never reaped. Safety therefore rests on
that constraint, which is why it is normative and why structures with full-entropy values, such as a
sweep cursor, MUST live outside `KEYSTORE_ADDRESS`.

**Timestamp boundary.** The reaper uses the same `now > expiry` comparison, at the same block
timestamp, as EIP-8130 liveness, so no block both authenticates an actor and reaps it.

**Manipulation is denial-of-reclamation only.** A proposer grinding the seed, or an adversary
inflating `M` with many expiring actors, can only *delay* reclamation (bounded, deterministic per
block); neither can affect an authorization decision, which never waits on the sweep. The only cost an
attacker pays is the ordinary authorization cost of the actors they create.

**Stateless verification.** The swept window enters the block's state-access witness at about one leaf
opening per visited leaf, with shared upper nodes for the contiguous range. `n` MUST be sized to the
chain's witness budget accordingly, smaller on L1 than on L2.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
