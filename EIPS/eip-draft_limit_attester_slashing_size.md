---
title: Limit Attester Slashing Size
description: Rejects blocks with an attester slashing in which either attestation lists more than one attesting index
author: Nico Flaig (@nflaig), Enrico Del Fante (@tbenr), Potuz (@potuz)
discussions-to: <URL>
status: Draft
type: Informational
created: 2026-12-11
---

## Abstract

A node treats a beacon block as invalid if it contains an attester slashing in which either attestation lists more than one attesting index, and ignores such a slashing received outside a block. The state transition function and all data structures are unchanged, so the limit is a soft fork that node software enforces by default. With the limit, forging an attester slashing takes the private key of the validator that is slashed, as it already does for a proposer slashing.

## Motivation

An attester slashing proves that validators signed two conflicting attestations. The proof consists of two indexed attestations, each with a list of validator indices and one Boneh-Lynn-Shacham (BLS) aggregate signature that is verified against the aggregate of the public keys of the listed validators. Every validator that appears in both lists is slashed. Since [EIP-7549](./eip-7549.md), an indexed attestation can list up to `MAX_VALIDATORS_PER_COMMITTEE * MAX_COMMITTEES_PER_SLOT` (131,072) validators, and a block can contain one attester slashing.

The effort needed to forge such a proof does not grow with the number of validators it slashes. An attacker can use the same list in both attestations, so that both signatures are verified against one public key, the aggregate of the keys of the listed validators. Whoever recovers the private key behind that aggregate can sign two conflicting attestations for the whole set.

A weakening of BLS signatures, whether through cryptanalytic progress or a quantum computer, would therefore endanger a large part of the validator set while recovering a key is still expensive. An adversary able to afford a single key recovery could slash up to 131,072 honest validators with it, and as many again with each further one.

Slashed validators stop counting towards justification and finalization at once while their balance still counts in the total, so slashing more than one third of the stake halts finality. They are forced to exit, lose 1/4096 of their effective balance immediately and cannot withdraw for 8,192 epochs. Half way through that period they lose a further share that grows with the total stake slashed in the 8,192 epochs before that point and reaches their entire balance when that total is one third of all stake. An attester slashing received over gossip additionally removes the validators it slashes from the fork choice before any block includes it.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

This specification refers to the following definitions of the consensus specifications, as modified by later upgrades: the containers [`AttesterSlashing`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/electra/beacon-chain.md#attesterslashing), [`IndexedAttestation`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/electra/beacon-chain.md#indexedattestation) and [`BeaconBlock`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/phase0/beacon-chain.md#beaconblock), the functions [`compute_epoch_at_slot`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/phase0/beacon-chain.md#compute_epoch_at_slot) and [`get_current_store_epoch`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/phase0/fork-choice.md#get_current_store_epoch), the fork choice handlers [`on_block`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/phase0/fork-choice.md#on_block) and [`on_attester_slashing`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/phase0/fork-choice.md#on_attester_slashing), and the gossip topics [`beacon_block`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/phase0/p2p-interface.md#beacon_block) and [`attester_slashing`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/phase0/p2p-interface.md#attester_slashing). The requirements below apply to a node that implements this EIP.

### Constants

| Name                            | Value        | Description                                                                     |
| ------------------------------- | ------------ | ------------------------------------------------------------------------------- |
| `MAX_ATTESTER_SLASHING_INDICES` | `2**0` (= 1) | Maximum number of attesting indices in each attestation of an attester slashing |

### Limit

An attester slashing is within the limit if `is_attester_slashing_within_limit` returns `True`, and is called oversized otherwise. A block is within the limit if `is_block_within_attester_slashing_limit` returns `True`.

```python
def is_attester_slashing_within_limit(attester_slashing: AttesterSlashing) -> bool:
    attestation_1 = attester_slashing.attestation_1
    attestation_2 = attester_slashing.attestation_2
    return (
        len(attestation_1.attesting_indices) <= MAX_ATTESTER_SLASHING_INDICES
        and len(attestation_2.attesting_indices) <= MAX_ATTESTER_SLASHING_INDICES
    )


def is_block_within_attester_slashing_limit(block: BeaconBlock) -> bool:
    return all(
        is_attester_slashing_within_limit(attester_slashing)
        for attester_slashing in block.body.attester_slashings
    )
```

### Activation

The limit takes effect at the activation epoch, which is [`GLOAS_FORK_EPOCH`](https://github.com/ethereum/consensus-specs/blob/dbc6c68e3607c217009fcec8ef56db3461978ff7/specs/gloas/fork.md#configs), the epoch at which the Gloas upgrade activates. On a network where the Gloas upgrade was active before nodes enforced the limit, the activation epoch is a later epoch agreed for that network.

A block is subject to the limit if `compute_epoch_at_slot(block.slot)` is greater than or equal to the activation epoch. An attester slashing received outside a block is subject to the limit if `get_current_store_epoch(store)` is greater than or equal to the activation epoch. A block from an earlier epoch is never subject to the limit, regardless of when a node processes it, and neither are the attester slashings it contains.

### Blocks

A node MUST treat a block as invalid if it is subject to the limit and not within it, however the block was obtained. `on_block` MUST fail for such a block, and `on_attester_slashing` MUST NOT be run for an oversized attester slashing in it. On the `beacon_block` topic, the validation result MUST be `REJECT` unless an `IGNORE` condition of the topic applies. A node MUST NOT include an oversized attester slashing in a block it produces, if that block is subject to the limit.

This EIP places no requirement on blocks that a node stores without importing them through `on_block`, such as blocks behind a trusted checkpoint. Whether a peer is penalized for serving a block that exceeds the limit in response to a request is left to the implementation.

### Attester Slashings Outside Blocks

The following rules apply to an oversized attester slashing that is subject to the limit and that a node received by any means other than inside a block.

- On the `attester_slashing` topic, the validation result MUST be `IGNORE`, and this condition MUST be evaluated before every other condition of the topic.
- The node MUST NOT run `on_attester_slashing` for it.
- The node MUST NOT broadcast it.

### Slashing Detection

An attester slashing within the limit consists of two attestations that each carry the signature of the slashed validator alone. Software that assembles attester slashings SHOULD therefore retain, for each validator, the attestations it receives that list only that validator, and SHOULD build every attester slashing from two of them. To receive such attestations from all validators, it SHOULD subscribe to all attestation subnets.

### Configuration

Enforcement of this specification MUST be enabled by default. An implementation MUST offer a configuration option that disables enforcement. A node with enforcement disabled behaves as if it did not implement this EIP, including for blocks it rejected earlier.

## Rationale

### Limit Value

With a limit of one, each attestation in an attester slashing is verified against the public key of a single validator, the one that is slashed. Forging the proof then takes the private key of that validator, so one recovered key slashes one validator. A proposer slashing already allows this: it is verified against the key of one validator, does not depend on that validator having been the proposer of the slot, and is not limited by this EIP. Under the limit an attester slashing gives an adversary nothing that a proposer slashing does not.

Attestations of a single validator are available as evidence, because the attestation subnets carry each vote with the signature of its validator alone before it is aggregated. For the 110 validators slashed by attester slashings in mainnet blocks from slot 12,523,627 to slot 15,038,051, nodes that monitor all attestation subnets recorded both conflicting votes in this form in 98 cases.

One attester slashing per block allows 32 validators to be slashed per epoch. The 573 attester slashings in mainnet blocks up to slot 15,850,015 slashed 576 validators, at most 36 of them within one epoch.

### Alternative Limits

A limit of zero, which rejects every attester slashing, protects no better than a limit of one. A forged proof within a limit of one takes the key of the slashed validator, and that key is enough for a proposer slashing in any case. A limit of zero would however suspend the penalty for every equivocation and stop equivocating validators from being removed from the fork choice.

A limit of 512 was considered because an aggregate of one committee fits it as long as a committee has at most 512 members, so that every attestation sent over gossip would remain usable as evidence. It keeps a multiplier of 512 on each recovered key, which at the maximum effective balance of [EIP-7251](./eip-7251.md) is 1,048,576 ether. Stake is concentrated enough for this to matter: at mainnet epoch 496,200 the 7,464 largest validators held one third of the stake, so 15 recovered keys would have sufficed to slash a third of it within 15 blocks.

Limits between two and the size of a committee have the drawbacks of both. Attestations are sent over gossip either with one signer or as the aggregate of a committee, which had about 347 members at that epoch, so such a limit admits no more of the evidence that nodes hold than a limit of one. It would let software merge single-validator attestations with identical data to slash several validators per block, at the price of the same multiple of damage per recovered key.

### Limit on List Length

Only validators present in both lists are slashed, so limiting the shorter list alone would bound what a single slashing can do. It would not bound what a recovered key can do. An attacker holding the private key behind the aggregate public key of a large set can sign one attestation for that set and pair it, in one slashing after another, with genuine attestations of its members. A single key recovery would then still slash the whole set, one validator per block. With both lists limited, a forged attestation covers one validator, and so does every slashing built on it.

Limiting both lists also reduces a slashing from up to 2 MiB of indices to two indices and removes the public key aggregation needed to verify it. The price is that a proof containing an aggregate is refused even though it slashes a single validator, which is why slashing detection software is asked to retain single-validator attestations.

### Block Invalidity

Declining to gossip or include oversized slashings would not be enough, because a proposer that does not follow the rule, or an adversary that proposes a block itself, could still include one. Making the block invalid means that an oversized slashing only takes effect if a majority of the stake builds on it. Raising or removing the limit later makes blocks valid that enforcing nodes reject, so it has to take effect at an epoch shared by all nodes as part of a network upgrade. It needs no state migration.

### Gossip Validation Results

An oversized attester slashing on the `attester_slashing` topic is ignored without penalty, because it can come from slashing detection software that predates the limit. It is checked first so that a node can drop it from two lengths, before the checks that record its validators as seen or verify its signatures. A block that exceeds the limit is rejected like any other invalid block, because relaying it spreads a block that enforcing nodes cannot import.

### Proposer Slashings

Proposer slashings are not limited. Each one is verified against the public key of a single validator and slashes only that validator, so the cost of forging them already grows with the number of validators slashed. The limit puts attester slashings on the same footing.

### Activation Epoch

Enforcement starts at an epoch shared by all nodes and not at the time a node is upgraded, so that the set of valid blocks changes for all enforcing nodes at the same slot. Tying it to a network upgrade also means that every node following the upgrade runs software that enforces the limit unless the operator opts out.

## Backwards Compatibility

This EIP narrows the set of valid blocks and changes neither the state transition function nor any data structure. A block that satisfies the limit is valid for every node, so nodes that do not enforce the limit follow the chain built by those that do, as long as the latter hold a majority of the stake.

Blocks from before the activation epoch are not affected. Of the 573 attester slashings in mainnet blocks up to slot 15,850,015, 476 contain an aggregate, so a node that applied the limit to those blocks could not process the chain from genesis.

Software that assembles attester slashings needs to change, because it typically pairs a single-validator attestation with an aggregate. Retaining single-validator attestations as the specification asks takes more storage than keeping one aggregate per vote. Until such software is updated, most of the offenses it detects cannot be included in a block.

## Test Cases

The following cases use a block that contains one attester slashing with the given number of attesting indices in each attestation. The last column states whether the block is valid for a node that enforces this EIP, all else being valid.

| `attestation_1` | `attestation_2` | Block epoch                      | Valid |
| --------------- | --------------- | -------------------------------- | ----- |
| 1               | 1               | At or after the activation epoch | Yes   |
| 2               | 1               | At or after the activation epoch | No    |
| 1               | 2               | At or after the activation epoch | No    |
| 2               | 2               | Before the activation epoch      | Yes   |

## Security Considerations

The limit does not stop forgeries, it makes their cost proportional to their effect: slashing `n` validators takes the private keys of `n` validators. This helps only while each further key recovery is costly. If a weakness allowed keys to be recovered cheaply after one initial computation, an adversary could slash any validator with a proposer slashing, and no limit on attester slashings would prevent it. The limit also does not cover other places where one aggregate public key stands for many validators, such as sync committee signatures.

The number of keys needed also depends on how the stake is distributed. With the maximum effective balance of EIP-7251, one third of the stake is held by at least one validator per 2,048 ether, which was about 7,200 validators on mainnet at epoch 496,200. A higher maximum effective balance lowers that number.

The limit restricts which genuine proofs can be used. An aggregate signature cannot be split into the signatures of its signers unless the signatures of all the others are known, so an offense can only be proven if both conflicting attestations are available with the offending validator as their only signer. A validator whose conflicting vote is published only inside an aggregate can neither be slashed for it nor removed from the fork choice. Publishing a vote in this way takes a second signer and either an aggregator duty in the same committee or a block proposed by the adversary, which can contain any aggregate. A group of validators can therefore equivocate without penalty while the limit is enforced, and holding it accountable requires lifting the limit at an agreed epoch.

Slashing detection software that predates this EIP does not reliably keep single-validator attestations and by default listens on a few attestation subnets only. Of the 118 attester slashings in mainnet blocks between the activation of EIP-7549 and slot 15,850,015, 104 contain an aggregate and would be refused. Until such software is updated, most equivocations go unpunished even where both votes were broadcast individually.

With one attester slashing per block, attester slashings slash at most one validator per block. If several thousand validators commit an offense and exit at once, those with a small balance can pass through the exit queue and become withdrawable before a proof against them is included. Including proofs in the order in which validators become withdrawable reduces the number that escape.

The limit is only safe when nodes holding a majority of the stake enforce it. Any proposer can put an oversized attester slashing in a block without forging anything, for example a proof against one of its own validators that contains an aggregate. Enforcing nodes reject that block and non-enforcing nodes accept it, so if the enforcing nodes are a minority, those that process the block stop following the chain until their operators disable enforcement. Adoption cannot be measured before activation, which is the reason enforcement is enabled by default and starts at the same epoch for all nodes.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
