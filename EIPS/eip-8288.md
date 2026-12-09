---
eip: 8288
title: In-mempool signature and proof aggregation
description: Adds recursive STARK-based aggregation for quantum-resistant signatures and STARKs via an EIP-8141 frame mode
author: Vitalik Buterin (@vbuterin), Thomas Coratger (@tcoratger)
discussions-to: https://ethereum-magicians.org/t/eip-8288-frame-type-for-pq-sig-and-stark-aggregation/28723
status: Draft
type: Standards Track
category: Core
created: 2026-06-03
requires: 2718, 8141
---

## Abstract

This EIP extends [EIP-8141](./eip-8141.md) with a new frame mode that enables EVM-level aggregation of cryptographic signatures and STARK (Scalable Transparent ARguments of Knowledge) proofs. The scheme allows transactions to carry lightweight **dependencies** — `(scheme, data_hash, verification_key_hash)` triples — which are aggregated off-chain into a single recursive STARK. Block validity requires this recursive STARK, enabling efficient post-quantum (PQ) and scalable signature aggregation using Lean Ethereum tooling.

## Motivation

Quantum-resistant signatures and zero-knowledge proofs both have a very high calldata requirement and gas cost. Current proposals for hash-based signatures are in the range of ~2-3 kB and ~150,000 to 200,000 gas to verify. Lattice-based signatures have a similar cost. Meanwhile, hash-based zero-knowledge proofs (STARKs) all take over 128 kB, or as much as 512 kB if fast generation is a goal (which it is client-side), which implies a STARK will take many millions of gas to verify. This on its own would mean that privacy protocols will have an impractically high cost, and be completely incompatible with FOCIL ([EIP-7805](./eip-7805.md)) and Frame Transactions ([EIP-8141](./eip-8141.md)).

This EIP solves this problem by adding **STARK-based aggregation**. Instead of a block directly containing these user-submitted signatures and STARKs, the block contains one single recursive STARK that proves their existence. More specifically, it:

- Introduces **dependency frames** that declare `(scheme, data_hash, verification_key_hash)` triples as transaction-level dependencies.
- Requires a **recursive STARK** at the block level that proves the validity of all dependencies in all transactions.
- Reuses **Lean Ethereum** tooling (for signatures and STARKs), to maximize shared codebase.
- Provides a **mempool wrapper** format that bundles transactions with their dependencies and proofs.
- Supports **recursive aggregation** at the mempool layer, allowing mempool nodes to combine proofs and reduce bandwidth overhead.
- Is **compatible with FOCIL** ([EIP-7805](./eip-7805.md)), ensuring that the aggregation scheme works with fork-choice enforced inclusion lists.

## Specification

### Constants

| Name                              | Value             |
|-----------------------------------|-------------------|
| `DEP_VERIFY_FRAME_MODE`           | `5`               |
| `MAX_DEPENDENCIES_PER_FRAME`      | `256`             |
| `LEANSPHINCS_SCHEME`              | `0x10`            |
| `LEANSTARK_SCHEME`                | `0x11`            |
| `LEANSPHINCS_VERIFICATION_GAS`    | `3000`            |
| `LEANSTARK_VERIFICATION_GAS`      | `30000`           |
| `AGGREGATED_VK`                   | `TBD`             |
| `DEPS_HASH`                       | `TBD`             |
| `AGGREGATION_INTERVAL`            | `1000` (milliseconds) |
| `MAX_SIGS_PER_TX`                 | `16`              |
| `MAX_STARKS_PER_TX`               | `1`               |
| `MAX_LEANSIG_DEPS_PER_WRAPPER`    | `16`              |
| `MAX_LEANSTARK_DEPS_PER_WRAPPER`  | `1`               |
| `MAX_DEPENDENCY_PROOF_BYTES`      | `1048576` (1 MiB) |

### New Frame Mode

This EIP introduces a new frame mode for [EIP-8141](./eip-8141.md) frame transactions:

#### Dependency Verification Frame (`DEP_VERIFY_FRAME_MODE`)

We modify EIP-8141 to also allow frames with mode `DEP_VERIFY_FRAME_MODE`, in addition to all previously allowed modes. `DEP_VERIFY_FRAME_MODE` is added to the set of mode values accepted by EIP-8141's static constraint on `frame.mode`; no other mode value becomes valid. A frame with mode `DEP_VERIFY_FRAME_MODE` is a **dependency verification frame**. It declares a set of **dependencies** as `(scheme, data_hash, verification_key_hash)` triples. These triples are not executed as EVM code; instead, they are recorded as dependencies that must be proven valid by the recursive STARK in the block.

The **payload encoding** is a simple `96*k` byte concatenation of `k` triples, each consisting of:

- `scheme`: 31 zero bytes padding, then 1 byte identifying the verification scheme (`LEANSPHINCS_SCHEME` or `LEANSTARK_SCHEME`).
- `data_hash`: 32 bytes. For `LEANSPHINCS_SCHEME`, this is the message hash (`msghash`). For `LEANSTARK_SCHEME`, this is the public inputs hash (`pub_input_hash`).
- `verification_key_hash`: 32 bytes. For `LEANSPHINCS_SCHEME`, this is the leanSPHINCS public key itself, laid out as `PK.seed (16 bytes) || PK.root (16 bytes)`, the order the aggregation circuit hashes it in; a key that already fits in 32 bytes needs no hash. For `LEANSTARK_SCHEME`, this is a hash of the STARK verification key (`vk_hash`).

This data is stored in the frame's `data` field.

**Receipt**:

A dependency verification frame produces an [EIP-8141](./eip-8141.md) frame receipt like any other frame, with `status = 1`, `gas_used.execution` equal to the frame's `limits.execution`, `gas_used.state = 0`, and no logs.

**Validity constraints**:

- The frame's `data` must be exactly `96*k` bytes, and the first 31 bytes of each set of 96 must be zero.
- For each set of 96 bytes, `scheme` (byte 31) must be `LEANSPHINCS_SCHEME`. `LEANSTARK_SCHEME` is reserved: a frame that uses it is invalid until `get_deps_hash` is defined for it.
- Number of triples must be `>= 1` and `<= MAX_DEPENDENCIES_PER_FRAME`.
- The frame's `target` must be `None`. This is EIP-8141's absent target, not the zero address: `resolved_target` is then `tx.sender`, and `FRAMEPARAM(0x00, i)` returns the sender's address. Contracts identify dependency verification frames by `mode`, not by target.
- The frame's `value` must be `0`.
- The frame's `flags` must be `0`.
- The frame must not be part of an [EIP-8141](./eip-8141.md) atomic batch. Its `flags` are `0`, so this means the preceding frame, if any, must not carry `ATOMIC_BATCH_FLAG`.
- The frame's `limits.execution` must be `sum(LEANSPHINCS_VERIFICATION_GAS if triple.scheme == LEANSPHINCS_SCHEME else LEANSTARK_VERIFICATION_GAS for triple in frame.data_triples)`.
- The frame's `limits.state` must be `0`. The frame executes no code, so it can consume no state gas.

### Transaction Dependencies

A frame transaction may contain frames with mode `DEP_VERIFY_FRAME_MODE`. These frames declare **dependencies** that must be satisfied by the block's recursive STARK.

The complete list of dependencies for a transaction is the concatenation of all dependency triples from all dependency verification frames. The `data_triples` property of a frame is the list of `(scheme, data_hash, verification_key_hash)` triples parsed from the frame's `data` field:

```
frame.data_triples = [
    (data[31], data[32:64], data[64:96])
    for data in chunks(frame.data, 96)
]

dependencies(tx) = deduplicate_and_sort([
    (scheme, compute_sig_hash(tx) if data_hash == bytes(32) else data_hash, verification_key_hash)
    for frame in tx.frames if frame.mode == DEP_VERIFY_FRAME_MODE
    for (scheme, data_hash, verification_key_hash) in frame.data_triples
])

dependencies(block) = deduplicate_and_sort([
    triple
    for tx in block.txs
    for triple in dependencies(tx)
])
```

Where `deduplicate_and_sort` deduplicates and sorts:

```python
def deduplicate_and_sort(deps):
    o = []
    for dep in sorted(deps):
      if len(o) == 0 or dep != o[-1]:
        o.append(dep)
    return o
```

A `data_hash` of 32 zero bytes stands for the signature hash of the containing transaction, `compute_sig_hash(tx)` as defined in EIP-8141. A transaction cannot carry its own signature hash in a frame, because that hash covers the frame's `data`. `dependencies(tx)` holds the signature hash in place of the zero bytes, so the mempool wrapper, the FOCIL and the block prove a statement about that hash. The frame's `data` is unchanged: `compute_sig_hash` covers the zero bytes and `FRAMEDATACOPY` returns them.

### Transaction Execution Visibility

During EVM execution, the transaction's dependencies are made available through the existing [EIP-8141](./eip-8141.md) `FRAMEPARAM` and `FRAMEDATACOPY` instructions.

Contracts can iterate over all frames in the transaction using `FRAMEPARAM` to identify `DEP_VERIFY_FRAME_MODE` frames, then use `FRAMEPARAM(0x04, i)` and `FRAMEDATACOPY` to read the dependency data from each frame's `data` field.

Specifically:

- `FRAMEPARAM(0x02, i)` returns the `mode` of frame `i`. Frames with mode `DEP_VERIFY_FRAME_MODE` are dependency frames.
- `FRAMEPARAM(0x04, i)` returns `len(data)` for frame `i`.
- `FRAMEDATACOPY(memOffset, dataOffset, length, i)` copies the dependency data from frame `i` into memory.

The data format for each dependency frame is a concatenation of 96-byte triples: `scheme || data_hash || verification_key_hash`.

This allows smart contracts to introspect the declared dependencies during execution using the existing EIP-8141 frame introspection mechanism.

### Block Validity: Recursive STARK

A block is valid only if its execution payload carries a **dependency proof**, committed to in the block header, that proves the validity of all dependencies in all transactions. This is formalized as follows.

#### Block Structure Modification

Two new 32-byte fields are appended to the block header: `dependency_proof_hash`, the Keccak-256 hash of the serialized dependency proof, and `block_deps_hash`, the digest of the block's dependencies.

```python
class Header:
    # Existing fields
    ...

    dependency_proof_hash: Hash32 = keccak256(dependency_proof)
    block_deps_hash: Hash32 = get_deps_hash(dependencies(block))
```

- `dependency_proof`: The serialized dependency proof, a recursive STARK encoded as a byte string in the serialization of the Lean Ethereum tooling that verifies it. It does not carry the dependencies or their keys; a verifier takes them from the block through `block_deps_hash`. If `dependencies(block)` is empty, `dependency_proof` is empty and `dependency_proof_hash` is the Keccak-256 hash of the empty byte string, `0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470`.
- `block_deps_hash`: `get_deps_hash(dependencies(block))`, the digest the recursive STARK commits to in its public statement:

```
  get_deps_hash(deps) = DEPS_HASH(concat([
      t.data_hash + t.verification_key_hash
      for t in deps
  ]))
```

`get_deps_hash` is defined for lists of `LEANSPHINCS_SCHEME` dependencies. `DEPS_HASH` is the hash the aggregation circuit uses for its dependency digest; header and circuit use the one function, so a client computes the digest the proof is verified against directly from the block.

The dependency proof is not included in the block header or the block body. The execution layer (EL) stores it separately and transmits it as a field in the `ExecutionPayload` via the Engine API. The header commits to the proof through `dependency_proof_hash`, so the block hash covers the proof's contents without the header carrying them.

#### Recursive STARK Proof Structure

The recursive STARK is generated using Lean Ethereum tooling. It proves the following statement:

```python
public inputs = [deps_hash, AGGREGATED_VK]

private inputs = [deps, witnesses, recursive_proofs, recursive_deps_list, discards]

# get_deps_hash as defined for block_deps_hash

# Verify direct dependencies
assert len(deps) == len(witnesses)
for i in range(len(witnesses)):
    scheme, data_hash, verification_key_hash = deps[i]
    if scheme == LEANSPHINCS_SCHEME:
        assert verify_leanSPHINCS(data_hash, verification_key_hash, witnesses[i])
    else if scheme == LEANSTARK_SCHEME:
        assert verify_leanSTARK((data_hash,), verification_key_hash, witnesses[i])
    else:
        assert False

# Verify recursive proofs and collect their deps
all_deps = list(deps)
for i in range(len(recursive_proofs)):
    proof = recursive_proofs[i]
    inner_deps = recursive_deps_list[i]
    # Verify the recursive proof's public input matches its claimed deps hash
    assert verify_leanSTARK((get_deps_hash(inner_deps), AGGREGATED_VK), AGGREGATED_VK, proof)
    # Add the inner deps to the union
    all_deps.extend(inner_deps)

# Remove discards and duplicates
discard_hashes = set(get_deps_hash([d]) for d in discards)
filtered_deps = deduplicate_and_sort([
    dep for dep in all_deps if get_deps_hash([dep]) not in discard_hashes
])

# Verify final deps hash matches public input
assert get_deps_hash(filtered_deps) == deps_hash
```

The recursive STARK circuit follows a "verify inputs, merge and discard" logic. It verifies:

- All leanSPHINCS signatures using the Lean Ethereum leanSPHINCS verifier
- All leanSTARKs using the Lean Ethereum leanSTARK verifier
- Recursive STARKs using the Lean Ethereum leanSTARK verifier.

We assume that the `leanSPHINCS` and `leanSTARK` verifiers are structured in such a way that they take as input a 32-byte pubkey hash or verification key hash, and the relevant parts of the full public key or verification key are included as part of the signature or proof as a witness. This is a generic transformation that can be made to any signature scheme or STARK scheme: `verify_sig(msg, pub, sig)` becomes `verify(msg, hash(pub), (pub, sig))` and `verify_stark(data_hash, vk, proof)` becomes `verify_stark(data_hash, hash(vk), (vk, proof))`. For `LEANSPHINCS_SCHEME` the public key is already 32 bytes, so it is used directly in place of `hash(pub)`.

The recursive STARK circuit does not understand the structure of transactions or blocks beyond iterating over a flat list of `(scheme, data_hash, verification_key_hash)` triples, their corresponding witnesses, and nested recursive STARKs.

The recursive STARK is verified using a fixed protocol-level `AGGREGATED_VK`.

To enable unlimited-depth recursion, we need to pass the `AGGREGATED_VK` in as an input to the proof itself.

#### Block Validity Rules

The block validity conditions are extended as follows:

1. The `block_deps_hash` in the block header equals `get_deps_hash(dependencies(block))`.
2. `len(dependency_proof) <= MAX_DEPENDENCY_PROOF_BYTES`, for the `dependency_proof` received with the block. Clients check this before hashing the proof.
3. The `dependency_proof_hash` in the block header equals `keccak256(dependency_proof)`.
4. If `dependencies(block)` is empty, `dependency_proof` is empty. Otherwise the dependency proof verifies successfully against `block_deps_hash` and the fixed protocol-level `AGGREGATED_VK`.
5. All transactions satisfy the normal (EIP-8141 or other) validity rules.

### Engine API

The Engine API is extended to carry the dependency proof. The structure and method versions are those of the fork that activates this EIP.

**`ExecutionPayload`** is extended with:

- `dependencyProof`: `DATA`, the serialized dependency proof, empty if `dependencies(block)` is empty

**`engine_newPayload`** validates execution payloads:

- Accepts the extended `ExecutionPayload` structure
- Validates `dependencyProof` against the [Block Validity Rules](#block-validity-rules)
- Returns `INVALID` if `dependencyProof` is longer than `MAX_DEPENDENCY_PROOF_BYTES`, malformed, non-empty for a block without dependencies, or does not verify against `block_deps_hash` and `AGGREGATED_VK`
- Returns `INVALID` only when verification completes and rejects the proof. If the EL cannot run the verifier, for example because the verifier fails locally, it MUST NOT return `INVALID` and returns `SYNCING` or an error instead

**`engine_getPayload`** builds execution payloads:

- Returns the extended `ExecutionPayload` structure
- Aggregates the dependencies of all included transactions into a single dependency proof, as in [Builder Workflow with FOCIL](#builder-workflow-with-focil)
- Populates `dependencyProof` with the serialized proof

**Block processing flow:**

When processing a block:

1. The EL receives the dependency proof in the `ExecutionPayload`
2. The EL computes `dependency_proof_hash = keccak256(dependencyProof)` and `block_deps_hash = get_deps_hash(dependencies(block))` and includes them in the block header
3. If the resulting header does not hash to the payload's `blockHash`, the block is invalid
4. The EL verifies the dependency proof against `block_deps_hash` and `AGGREGATED_VK`; if it does not verify, the block is invalid

Verifying the dependency proof does not depend on transaction execution, so it MAY run alongside it.

The execution layer provides `dependencyProof` to the consensus layer via the Engine API. The consensus layer stores it as a `ByteList[MAX_DEPENDENCY_PROOF_BYTES]` field in the SSZ `ExecutionPayload` container. For long-term storage, the full `dependencyProof` bytes MAY be pruned and replaced by the field's SSZ `hash_tree_root`, preserving the Merkle commitment within the `ExecutionPayload` tree.

**Retrieval methods** for historical dependency proofs:

- `engine_getPayloadBodiesByHash` and `engine_getPayloadBodiesByRange` return `ExecutionPayloadBody` objects that include `dependencyProof`

The `dependencyProof` field contains the serialized proof, or `null` for blocks before this EIP's activation or when the data has been pruned.

The EL MUST retain dependency proofs for at least the duration of the weak subjectivity period, since synchronization with re-execution verifies each block's proof.

### Mempool Wrapper Object

At the mempool level, transactions with dependency verification frames are wrapped in **wrapper objects** that are broadcast once per `AGGREGATION_INTERVAL`. Each wrapper contains a **list of transactions** and either their direct dependencies or a single recursive STARK proving all dependencies.

**Wrapper encoding**:

```
[transactions, mode, content]
transactions = list of EIP-8141 frame transactions (or their hashes if already broadcast)
mode = 0 (direct dependencies) or 1 (recursive STARK)
content = if mode == 0: [deps, proofs]
          if mode == 1: [deps, dependency_proof]
```

Where:

- `transactions` = list of transactions in the wrapper. For transactions that were already broadcast in a previous wrapper, their hash is used instead of the full transaction to save space.
- `deps` = sorted, deduplicated union of all `(scheme, data_hash, verification_key_hash)` triples from all transactions in the wrapper
- `proofs` = list of individual proofs corresponding to each dependency in `deps`
- `dependency_proof` = a single dependency proof, a recursive STARK proving validity of all deps, with public input `get_deps_hash(deps)`

**Mode 0 (Direct dependencies)**: When a mempool node receives a wrapper with `mode == 0`, they must verify that:

1. The `deps` list is the sorted, deduplicated union of all dependencies from each transaction in `transactions`
2. The total number of leanSPHINCS deps is `<= MAX_LEANSIG_DEPS_PER_WRAPPER`
3. The total number of leanSTARK deps is `<= MAX_LEANSTARK_DEPS_PER_WRAPPER`
4. Each dependency has a corresponding proof that can be verified individually

**Mode 1 (Recursive STARK)**: When a mempool node receives a wrapper with `mode == 1`, they must verify that:

1. The recursive STARK's public input `deps_hash` equals `get_deps_hash(deps)`
2. The recursive STARK is valid (proves all deps are valid)
3. The total number of leanSPHINCS deps is `<= MAX_LEANSIG_DEPS_PER_WRAPPER`
4. The total number of leanSTARK deps is `<= MAX_LEANSTARK_DEPS_PER_WRAPPER`
5. The `deps` list is the sorted, deduplicated union of all dependencies from each transaction in `transactions`

Each wrapper contains exactly one STARK in mode 1, and one STARK per leanSTARK dependency in mode 0. Per `AGGREGATION_INTERVAL`, a mempool node broadcasts exactly one wrapper containing all currently active transactions, with exactly one STARK covering all their dependencies.

Mode 0 is intended to be used primarily by clients broadcasting their transactions. If desired, mempool nodes whose local transaction pool contains ONLY leanSPHINCS signatures and no STARKs may choose to rebroadcast a mode 0 aggregation that naively concatenates the leanSPHINCS instead of proving them, as doing so may be more space-efficient up to about a hundred leanSPHINCS signatures.

The wrapper object is not a valid transaction on its own. Mempool nodes, FOCIL creators and builders use the **same recursive STARK format** to aggregate proofs. The only difference is the scope: mempool nodes aggregate over their current view of valid and includable transactions, while builders aggregate over the transactions they decide to include in the block.

### Recursive Mempool Aggregation

This EIP introduces **recursive aggregation** at the mempool layer. This allows mempool nodes to combine proofs and reduce bandwidth overhead to builders.

Mempool nodes follow the following algorithm:

- They passively wait and receive wrapper objects from users. When they see a wrapper, they validate its proof (either direct proofs or a recursive STARK). If valid, they accept it.
- When a transaction becomes unincludable (either because some other transaction from the same sender is included onchain, or because of any other mempool expiry rule), they keep note that its dependencies need to be pruned
- Every `AGGREGATION_INTERVAL` milliseconds, they generate a new mode 1 wrapper object containing all still-valid transactions, and a recursive STARK proving their validity. They forward this wrapper object to their peers, replacing any transaction that they already sent previously with its hash to save data.

If a node anticipates that it will not have enough proving time to aggregate in _all_ aggregates that it saw, it should prioritize in the following order:

1. Its own aggregate from the previous round
2. Removing anything that needs to be removed
3. Other nodes' aggregates, in descending order of how many new transactions they will add to the aggregate
4. Users' transactions, in descending order of priority fee

Nodes may also alternate between adding one object at a time from (3) and (4).

#### Mempool-Level Limits

To prevent DoS attacks, two mempool-level limits apply to recursive STARK aggregation: `MAX_LEANSIG_DEPS_PER_WRAPPER` and `MAX_LEANSTARK_DEPS_PER_WRAPPER`, defined in [Constants](#constants).

Additionally, two mempool-level limits apply to each transaction: a transaction can have `<= MAX_SIGS_PER_TX` leanSPHINCS dependencies and `<= MAX_STARKS_PER_TX` leanSTARK dependencies, added up across all frames.

These limits ensure that the worst-case mempool DoS vector of this scheme is equivalent to the situation if the same data were sent in the clear. That is, a sender could alternatively submit a transaction containing the raw signatures and STARKs as calldata, and the mempool would have to store and propagate that data anyway.

These limits in all cases apply to the length of the sorted, deduplicated dependency list. The list in a wrapper is required to be deduplicated in any case. For transactions, however, it does mean that it is legal to have a transaction with eg. `> MAX_SIGS_PER_TX` leanSPHINCS dependency _declarations_, if some of them are pointing to the same object so the deduplicated list is within limits. This behavior is wasteful but harmless; it is charged for and limited through the gas mechanism.

### FOCIL Compatibility

This EIP is designed to be compatible with [EIP-7805 (FOCIL)](./eip-7805.md), which implements fork-choice enforced inclusion lists. The compatibility considerations are as follows.

#### Extended FOCIL Data Structure

The FOCIL data structure is extended to include a dependency proof, similar to a block. This allows FOCILs to carry pre-aggregated proofs of their transactions' dependencies:

```
[FOCIL]
FOCIL = [transactions, deps_hash, dependency_proof]
```

- `transactions`: The list of transactions in the inclusion list.
- `deps_hash`: The hash of all dependencies in the FOCIL's transactions.
- `dependency_proof`: A dependency proof, a recursive STARK with public input `deps_hash`, proving validity of all dependencies in all `transactions`.

This extension allows FOCILs to be self-contained: they carry not just the transactions but also a proof that all their dependencies are valid. This is analogous to how a block carries both transactions and a recursive STARK.

##### Attesters Validity Verification

To determine which transactions are mandatory to include for FOCIL purposes, attesters must validate all transactions in each FOCIL, and verify their dependencies by verifying the recursive proof in that FOCIL.

##### Builder Workflow with FOCIL

The builder's workflow in a FOCIL-enabled network is:

1. Receive FOCILs from the P2P network. Each FOCIL includes a `dependency_proof` proving validity of its transactions' dependencies.
2. Receive mempool wrapper objects from the mempool. Each wrapper may contain either direct proofs or a recursive STARK.
3. Process FOCILs and mempool wrappers in the same way: extract their dependencies and verify their proofs.
4. Decide which transactions to include in the block (ensuring all FOCIL transactions are included).
5. Perform a recursive wrap over all included transactions' dependencies:
   - Collect all dependencies from all included transactions.
   - Collect all proofs from FOCILs and wrappers that cover included transactions (recursive STARKs from mode 1 wrappers and FOCILs, or direct proofs from mode 0 wrappers).
   - Union all dependencies and remove any from transactions not included.
   - Generate a new recursive STARK proving the final set of dependencies.
6. Build the execution payload including all included transactions, with its `dependency_proof` field set to the aggregated dependency proof.
7. Set the block header's `dependency_proof_hash` to `keccak256(dependency_proof)` and its `block_deps_hash` to `get_deps_hash(dependencies(block))`.

Note that the job of a mempool actor aggregating to reforward, a FOCIL creator aggregating to generate a FOCIL, and a builder aggregating to include, are exactly the same task. Both take a set of wrapper objects (from mempool or FOCILs), extract their dependencies and proofs, and produce a recursive STARK covering the union of all valid dependencies.

#### Censorship Resistance

The recursive aggregation scheme preserves FOCIL's censorship resistance properties:

- Mempool nodes can recursively aggregate proofs without understanding transaction semantics.
- The scheme does not introduce new centralization pressures beyond those already present in FOCIL.
- The bandwidth overhead of recursive STARKs is constant per peer, regardless of the number of transactions.

#### Consensus Layer Integration

The recursive STARK scheme is compatible with the consensus layer's use of Lean Ethereum tooling. The same STARK backend and verification infrastructure can be used for both consensus layer signature aggregation and execution layer dependency verification. Inclusion lists (ILs) are just a different kind of package of transactions (like blocks) and use the same signature schemes as other components; no new signature scheme is required specifically for ILs.

### Lean Ethereum Integration

This EIP assumes the use of Lean Ethereum tooling for generating and verifying the recursive STARKs. This tooling can be found at the leanEthereum GitHub organization.

The recursive STARK is generated by:

1. Defining a Lean function that takes a flat list of `(scheme, data_hash, verification_key_hash)` triples and their corresponding witnesses.
2. Iterating over the list, and for each triple with `scheme == LEANSPHINCS_SCHEME`, calling `leanSPHINCS.verify(data_hash, verification_key_hash, witness)`.
3. For each triple with `scheme == LEANSTARK_SCHEME`, calling `leanSTARK.verify(data_hash, verification_key_hash, witness)`.
4. Proving that all verifications return `true`.
5. Generating a STARK proof of this execution using the Lean Ethereum STARK backend.

The circuit is a relatively simple recursive "union and remove" construction, very similar to that which is planned to be used for consensus-layer signatures. It does not understand transactions or blocks; it only sees a flat list of dependencies and witnesses.

The verification key `AGGREGATED_VK` used to verify the recursive STARK is a fixed protocol-level value derived from the Lean Ethereum STARK circuit definition.

### Gas Accounting

The frame's `limits.execution` for a dependency verification frame is:

```
verification_gas(dep_verify_frame) = sum(
    LEANSPHINCS_VERIFICATION_GAS if triple.scheme == LEANSPHINCS_SCHEME else LEANSTARK_VERIFICATION_GAS
    for triple in dep_verify_frame.data_triples
)
```

The actual STARK verification is performed off-chain by the builder, so the gas cost represents the _expected_ cost of verifying the recursive STARK, not the actual cost. It is much cheaper than the onchain costs for similar operations because the cost is only paid by the builder and the mempool, not by all validating nodes.

Each transaction also pays for its share of the `dependency_proof` payload field:

```
dependency_proof_gas(tx) = LEANSTARK_VERIFICATION_GAS * len(dependency_triples(tx))
```

where `dependency_triples(tx)` is every triple in every dependency verification frame of `tx`, duplicates included. `dependency_proof_gas(tx)` is added to the transaction's intrinsic gas (`frame_tx_intrinsic_gas` in EIP-8141) and to `calldata_floor_gas`, as EIP-8141 does for signature verification, so a transaction whose calldata floor binds still pays it. It is execution gas, counts toward the transaction's `gas_used` and the block's `gas_used`, and is paid by the transaction's payer like the rest of the intrinsic gas. The block's `gas_used` includes no other charge for the `dependency_proof` field.

Because these dependencies are at the transaction body level and are not created inside the EVM, they are not affected by transaction execution reverting, and the gas is still fully charged even if the transaction reverts. This is similar to eg. intrinsic gas for calldata.

As a special case, notice that if a frame or a transaction has the same dependency multiple times, gas is charged for each declaration. So duplicate dependencies in a transaction are legal, but are wasteful.

## Rationale

### Why a new frame mode instead of an EVM opcode?

If an EVM opcode were chosen instead, the core question is how to handle missing or invalid proofs. From a mempool node's point of view, if it sees a dependency appear during transaction execution, and it has no valid proof for it, then it must be able to reject that transaction. And if a mempool accepts a transaction, it must be confident that EVM execution in later frames will not create _other_ dependencies that are unfulfilled.

The most realistic alternative would be for an opcode that creates a `(scheme, data_hash, verification_key_hash)` dependency to only be callable during an EIP-8141 validation frame. This would be viable. However, it would still make the mempool and builder's job relatively harder, because the EVM execution and dependency validation would have to be done sequentially rather than in parallel. It would also add more need to reason about special cases where EVM execution might add a dependency but then revert.

### Why recursive STARKs?

Recursive STARKs allow the aggregation of many individual proofs into a single proof. This is essential to avoid the size blowup of one STARK per transaction (that uses a STARK).

A dependency proof is hundreds of kilobytes, so the block header carries only a 32-byte commitment to it, `dependency_proof_hash`, and the proof itself travels in the `ExecutionPayload`. The header stays small, and a light client that wants to verify a block's dependencies fetches the proof, checks it against the commitment, and verifies it against `block_deps_hash`. Transmitting the proof is ultimately a cost that will have to be paid regardless, if we want light clients to be able to verify the correctness of blocks.

The proof is also kept out of the block body. Block bodies grow with the gas limit, and a dependency proof adds hundreds of kilobytes on top. Keeping it separate lets nodes fetch, retain and prune proofs independently of bodies, and leaves room for later changes to how proofs are aggregated, such as proofs covering a range of blocks, without changing the block body format.

Because the proof is not part of the RLP block, the block size limit of [EIP-7934](./eip-7934.md) does not cover it. `MAX_DEPENDENCY_PROOF_BYTES` bounds it instead, so a proposer cannot make nodes download and hash an arbitrarily large proof before rejecting the block. The limit of 1 MiB is about three times the size of measured aggregate proofs and fits in a single 2 MiB `eth` protocol response.

`block_deps_hash` stays in the header alongside the commitment. It is the proof's public statement, so a verifier holding the header and the proof can check the proof without the transactions, and a node holding the header and the transactions can check the dependency digest without the proof. The two checks are independent, which is what lets proof verification run alongside execution.

**This EIP proposes recursive aggregation at the mempool layer.** Mempool nodes generate recursive STARKs every tick, combining all valid wrapper objects they know about. This reduces bandwidth to the builder, as the builder receives pre-aggregated proofs from mempool nodes. In particular, the STARK-related overhead for the builder is a fixed ~256 kB per `AGGREGATION_INTERVAL` milliseconds.

The builder uses the exact same recursive STARK format to aggregate all included transactions' dependencies into the block-level recursive STARK.

### Why Lean Ethereum?

The Lean Ethereum tooling has already been extensively developed, has full formal verification in progress, and is the expected signature and recursive proof type for the future Ethereum consensus chain.

**This EIP's use case — processing many thousands of signatures and STARKs per slot without extreme data overhead — is almost identical to the consensus layer's use case.** The main differences are:

1. Hashes vs bitfields as identifiers of what objects are being proven
2. Many-time stateless signatures (leanSPHINCS), instead of the counter-based stateful signatures (leanXMSS) that the consensus layer can use because it needs to enforce one-signature-per-slot anyway.

Because the underlying use cases are similar, from a total spec simplification perspective, it is best to reuse the exact same tooling, rather than create a totally different set of tools for the execution layer.

Users who want to use quantum-resistant signature schemes other than leanSPHINCS signatures will have to either use them in the clear, and accept the onchain gas costs of doing so, or wrap them client-side in a STARK, and then reuse the leanSTARK route.

### Gas costs

As written, the EIP enforces fixed gas costs for both signatures and STARKs. This is assuming one parametrization of leanSPHINCS is used, and one parametrization of STARKs (or at least a small ratio between the average case and the upper bound).

An upper bound does need to be enforced. We make sure to add appropriate trace width limits and execution cycle count limits to STARK verification. In the current design (KoalaBear field, fixed trace width), this is enforced by the `2**24` trace length limit inherent to KoalaBear, and the trace width is fixed. If leanVM is redesigned, limits need to be kept in mind, so that the maximum possible proof size is a small multiple of the average case.

There may be two valid reasons to adjust the current fixed-cost approach and switch to variable cost:

- **Mixed k-time and unlimited-time usage of leanSPHINCS**: k-time signatures are significantly smaller than unlimited-time signatures, and SPHINCS could expose a parametrization that supports both. In this case, the former would need to have appropriately lower gas costs.
- **Different STARK sizes based on client-side proving time tradeoffs** Smaller proofs take longer to generate. We want larger proofs (cheaper to generate) to be possible, while still encouraging smaller proofs that put less load on the mempool nodes. This can be achieved by making gas cost proportional to proof size (or a related metric, like query count, and even polynomial degree).

### Why dependency frames may not sit in an atomic batch

Requiring `flags == 0` keeps a dependency verification frame from being a flagged batch member, but leaves it a valid terminator. [EIP-8141](./eip-8141.md) defines an atomic batch as a maximal run `[i, j]` where frames `i` through `j-1` carry `ATOMIC_BATCH_FLAG` and frame `j` does not, and its successor rule excludes only `VERIFY` frames.

The terminator is the frame at which the batch commits. When a batch fails its remaining frames are skipped and take receipt status `0x2`, but a dependency is declared at the transaction body level and, as [Gas Accounting](#gas-accounting) states, is unaffected by execution reverting and charged regardless. A dependency verification frame in that position would be skipped and binding on the block at once. EIP-8141 already restricts the batch flag by mode, so a mode rule here is consistent with it.

### Why the dependency frame still gets a receipt

[EIP-8141](./eip-8141.md) requires a frame receipt per frame, builds the transaction's logs by concatenating them in frame order, and exposes per-frame results through `FRAMEPARAM` `0x05`, `0x0A` and `0x0B`, which read by frame index. Omitting the entry for a frame that does not execute would renumber every later frame's results, on exactly the transactions [Transaction Execution Visibility](#transaction-execution-visibility) invites contracts to walk. EIP-8141's own rationale prices its per-frame cost as covering the receipt sub-entry that each frame adds.

## Backwards Compatibility

This EIP introduces a new frame mode, two block header fields and an `ExecutionPayload` field. It does not modify the behavior of existing transactions. Transactions without signature or STARK verification frames are unaffected.

Nodes that do not implement this EIP will:

- Reject transactions containing `DEP_VERIFY_FRAME_MODE` frames as invalid (unknown frame mode).
- Reject blocks whose header carries the `dependency_proof_hash` and `block_deps_hash` fields as invalid.

This is a consensus-breaking change to the block structure and the Engine API. Activation requires a network upgrade.

## Test Cases

### Test Case 1: Simple leanSPHINCS Verification

A transaction with a single `DEP_VERIFY_FRAME_MODE` frame containing one `(LEANSPHINCS_SCHEME, 0, pubkey_hash)` triple, followed by a `VERIFY` frame that checks the existence of a dependency with a `pubkey_hash` pulled from its storage and a zero `data_hash`, which stands for the transaction's signature hash.

### Test Case 2: Multiple leanSTARK Dependencies

A transaction with a single `DEP_VERIFY_FRAME_MODE` frame containing multiple `(LEANSTARK_SCHEME, pub_input_hash, vk_hash)` triples, followed by a `VERIFY` frame that checks the existence of the dependencies with `APPROVE_EXECUTION_AND_PAYMENT` flags set.

### Test Case 3: Block with Mixed Transactions

A block containing:

- A normal EIP-8141 transaction.
- A transaction with dependency verification frames.
- An execution payload with a `dependency_proof` field, and a block header whose `dependency_proof_hash` and `block_deps_hash` commit to it.

### Test Case 4: Invalid Recursive STARK

A block with an invalid dependency proof (e.g., wrong `block_deps_hash`, a `dependency_proof_hash` that does not match the `dependency_proof` in the execution payload, or an invalid proof) should be rejected.

### Test Case 5: Mode 0 Mempool Wrapper

A mode 0 mempool wrapper containing multiple transactions (including the transaction from Test Case 1). Verify that the wrapper's `deps` and `proofs` match the transactions' dependencies, and that each proof can be verified individually.

### Test Case 6: Mode 1 Mempool Wrapper

A mode 1 mempool wrapper containing multiple transactions (including the transaction from Test Case 2). Verify that the wrapper's recursive STARK proves all dependencies are valid, and that the `deps_hash` matches `get_deps_hash(deps)`.

### Test Case 7: Recursive Mempool Aggregation

A scenario where a mempool node receives multiple transactions and generates a mode 1 wrapper with a recursive STARK. Verify that the recursive STARK covers all dependencies of all transactions in the wrapper, and that the wrapper can be verified by other mempool nodes and builders.

### Test Case 8: Wrapper with Recursive STARK (Mode 1)

A mempool wrapper containing a transaction with dependencies, where the wrapper uses `mode == 1` and contains a pre-computed recursive STARK. Verify that the recursive STARK's public input `deps_hash` matches `get_deps_hash(deps)` and that the proof is valid.

### Test Case 9: FOCIL with Recursive STARK

A FOCIL containing transactions with dependencies, where the FOCIL includes a `dependency_proof` field. Verify that the recursive STARK proves validity of all dependencies in the FOCIL's transactions, and that a builder can incorporate this FOCIL into a block-level recursive STARK.

### Test Case 10: Discard Set

A scenario where a mempool node generates a recursive STARK that includes a discard set, excluding expired or invalid objects from the validity claim. Verify that the resulting `deps_hash` reflects only the non-discarded dependencies.

### Test Case 11: FOCIL Compatibility

A block containing:

- Transactions from FOCIL inclusion lists.
- Transactions with dependency verification frames.
- An execution payload with a `dependency_proof` field that proves all dependencies are valid, committed to in the block header.
- Verification that the block satisfies FOCIL inclusion constraints.

## Reference Implementation

TBD.

## Security Considerations

### Trust Assumptions

The security of this EIP relies on:

1. **Soundness of Lean Ethereum circuits**: The STARK circuits must correctly implement the verification logic.
2. **Soundness of the hash function used for `deps_hash` and `block_deps_hash`**: `DEPS_HASH` is the hash the aggregation circuit uses for its claim-list digest, BLAKE2s in the current tooling, with BLAKE3 the leading choice to replace it. The header follows the circuit, so the two change together.
3. **Soundness of recursive STARKs**: a STARK of a STARK of ... of a STARK must be sound. This is widely believed to be true and many constructions running live onchain already depend on this. However, this adds difficulty to end-to-end formally proving the scheme and its applications. Note also that the STARK verification keys that users put in to this system are up to users, and may potentially have unlimited recursion depth.

### Denial of Service

A malicious sender could create transactions with many dependency frames, forcing builders to generate large recursive STARKs. The primary defense is the mempool-level limits:

- `MAX_SIGS_PER_TX` limits the number of leanSPHINCS dependencies per transaction to 16.
- `MAX_STARKS_PER_TX` limits the number of leanSTARK dependencies per transaction to 1.
- `MAX_DEPENDENCIES_PER_FRAME` limits the number of dependencies per frame.
- `MAX_FRAMES` (from EIP-8141) limits the number of frames per transaction.
- `MAX_LEANSIG_DEPS_PER_WRAPPER` and `MAX_LEANSTARK_DEPS_PER_WRAPPER` limit the number of dependencies per mempool wrapper.
- The gas cost for verification frames scales with the number of dependencies, making large dependency sets expensive.

These limits are chosen such that the theoretical worst-case mempool DoS vector of this scheme is equivalent to the situation if the same data were sent in the clear. That is, a sender could alternatively submit a transaction containing the raw signatures and STARKs as calldata, and the mempool would have to store and propagate that data anyway. The limits ensure that the data stored in the dependency frames is bounded by the same order of magnitude as the data that would be stored in a traditional transaction, limiting the increase in mempool DoS exposure. However, an increase in mempool DoS exposure still exists, because quantum-resistant signatures and proofs are much larger and more costly to verify than the present-day elliptic-curve-based versions of these primitives.

These limits are inspired by the mempool policy framework of [ERC-7562](./eip-7562.md) (as used in EIP-8141).

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
