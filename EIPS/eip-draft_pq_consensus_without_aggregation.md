---
title: Post-Quantum Consensus Without Aggregation
description: Carry XMSS signatures in blocks directly by limiting attesters to the largest validators and a rotating sample of the rest
author: Francesco D'Amato (@fradamt)
discussions-to: https://ethereum-magicians.org/t/the-fastest-path-to-pqai-consensus-pq-orbit/30718
status: Draft
type: Standards Track
category: Core
created: 2026-12-11
requires: 7251, 7732, 8061, 8148, 8205, 8483, 8530
---

## Abstract

This EIP lets the consensus layer adopt eXtended Merkle Signature Scheme (XMSS) signatures without a way to aggregate them. It builds on [EIP-8530](./eip-8530.md) and removes its attestation proofs. Instead, at most `CORE_SIZE + ORBIT_SIZE` validators attest in each epoch, and blocks carry their signatures directly. These are the core, `CORE_SIZE` validators chosen by effective balance that attest every epoch, and the orbit, `ORBIT_SIZE` validators drawn uniformly from the rest each epoch. Justification, finalization and fork choice count the votes of the core only. Orbit validators are paid at a scaled rate, so a validator outside the core earns in expectation the attestation rewards of one that attests every epoch. Every active, unslashed validator can still be selected to propose blocks. The maximum effective balance can be raised to `MAX_EFFECTIVE_BALANCE_PQ`, so that more stake fits in the core.

## Motivation

[EIP-8530](./eip-8530.md) replaces Boneh-Lynn-Shacham (BLS) signatures with XMSS signatures and relies on scalable transparent argument of knowledge (STARK) proofs to aggregate them. The proof system is new cryptography with demanding prover requirements, and the post-quantum migration cannot complete until it is ready. An XMSS signature is `XMSS_SIGNATURE_SIZE` bytes and cannot be aggregated natively, so hundreds of thousands of validators cannot each place a signature on chain in every epoch.

This EIP removes the dependency on proof aggregation. It keeps the existing consensus mechanism and limits how many validators attest per epoch, which bounds the signatures that a block has to carry. The cost is that less stake stands behind finality until stake consolidates into the core. This EIP is intended as an interim design that can ship before aggregation is ready and be replaced once it is.

## Specification

The consensus changes are specified in the consensus-specs repository:

- [Beacon chain](https://github.com/ethereum/consensus-specs/blob/b9f4367c7a97ca1adb3c982426a84c1cc8451286/specs/_features/pq/beacon-chain.md) changes.
- [Fork choice](https://github.com/ethereum/consensus-specs/blob/b9f4367c7a97ca1adb3c982426a84c1cc8451286/specs/_features/pq/fork-choice.md) changes.
- [Peer-to-peer](https://github.com/ethereum/consensus-specs/blob/b9f4367c7a97ca1adb3c982426a84c1cc8451286/specs/_features/pq/p2p-interface.md) changes.
- [Honest validator guide](https://github.com/ethereum/consensus-specs/blob/b9f4367c7a97ca1adb3c982426a84c1cc8451286/specs/_features/pq/validator.md) changes.
- [Honest builder guide](https://github.com/ethereum/consensus-specs/blob/b9f4367c7a97ca1adb3c982426a84c1cc8451286/specs/_features/pq/builder.md) changes.
- [Fork logic](https://github.com/ethereum/consensus-specs/blob/b9f4367c7a97ca1adb3c982426a84c1cc8451286/specs/_features/pq/fork.md) changes.
- [Weak subjectivity](https://github.com/ethereum/consensus-specs/blob/b9f4367c7a97ca1adb3c982426a84c1cc8451286/specs/_features/pq/weak-subjectivity.md) changes.

A summary of the changes follows.

### Parameters

| Name | Value |
| - | - |
| `XMSS_SIGNATURE_SIZE` | `Uint64(1894)` |
| `XMSS_RESERVED_LEAVES` | `Uint64(2**15)` (= 32,768) |
| `XMSS_DEPOSIT_PREFIX` | `Bytes12()` |
| `CORE_SIZE` | `Uint64(6144)` |
| `ORBIT_SIZE` | `Uint64(2**11)` (= 2,048) |
| `MAX_ATTESTATIONS_PQ` | `Uint64(2**4)` (= 16) |
| `MAX_ATTESTATION_SIGNATURES_PER_BLOCK` | `Uint64(2**10)` (= 1,024) |
| `MAX_EFFECTIVE_BALANCE_PQ` | `Gwei(2**13 * 10**9)` (= 8,192 ETH) |
| `PTC_SIZE_PQ` | `Uint64(2**5)` (= 32) |
| `ATTESTATION_SUBNET_COUNT_PQ` | `1` |
| `UNREGISTERED_VALIDATOR_WITHDRAWABILITY_DELAY` | `Epoch(2**14)` (= 16,384) |

These values are provisional. The size of the attesting set, its split between core and orbit, the per-block signature limit and the mechanism for raising the maximum effective balance are still under discussion, as is whether a validator can change its key after the fork.

### Changes to EIP-8530

This EIP keeps the key migration of [EIP-8530](./eip-8530.md), including its handling of legacy requests and pending deposits and the exit of unregistered validators and builders. It also keeps the verifiable random function (VRF) reveals for the random decentralized autonomous organization (RANDAO) mix, unsigned deposits, and the removal of sync committees, BLS withdrawal credential changes and payload attestations in blocks.

It removes attestation proofs and aggregation committees. The minimum attestation inclusion delay stays at one slot.

### Keys and Leaves

An XMSS public key is 36 bytes, as in [EIP-8483](./eip-8483.md), where EIP-8530 uses 32. At the fork, each XMSS public key registered through EIP-8483 replaces the BLS public key of its validator or builder, together with a validator's VRF root. A validator or builder that did not register takes a key derived from its BLS public key, which no one can sign with.

Existing execution layer requests name a validator by `XMSS_DEPOSIT_PREFIX` followed by its XMSS public key. The new preregistration and voluntary exit requests carry the bare XMSS public key. As in EIP-8530, a request that names a BLS public key is a legacy request. Legacy withdrawal and consolidation requests are ignored. A legacy deposit that creates a validator creates one that is exited at once, so its funds are returned. At the fork, each pending deposit for an existing validator is rewritten to name that validator's XMSS public key, so it still tops the validator up. A pending deposit for a new validator keeps its BLS public key and is processed as a legacy deposit.

Messages have no leaf derived from their slot or epoch. A signer uses a new leaf for every message. The first `XMSS_RESERVED_LEAVES` leaves of a key are reserved for the messages that system contracts verify, each at a fixed leaf: the proof of possession of a registration, a voluntary exit and a preregistration. The consensus layer rejects every signature at a reserved leaf.

### Deposits, Preregistrations and Exits

A deposit for a new validator names its XMSS public key, and the first 36 bytes of its signature field hold its VRF root. A deposit that names a key already in the registry tops up the validator that holds it. A new builder joins with a deposit that names its XMSS public key. This specification has no way for a validator or builder to change its key after the fork.

Preregistrations adapt [EIP-8205](./eip-8205.md) to XMSS, for validators and builders. A preregistration is signed with the XMSS key and verified by the system contract, so the request that reaches the consensus layer carries no signature. A validator preregistration binds the key to a VRF root as well as to withdrawal credentials. While a binding is active, a deposit for its key is discarded unless it matches the binding, and the deposit that matches consumes it.

Voluntary exits move to the execution layer. A validator signs its exit with its XMSS key and submits it to a system contract, which verifies the signature and emits a request without it. Anyone can submit a signed exit. Blocks no longer carry voluntary exits. This follows EIP-8531, a draft not yet in this repository, but with a 36-byte key, an `XMSS_SIGNATURE_SIZE` signature and the exit signed at leaf 1.

### Attesting Set

Only the validators of an epoch's attesting set are assigned to attestation committees in that epoch. The attesting set is the union of the core and the orbit. Its candidates are the active validators that are not slashed. The beacon state holds the attesting sets of the previous, current and next epochs. At the end of each epoch, the attesting set of the epoch after next is fixed from the effective balances and the seed known at that point, so attestation duties are known one epoch ahead, as proposer duties are.

An active validator outside the attesting set can still be selected to propose, can be slashed, and exits, withdraws and consolidates as any active validator does.

### Core Attester

The core holds up to `CORE_SIZE` candidates, chosen by rank. Candidates rank by effective balance, and ties are broken by a hash of the epoch's seed and the validator index. Membership is sticky. A member of the previous core that is still a candidate keeps its seat. A candidate that is not exiting enters the core by filling a free seat, or by displacing the lowest-ranked member when it ranks above it. A candidate with the same effective balance as that member can therefore displace it, so tied validators rotate through the core.

Entry is limited by a budget measured in effective balance. Each epoch the budget is half of the consolidation churn limit, plus the effective balance of the core members that exited or were slashed. An entrant that does not fit waits, and the unused budget carries over to the next epoch. When no entrant waits, nothing carries over.

During an inactivity leak, no validator enters the core unless it is empty. The budget keeps the effective balance of members that leave, up to `MAX_EFFECTIVE_BALANCE_PQ`, so their seats start to refill once the leak ends.

### Orbit Attester

The orbit holds `ORBIT_SIZE` candidates outside the core, drawn uniformly without replacement and without regard to effective balance, using a seed from the RANDAO mix. If fewer candidates remain, all of them are in the orbit. The orbit is drawn anew each epoch.

### Attestations

Attestations are not aggregated. Validators broadcast single attestations, and the proposer groups those with the same data into one attestation for its block. An attestation in a block keeps its aggregation bits, data and committee bits, and its signature field holds one XMSS signature for each attester, concatenated in order of validator index. An indexed attestation carries its signatures the same way. A block carries at most `MAX_ATTESTATIONS_PQ` attestations and at most `MAX_ATTESTATION_SIGNATURES_PER_BLOCK` attestation signatures, counting both attestations of each attester slashing it includes. With `CORE_SIZE + ORBIT_SIZE` attesters over `SLOTS_PER_EPOCH` slots, each slot has 256 attesters, so a block has room for the signatures of four slots.

### Justification and Fork Choice

Justification and finalization count only the target votes of the core, against the total effective balance of the core of the current epoch. Fork choice and fast confirmation weigh the votes of the core only. For the head, fork choice weighs the latest votes of the validators in the core of the justified checkpoint's state, which can include a vote cast on orbit duty by a validator that has since left the core. Orbit attestations are included in blocks and paid, and they count toward the payment quorum of a builder.

### Rewards and Penalties

A core validator receives the ordinary flag rewards and penalties, without a multiplier. The flag rewards and penalties of an orbit validator are multiplied by the number of candidates the orbit was drawn from, divided by the size of the orbit. The proposer reward for including an orbit attestation is scaled in the same way. Inactivity penalties are not scaled, and the inactivity score of an unslashed validator outside the core changes only in epochs in which it is in the orbit. The base reward is still computed from all active stake. The reward weight that sync committees held moves to the source and target flags.

### Churn

Churn limits for activations, exits and consolidations keep the formulas of [EIP-8061](./eip-8061.md), but are computed from the stake of the attesting set, not from all active stake. The proportional slashing penalty is measured against the stake of the attesting set, while slashed validators outside it still add to the slashed total. The builder payment quorum is also measured against the stake of the attesting set. The weak subjectivity period is computed from the stake of the core and includes the core entry churn.

### Maximum Effective Balance

The maximum effective balance of a validator with compounding withdrawal credentials can be raised above `MAX_EFFECTIVE_BALANCE_ELECTRA`, up to `MAX_EFFECTIVE_BALANCE_PQ`. The chosen maximum is stored in the two bytes of the withdrawal credentials that [EIP-8148](./eip-8148.md) uses for its sweep threshold. Only this encoding is taken from EIP-8148, not its request for changing the threshold. A stored value outside the range from `MAX_EFFECTIVE_BALANCE_ELECTRA` to `MAX_EFFECTIVE_BALANCE_PQ` means `MAX_EFFECTIVE_BALANCE_ELECTRA`. The deposit that creates a validator can set the value, including a deposit made before the fork. A top-up does not change it.

Validators can also consolidate at the fork. Before the fork, a validator can register the BLS public key of a target validator in place of an XMSS key. Unlike in [EIP-8483](./eip-8483.md) as written, this entry needs no proof of possession, and validators with `0x01` credentials can register too. The target must have registered its own key before the source's entry is processed, or the entry is ignored. The fork merges the source into the target without consuming churn if the target registered a key, has compounding withdrawal credentials and the same withdrawal address. Otherwise the source is exited as an unregistered validator. A target that is merged above `MAX_EFFECTIVE_BALANCE_ELECTRA` takes `MAX_EFFECTIVE_BALANCE_PQ` as its maximum. After the fork, consolidations use [EIP-7251](./eip-7251.md) requests and the consolidation churn limit.

### Proposers and the Payload Timeliness Committee

Proposers are drawn from all candidates, whether or not they are in the attesting set, weighted by effective balance as today. The payload timeliness committee (PTC) of [EIP-7732](./eip-7732.md) has `PTC_SIZE_PQ` positions, sampled by effective balance from the attestation committees of its slot, so a validator can hold more than one. Its votes are broadcast and used by fork choice but are not included in blocks. Fork choice overrules a boosted proposer that built on the empty payload only if both the timeliness and the data availability votes favor the payload by a margin larger than the proposer boost.

### Networking

There is one attestation subnet, and every node subscribes to it. The aggregate attestation topic is no longer used, and nodes no longer advertise sync committee subnets. The attester slashing topic rejects a slashing that carries more than `MAX_ATTESTATION_SIGNATURES_PER_BLOCK` signatures. Because every attesting index has its own signature, a larger slashing can be split into smaller valid ones.

### Fork Transition

At the fork, validators that registered a consolidation are merged into their targets first. Keys are then migrated, and unregistered validators are exited without consuming churn. As in [EIP-8530](./eip-8530.md), they become withdrawable `UNREGISTERED_VALIDATOR_WITHDRAWABILITY_DELAY` epochs after the fork unless they were due sooner, slashed validators keep their withdrawable epoch, and validators with `0x00` withdrawal credentials have no withdrawal address, so their funds stay locked.

The core of the first epoch is the `CORE_SIZE` highest-ranked registered active validators, with no entry budget applied, and the following epoch keeps that core. No attestation with a target before the fork epoch can be included after the fork. The last epoch before the fork is therefore justified only if its own processing justifies it, and its attesters are not rewarded for it. The proposer lookahead is recomputed so that no slot is assigned to a validator that the fork exits. Each stored PTC keeps its first `PTC_SIZE_PQ` positions, and the positions held by unregistered validators miss their votes. Committees for the epochs around the fork change at the fork, so duties are recomputed from the upgraded state.

The exit queue restarts, since every validator that was exiting is unregistered and is exited by the fork. Pending deposits are rewritten as described above. Pending consolidations keep their order. A pending consolidation into a merged source, or a pending partial withdrawal from it, moves to its target.

## Rationale

### Why not wait for proof aggregation?

EIP-8530 requires proposers to obtain a STARK proof covering the attestations in each block. Carrying individual signatures removes proof generation and merging from the block-production path, so the post-quantum migration does not wait for the prover. This EIP is meant to be temporary. Once aggregation is ready, every validator can attest in every epoch again and the attesting set can be removed.

### Why not raise the minimum activation balance instead?

A high minimum balance would also bound the number of attesters, but it would push small validators out of the validator set. This EIP keeps `MIN_ACTIVATION_BALANCE` at 32 ETH, so entry stays permissionless and registered small validators remain active.

### Why give most seats to the largest validators?

A signature costs the same block space whatever stake it represents. Giving seats to the validators with the largest balances puts the most stake behind finality for a fixed number of signatures. The orbit is kept small so that it takes little from this.

### Why raise the maximum effective balance?

With `MAX_EFFECTIVE_BALANCE_ELECTRA` per seat, the core cannot hold more than about 12.6 million ETH. With `MAX_EFFECTIVE_BALANCE_PQ` per seat, it can hold about 50 million ETH, so operators that consolidate can bring most stake behind finality.

### Why keep an orbit?

The alternative is to give every seat to the largest validators and pay the others a share of attester rewards without attesting. That pays validators for no duty, needs a tuned gap between the two rates, and lets new validators join only by reaching a seat. The orbit keeps small validators attesting, only less often, pays only for attesting, and lets validators join as today, at a small cost to the stake behind finality.

### Why draw proposers from all validators?

Censorship resistance at the level of proposers depends on who proposes blocks, not on who attests. Every active, unslashed validator is selected to propose in proportion to its effective balance, as today, whether or not it is in the attesting set, so a transaction that one proposer censors can be included by the next.

### Why limit entry into the core?

Two conflicting finalized checkpoints make at least a third of the core's stake slashable only if the core changes slowly. The entry budget puts changes to the core under a churn limit of their own, which the weak subjectivity period accounts for.

## Backwards Compatibility

This EIP changes consensus rules and requires a hard fork. It inherits the incompatibilities of [EIP-8530](./eip-8530.md), with requests that carry a 36-byte key. Voluntary exits are submitted to the execution layer and no longer broadcast on the consensus layer. Most validators stop attesting every epoch, so tooling that treats a missing attestation as a fault must first check whether the validator was in the attesting set. Reward estimates for validators outside the core must account for infrequent, scaled payments. Churn limits are computed from less stake than before the fork whenever the attesting set holds less than all active stake, so exit and consolidation queues can move more slowly. Software that follows aggregate attestation gossip must switch to single attestations.

## Security Considerations

### Stake Behind Finality

Only the core finalizes. If all `CORE_SIZE` seats hold `MAX_EFFECTIVE_BALANCE_ELECTRA`, the core holds about 12.6 million ETH, and two conflicting finalized checkpoints make at least about 4.2 million ETH slashable, less what entered or left the core between them. This rises as stake consolidates, up to `MAX_EFFECTIVE_BALANCE_PQ` per seat. The economic security of the chain therefore depends on how much stake consolidates before and after the fork, and it should be measured before the fork is scheduled.

An operator that keeps its validators outside the core earns the same expected attestation rewards per ETH, while only a small part of its stake has signing duties in any given epoch, which lowers its exposure to accidental slashing. It may therefore prefer not to consolidate. Whether consolidation needs an incentive of its own is an open question.

### Stake Concentration

Because the core is chosen by balance, an operator whose stake is in the core holds a larger share of the core's stake than of all stake whenever part of the stake stays outside the core. Operators that consolidate early gain weight in finality and fork choice, so censorship resistance at the level of fork choice can be weaker than today while the core is concentrated.

### Churn Limits

Churn limits follow the stake of the attesting set but apply to all validators. With `CORE_SIZE + ORBIT_SIZE` attesters at `MAX_EFFECTIVE_BALANCE_ELECTRA` each, the exit churn limit is 512 ETH per epoch, the consolidation churn limit is 256 ETH per epoch, and the core entry budget grows by 128 ETH per epoch. If the attesting set holds less than about 2.2 million ETH, the consolidation churn limit is at most `MIN_ACTIVATION_BALANCE` and new consolidations between two validators are rejected, which slows rebuilding the core after a large loss of stake.

### Reward Variance

A validator outside the core earns attestation rewards only in the epochs in which it is drawn. With 200,000 candidates outside the core, a validator is drawn about once every 98 epochs, or about every ten hours. Its flag penalties are scaled as its rewards are, so missing its attestation in one orbit epoch costs as much as a core validator loses over many epochs.

### Orbit Selection

The orbit is drawn with a seed from the RANDAO mix. A proposer cannot grind its reveal but can withhold its block to change the seed, as it can for committee selection today. Orbit membership carries no weight in finality or fork choice, but the same seed breaks ties in the ranking for the core.

### Block Space

A block has room for the signatures of four slots, so after a run of missed slots the backlog clears by at most three slots per block, and less with many distinct attestation data or attester slashings. Attestations not included within their inclusion window are lost. The proposer chooses which signatures to include, with honest proposers favoring recent slots and larger groups, and delaying an orbit validator's attestation costs it a scaled reward, so proposers have more influence over the income of small validators than today.

### Payload Timeliness Votes

Since blocks no longer carry PTC votes, a PTC member can send different votes to different nodes. The vote margin makes it harder for such members to turn attesters against an honest proposer that built on the empty payload. In turn, with `PROPOSER_SCORE_BOOST` at 40 and 32 positions, a boosted proposer that builds on the empty payload and controls 10 positions can orphan a timely payload, where it needed half before.

### Signing State

The leaf reuse risk of [EIP-8530](./eip-8530.md) is larger here, since no leaf is derived from the message. The signer's record of used leaves is the main protection, so it must be written before a signature is released and move with the key. Restoring a backup, migrating a validator or running two signers for one key can each reuse a leaf. A validator and a builder must not share a key, since their leaf records are separate and the beacon chain does not check this. A voluntary exit or preregistration submitted again must reuse the same signed bytes. A validator must also keep its VRF seed, since its VRF root cannot change.

### Deposits Across the Fork

After the fork, a deposit for a new validator is not verified, and only a preregistration protects it from being front-run. A deposit for a new validator made before the fork under BLS rules that is still pending at the fork has no preregistration and is then processed without a signature check. If an attacker's deposit for the same BLS public key is ahead of it in the queue and also still pending at the fork, it creates the validator with the attacker's withdrawal credentials. The validator is exited at once, since it has no usable key, and the later deposit tops it up, so both deposits are withdrawn to the attacker.

### Registrations at the Fork

Keys are taken from the registrations in the state at the fork, with no finality check. A registration that changed after the last finalized checkpoint before the fork can give a validator different keys on two branches, and since this specification has no way to change a key, the difference persists. A conflict whose last shared finalized checkpoint is before the fork does not hold the stake of those validators accountable. Scheduling the fork shortly after a finalized epoch limits this to the registrations of the last few epochs.

### Fork Choice at the Fork

Until the justified checkpoint reaches the fork epoch, fork choice weighs votes with the core of the justified state, upgraded in its own epoch, which can differ from the core formed at the fork. Votes of validators that join the core only at the fork then carry no weight, and the proposer boost alone can decide the head. Activating the fork only after a recent epoch is finalized limits the difference.

### Denial of Service

Every node receives every single attestation, about 0.48 MB of signatures per slot, and a block can carry about 1.94 MB of attestation signatures. Invalid messages cost peers more bandwidth than with BLS, as described in [EIP-8530](./eip-8530.md).

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
