---
title: PQ Light Client Verification
description: Light-client data and verification rules for PQ Orbit, with optional epoch proofs
author: Simon Jentzsch (@simon-jentzsch), Steffen Kux (@steffenkux)
discussions-to: https://ethereum-magicians.org/t/the-fastest-path-to-pqai-consensus-pq-orbit/30718
status: Draft
type: Standards Track
category: Interface
created: 2026-12-22
requires: 7732, 8558
---

## Abstract

This EIP defines how light clients follow the beacon chain once PQ Orbit ([EIP-8558](./eip-8558.md)) has removed the sync committee. A light client holds the core of the current epoch, as the beacon state commits to it: every core member with its validator index, XMSS public key and effective balance. It confirms heads by checking the XMSS signatures of the core members on duty in one slot against that set, and it moves to the next epoch's core with a Merkle branch from a confirmed state and a delta between the two member lists. Heads and cores reached this way are confirmed, not justified: only a verified epoch proof establishes justification or finalization under this specification. The EIP names the SSZ containers and the verification rules, whose executable form lives in the consensus specifications, and the Beacon API endpoints that serve them. A recursive epoch proof with fixed public inputs is standardized as an optional extension: a node that offers it must follow this format, but nodes are not required to offer it.

## Motivation

Today wallets, bridges and exchanges verify beacon data through sync committees. PQ Orbit removes them, and no successor is specified: the post-quantum roadmap lists the replacement as to be defined. Without one, every light client and bridge either stops at the fork or falls back to trusted RPC. An execution proof such as [EIP-8025](./eip-8025.md) does not fill the gap: it shows that a payload is valid, not that its block is canonical, and for that a light client still needs the votes of the attesters.

Under PQ Orbit every core vote is a single XMSS signature on one subnet, so every beacon node already sees all of them. A light client can verify a head from the core votes of one slot, a few seconds after the slot starts. This needs no new duty for validators and no new key set, only a core root in each attesting set of the beacon state and a standard way to serve the data.

Two things should not block adoption:

- Beacon client teams have little capacity before the fork. The mandatory part only repackages data a node already has. Any provider can build it from a beacon node's blocks and single attestations, so no client team is on the critical path, and light clients of several implementations can use the same data once a node offers it.
- Proof systems for aggregation are not frozen. The epoch proof is therefore defined by its statement and public inputs, not by a circuit, and is optional.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

The executable specification is the PQ light client feature of the consensus specifications, `specs/_features/pq/light-client/`, with `sync-protocol.md` for the containers and the verification rules, `full-node.md` for how a node derives the data, and `p2p-interface.md` for the networking. This section describes the protocol and fixes what the executable specification must provide.

<!-- TODO: link the consensus-specs feature at a pinned commit once the PR exists, e.g. https://github.com/ethereum/consensus-specs/blob/<commit>/specs/_features/pq/light-client/sync-protocol.md -->

### Prerequisite in the beacon state

This EIP requires that every `AttestingSet` of the beacon state of EIP-8558 carries a field `core_root`: the hash tree root of the `CoreMembers` of its core, a list of `CoreMember { validator_index, pubkey, effective_balance }` sorted by validator index, computed with the keys and effective balances of the state that fixes the set. A state of epoch `e` holds the attesting sets of `e - 1`, `e` and `e + 1`, so it commits to the core of the next epoch.

### Overview

| Level | Evidence | Execution block | Status |
| ----- | -------- | --------------- | ------ |
| Head | `LightClientHeadConfirmation`: core votes of one slot, checked against the stored core | bid `parent_block_hash` | mandatory |
| Set update | `LightClientCoreSetUpdate`: confirmed header of epoch `e`, branches to the attesting set of `e + 1` and its randao mix, delta | bid `parent_block_hash` | mandatory |
| Justified and finalized | `LightClientEpochProof`: recursive proof of FFG from a fixed origin | bid `parent_block_hash` at the checkpoint | optional |

A light client starts from a trusted checkpoint root within the weak subjectivity period, loads a `LightClientCoreBootstrap`, then follows set updates and head confirmations. Where an epoch proof is available, it MAY use it instead of a sequence of set updates, and to reach the justified and finalized levels.

### Containers

The executable specification defines these containers. `LightClientCoreHeader` has the fields of the header of [EIP-7732](./eip-7732.md) light clients, a beacon block header with `execution_block_hash` and its branch, which the fork of EIP-8558 deprecates together with the sync committee. `XMSSSignature`, `AttestationData`, `BeaconBlockHeader` and `Checkpoint` are those of the consensus specifications.

| Container | Fields | Meaning |
| --------- | ------ | ------- |
| `CompactCoreAttestation` | `data`, `participation`, `signatures` | The votes of core members for one `AttestationData`; `participation` marks positions in the core members, `signatures` holds one XMSS signature per set bit in position order |
| `CoreSetSnapshot` | `attesting_set`, `attesting_set_branch`, `core_members`, `randao_mix`, `randao_mix_branch` | The attesting set of one epoch and the randao mix that seeds its committees, proven under a state root, with the members its `core_root` commits to |
| `LightClientCoreBootstrap` | `header`, `snapshot` | The snapshot of the epoch of `header`, proven under its state root |
| `LightClientHeadConfirmation` | `attested_header`, `head_chain`, `core_root`, `attestations` | The block being confirmed, the headers from its child to the voted block, the core the votes are weighed with, and the votes of one slot grouped by `AttestationData` |
| `CoreSetDelta` | `base_root`, `removed`, `upserted` | The change from the core members with root `base_root` to the next: indices that leave, members that join or change |
| `LightClientCoreSetUpdate` | `attested_header`, `confirmation`, `attesting_set`, `attesting_set_branch`, `randao_mix`, `randao_mix_branch`, `delta` | A confirmed block of epoch `e` with the attesting set of `e + 1` and its randao mix proven from its state, and the delta from the core of `e` to the core of `e + 1` |
| `EpochProofPublicInputs` | `origin`, `origin_core_set_root`, `justified`, `justified_state_root`, `core_set_root`, `finalized` | The public inputs of an epoch proof |
| `LightClientEpochProof` | `public_inputs`, `proof_system`, `program_hash`, `proof` | A proof under a registered proof system |

The light client store holds the last header whose state supplied the attesting set, the attesting set with its `core_root`, its core members, the seed of its attestation committees, the latest confirmed head, and the justified and finalized checkpoints, which only epoch proofs set.

The bounds of the member lists, the participation bits and the delta are those of the attesting set of EIP-8558. They are one constant of the executable specification, so that a later consensus protocol with another committed set of voters can change the bound without changing the containers.

### Bootstrap

A light client initializes its store from a `LightClientCoreBootstrap` whose header's execution branch verifies and whose beacon header hashes to the trusted block root. The snapshot MUST be of the epoch of the header's slot, its attesting set and randao mix MUST be proven against the header's state root, and its core members MUST hash to the attesting set's `core_root`.

### Head confirmation

A `LightClientHeadConfirmation` confirms `attested_header` when all of the following hold:

- `core_root` equals the `core_root` of the stored attesting set, and the execution branch of `attested_header` verifies.
- Each header of `head_chain` names the previous one, or `attested_header` for the first, as its parent, and the slots of `attested_header` and `head_chain` are strictly increasing. The voted block is the last of them.
- All attestations carry the same slot, which lies in the epoch of the stored set, at or after the slot of the voted block, and not after the current slot. Their `beacon_block_root` is the voted block and their `target.epoch` is the epoch of the stored set.
- Every set bit of `participation` names a core member on duty in that slot, computed with the committee shuffle of the stored attesting set and seed, and no member is counted twice. Each signature verifies under that member's XMSS public key over the signing root of the attestation data with the attester domain.
- The effective balances of the signers reach `HEAD_CONFIRMATION_NUMERATOR / HEAD_CONFIRMATION_DENOMINATOR`, by default two thirds, of the effective balances of the core members on duty in the slot, and that weight is not zero.

On success the light client sets its head to `attested_header` if it is newer. The execution block of the head is `attested_header.execution_block_hash`, the `parent_block_hash` of the block's payload bid, which the attesters of the slot have verified. A light client MUST NOT treat the bid's `block_hash` as confirmed. Implementations MAY use a higher threshold.

### Set update

A `LightClientCoreSetUpdate` moves the store from epoch `e` to `e + 1` when all of the following hold:

- `attested_header` is a block of epoch `e`, and `confirmation` confirms it under the stored core as above.
- `attesting_set` is the attesting set of `e + 1`, and `attesting_set` and `randao_mix` are proven against the state root of `attested_header` with their branches, at the generalized indices of the attesting set of `e + 1` and of the randao mix that seeds its committees.
- `delta.base_root` equals the stored `core_root`, and applying the delta to the stored core members yields a list whose hash tree root equals `attesting_set.core_root`.

Applying a delta removes the members whose validator index is in `removed`, then inserts or replaces the members of `upserted` by validator index, and sorts by validator index. An index that is both removed and upserted, a duplicate index in either list, or a removed index that is not a member makes the update invalid. A light client that missed `n` epochs applies `n` updates in sequence; an epoch proof replaces them by one.

### Epoch proof (optional)

A `LightClientEpochProof` proves this statement: there is a chain of checkpoints from `origin` to `justified` in which each checkpoint is justified by core target votes as EIP-8558 counts them, starting from the core committed in `origin_core_set_root`; `justified_state_root` is the state root of the `justified` block, `core_set_root` is the `core_root` of `justified.epoch` in that state, and `finalized` is the latest checkpoint finalized along that chain.

A light client accepts a proof when `origin` and `origin_core_set_root` match its trusted origin, the proof system and program hash are registered and the proof verifies, and the proof's checkpoints are not older than the stored ones. It then sets its justified and finalized checkpoints and loads the core of `justified.epoch` with a `CoreSetSnapshot` proven under `justified_state_root`. `justified.root` can name a block of an earlier epoch when the first slots of `justified.epoch` are empty; its state still holds the attesting set of `justified.epoch`. A light client MUST reject proof systems or program hashes it does not support; it then falls back to set updates. The registry starts empty.

The statement counts target votes with the balances committed in each epoch's `core_root`, while EIP-8558 justifies against the live balances of the core. Whether the proof carries the difference, proven against the justified state, or the statement is defined over the committed balances with a stated tolerance, is to be settled in the executable specification.

### Full nodes

Serving light-client data is optional for a beacon node, as it is today. A node that serves it MUST use the containers of this EIP, and MUST keep the core members of every attesting set it holds from the update that fixed the set, since their effective balances can change afterwards. For a head confirmation the node collects the single attestations of the attestation subnet, takes the core votes for the block or a descendant, groups them by `AttestationData` and orders them by position; it SHOULD prefer the heaviest members until the threshold is reached. For a set update it SHOULD serve one update per epoch, preferably for the first confirmed block of the epoch. Building epoch proofs is a separate capability; a node that offers it MUST produce proofs with a registered proof system and SHOULD cache one proof per justified checkpoint.

### Beacon API

All endpoints are optional and return SSZ or JSON, with the consensus version header, as the current light-client endpoints do. Their normative definitions go to the Beacon API specification; the names here are provisional.

| Method | Path | Returns |
| ------ | ---- | ------- |
| GET | `/eth/v1/beacon/light_client/core_bootstrap/{block_root}` | `LightClientCoreBootstrap` |
| GET | `/eth/v1/beacon/light_client/core_set_updates?start_epoch=&count=` | list of `LightClientCoreSetUpdate` |
| GET | `/eth/v1/beacon/light_client/head_confirmation` | `LightClientHeadConfirmation` for the current head |
| GET | `/eth/v1/beacon/light_client/head_confirmation/{block_id}` | `LightClientHeadConfirmation` for a given block |
| GET | `/eth/v1/beacon/light_client/epoch_proof?epoch=` | `LightClientEpochProof` (proof capability only) |

Event stream topics are `light_client_head_confirmation` and `light_client_core_set_update`, and `light_client_epoch_proof` where proofs are offered. A node that does not support an endpoint MUST answer `501 Not Implemented`.

### Networking

The gossip topics `light_client_head_confirmation` and `light_client_core_set_update` and the request/response messages for bootstraps, set updates by epoch range, head confirmations and epoch proofs by epoch mirror the current light-client networking and are defined in the executable specification.

## Rationale

**A core root per attesting set.** The state of a block of epoch `e` commits to the core of `e + 1` through its attesting sets. A light client that holds the core of `e` confirms a block of `e` and reads the next core from that block's state, so the chain of sets needs no proof system. A single field for the next epoch would carry the transition too; a root in every set also lets a client bootstrap from the root of its header's own epoch in the same state, and keeps one layout for all three sets.

**Confirmation is not fork choice.** Fork choice weighs latest votes with the core of the justified state and live balances. Head confirmation weighs one slot's votes with the core of the vote's epoch and the balances committed in its `core_root`. Both name the same validators while justification keeps up; the rule is a confirmation threshold, not a copy of fork choice.

**Relative threshold per slot.** The votes of one slot are weighed against the core weight on duty in that slot, so a confirmation needs two thirds of a committee drawn uniformly from the core. This needs the committee shuffle of the attesting set: the list shuffle over the attesting set costs about 3,000 SHA-256 calls per epoch, and the orbit indices and the randao mix come with the set update. An absolute threshold without the slot check could be met by any core members worth about two percent of the core, and members that skip their own duty in that epoch would not even be slashable.

**Native path mandatory, proofs optional.** Head confirmations and set updates only repackage data a node already holds, so they cost client teams little. Epoch proofs need a frozen proof system and proving hardware; making them mandatory would delay the whole protocol. Standardizing the statement now lets nodes that prove interoperate from the start.

**Statement, not circuit.** The public inputs and the statement are fixed; the proof system is a registered identifier plus a program hash. A new proof system or an audited circuit changes only the registry, not the containers.

**Bits over core positions.** One bit per core member is less than the validator indices that one slot's signers would need, and the positions fix the order of the signatures, so the verifier walks members and signatures in one pass.

**Execution binding.** Attesters of slot `s` have not seen the payload of slot `s`. The bid's `parent_block_hash` names the payload of the full parent, which they have verified. The cost is that the confirmed execution block trails the execution head by about half to one slot. Payload timeliness votes cannot close this gap under PQ Orbit: the committee includes orbit members whose keys are not in the core, its votes are no longer carried in blocks, and a member can send different votes to different nodes, so they leave no record a light client could check.

**What depends on PQ Orbit and what does not.** The store, the snapshot, the delta and the epoch-proof interface describe a committed set of voters, each with validator index, key and effective balance, and a delta between two such sets. They do not depend on which set that is. Under PQ Orbit it is the core of an epoch; under a post-quantum Gasper it would be the committees of an epoch or the registry, and under a decoupled consensus the registry for finality certificates and the head committee of a slot, if that committee is selected openly. The list bound is one constant for this reason. The Orbit-specific parts are the head confirmation, which weighs single XMSS signatures of core members, and the slot duty, which recomputes the committee shuffle of the attesting set. Where attestations reach the chain only as aggregated proofs, or where the head committee is selected by a private verifiable random function, the head confirmation becomes a proof of the same statement over the same committed set, and the epoch proof falls away once the protocol issues finality certificates itself. A later specification replaces these two parts and keeps the rest.

**Where the normative text goes.** Containers, rules and networking are in the consensus specifications next to the PQ feature, the endpoints in the Beacon API specification. This EIP describes the protocol and gives it a number for the fork's meta EIP.

## Backwards Compatibility

The sync-committee protocol of Altair ends at the fork that activates EIP-8558. The last sync-committee update confirms a header of the last pre-fork epoch, whose state has no attesting sets, and no committee the old client knows signs the first post-fork header. There is no trustless handover at the fork: a light client crosses it with a weak-subjectivity checkpoint from the first post-fork epochs, as a new client does, and loads a `LightClientCoreBootstrap` for it.

## Test Cases

Test vectors are generated with the executable specification. Each case names what the verifier must do.

| Case | Expected |
| ---- | -------- |
| Head confirmation with the threshold met, missed, or a signer twice | accepted, rejected, rejected |
| Two attestation groups with the same block root and different slots | rejected |
| Head chain with a slot out of order, or a vote earlier than its last header | rejected |
| Set bit beyond the last core member, or a confirmation without weight | rejected before any list access |
| Core smaller than the configured core size | accepted, weighed with the smaller core |
| Set updates of two missed epochs applied in sequence | accepted |
| Delta that removes and upserts one index, or carries a duplicate | rejected |
| Core weight changed since the last justification | epoch proof checked against the balances its statement names |
| Epoch proof older than the stored justified checkpoint | rejected, store unchanged |
| Native confirmation after a verified finality | finalized checkpoint unchanged |

## Reference Implementation

A verifier and a provider in colibri, an open-source stateless client in C, and the executable specification with its test vectors.

## Security Considerations

- **Head versus finality.** A head confirmation rests on two thirds of the core weight on duty in one slot, a committee drawn uniformly from the core, so forging one needs about two thirds of the core stake. A member that signs the forged vote and its honest one is slashable for a double vote once attester slashing is active again ([EIP-8560](./eip-8560.md) pauses it); a member that signs only the forged vote forgoes one epoch of rewards. Applications that move value SHOULD wait for an epoch proof of justification or finality, or use a higher threshold.
- **Native set updates.** Without epoch proofs, each new core is accepted on a head confirmation of one block of the previous epoch, not on proven justification. An attacker who can forge one head confirmation can also forge the state root behind it and hand the client a core of its own; the client then cannot verify honest updates any more and is lost until it bootstraps again. Light clients SHOULD compare set updates from several sources and SHOULD prefer an epoch proof for the set update where one is available.
- **Weak subjectivity.** The trusted checkpoint and the stored core MUST be within the weak-subjectivity period, which under PQ Orbit follows from core stake and core churn.
- **Slashed members.** A member slashed during an epoch stays in the stored set until the next update. Its vote may still count, bounded by the slashings of one epoch.
- **Provisional weights.** `core_root` carries effective balances as of the update that fixed the set, one effective-balance update before the set is used. Consensus weights can differ by one epoch of deposits, consolidations, withdrawals and penalties of core members. A bound in Gwei, and whether the head threshold needs a margin, is to be settled in the executable specification.
- **Key rotation.** If validators can switch their XMSS key with a delay longer than the lookahead of the attesting set, the new key is known when the set is fixed, and the core members SHOULD commit the key that is valid in the set's epoch.
- **Proof systems.** A flaw in a registered proof system or program breaks the optional levels. Registry entries need audits, and light clients SHOULD keep checking set updates natively as a cross-check.
- **Execution binding.** Accepting the bid's `block_hash` would let a builder commit to a fabricated execution header for the cost of its bid; EIP-7732 has no builder slashing for withheld or invalid payloads.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
