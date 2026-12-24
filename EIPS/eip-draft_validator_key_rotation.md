---
title: Post-Quantum Validator Key Rotation
description: Let a validator's execution address replace the validator's XMSS key and VRF root without exiting
author: Satyajit Das (@satushh), Terence (@terencechain)
discussions-to: https://ethereum-magicians.org/t/eip-draft-post-quantum-validator-key-rotation/30932
status: Draft
type: Standards Track
category: Core
created: 2026-12-18
requires: 7685, 8483, 8530
---

## Abstract

[EIP-8530](./eip-8530.md) gives every validator an eXtended Merkle Signature Scheme (XMSS) public key and a verifiable random function (VRF) root, and neither can be changed afterwards. This EIP lets the validator's execution address replace both in place. It keeps the registration request and system contract of [EIP-8483](./eip-8483.md) in use after the migration to XMSS. A request that names an existing validator and proves possession of a new key becomes a key rotation. The consensus layer applies it at an epoch boundary, once the request is finalized and a per-epoch limit allows it. The validator keeps its index, its balance and its duties, and its previous key stays valid as slashing evidence for `PREVIOUS_KEY_RETENTION_EPOCHS`.

## Motivation

An XMSS key is consumable. It is a tree of one-time keys, called leaves, and its signer must never sign two different messages at the same leaf. Unlike a BLS key, it can therefore need replacing while its validator is still validating:

* The leaves run out. The [Izar validator guide](https://github.com/ethereum/consensus-specs/blob/ce7e716e50f4337cd40038257d9517ed2bd9b950/specs/izar/validator.md) says that once every leaf is used "the validator must rotate its key", and the consensus layer has no operation that does it. Keys that cover fewer leaves are cheaper to generate and run out sooner. The threshold keys proposed for distributed validators are generated leaf by leaf in a multi-party computation, so they are sized for a few years of duties, not for the lifetime of a validator.
* The record of used leaves is lost. After a failed migration or a restore from an old backup, the signer no longer knows which leaves are unused, and no leaf is safe to sign at.
* A leaf has been used twice. With the parameters of EIP-8483, forging a signature at a leaf that signed two messages takes about `2**72` hash evaluations, and about `2**49` at a leaf that signed three (see [Leaf reuse](#leaf-reuse)). A signature is valid at any leaf, so the key is weakened for every kind of message. The first number leaves time to act and the second does not, so such a key should be retired at once.

EIP-8483 provides for this before the migration. A later registration replaces an earlier one, which in its words lets owners "rotate their PQ material before the migration fork", and it tells an owner whose leaf was reused to register a new key. After the migration, registrations are no longer processed.

The only way left to change a key is to move the stake to another validator, by an exit and a new deposit or by a consolidation into a validator created for the purpose. A consolidation leaves the stake idle for at least `MIN_VALIDATOR_WITHDRAWABILITY_DELAY`, 256 epochs or about 27 hours, on top of the consolidation queue, and it needs a second funded validator. [EIP-8558](./eip-8558.md) lists whether a validator can rotate its XMSS key after the migration as an open question.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

This EIP is meant for the fork after the one that activates EIP-8530. It can also activate together with EIP-8530.

### Constants

| Name | Value | Comment |
| - | - | - |
| `PREVIOUS_KEY_RETENTION_EPOCHS` | `Epoch(2**12)` (= 4,096) | Epochs for which the record of a rotation is kept after it takes effect, about 18 days (provisional) |

`VALIDATOR_PQ_REGISTRATION_REQUEST_TYPE`, `VALIDATOR_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS` and `MAX_VALIDATOR_PQ_REGISTRATION_REQUESTS_PER_BLOCK` are the constants of EIP-8483.

### Execution layer

From the activation of this EIP, the execution layer makes the system call of EIP-8483 to `VALIDATOR_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS` at the end of every block, with empty calldata, and includes the records it returns as an [EIP-7685](./eip-7685.md) request of type `VALIDATOR_PQ_REGISTRATION_REQUEST_TYPE`. A system call with empty calldata also enables the queue of the contract again if an earlier fork disabled it.

The contract, its fee, its queue and the leanXMSS verifier contract are unchanged, and the rules of EIP-8483 for the system call apply as they did before the migration. This EIP does not use the builder contract of EIP-8483.

To rotate a key, the execution address of a validator calls the contract with the 2,394-byte input that EIP-8483 defines for a registration:

| Bytes | Field | Content |
| - | - | - |
| `0:48` | `validator_pubkey` | 8 zero bytes, then the validator's current XMSS public key |
| `48:88` | `pq_data[0:40]` | The new XMSS public key |
| `88:128` | `pq_data[40:80]` | The new VRF root, or the current one to keep it |
| `128:130` | `sweep_threshold` | Ignored by the consensus layer, SHOULD be zero |
| `130:2394` | `signature` | Proof of possession of the new key |

The new key must be unused, so a request that only changes the VRF root also replaces the key.

The contract verifies the proof of possession as before. It is a signature by the new key, at any leaf, of `keccak256(POP_DOMAIN ++ chain_id.to_bytes(32, 'big') ++ validator_pubkey ++ pq_data[0:40]) ++ b'\x00' * 8`.

The 128-byte input of EIP-8483 asked for a consolidation at the migration and has no meaning after it. The consensus layer ignores the requests it produces.

### Consensus layer

The changes below are written against the [Izar specification](https://github.com/ethereum/consensus-specs/blob/ce7e716e50f4337cd40038257d9517ed2bd9b950/specs/izar/beacon-chain.md). Types, constants and functions that are not defined here are those of that specification.

#### Containers

##### Modified `ValidatorPQRegistrationRequest`

```python
class ValidatorPQRegistrationRequest(Container):
    source_address: ExecutionAddress
    # [Modified]
    # 8 zero bytes, then the validator's current (old) XMSS key
    validator_pubkey: Bytes48
    # The new XMSS key, then the new VRF root
    pq_data: Bytes80
    sweep_threshold: Uint16
```

##### New `KeyRotation`

```python
class KeyRotation(Container):
    validator_index: ValidatorIndex
    # The key that the validator held when the rotation was requested
    previous_pubkey: XMSSPubkey
    # The key that the validator holds from `epoch`
    pubkey: XMSSPubkey
    # The VRF root that the validator holds from `epoch`
    vrf_root: VRFRoot
    # The slot in which the request was processed
    slot: Slot
    # The turn of the rotation in the rotation queue
    earliest_epoch: Epoch
    # The first epoch of the new key, `FAR_FUTURE_EPOCH` until the request is finalized
    epoch: Epoch
```

##### New `KeyRotations`

```python
class KeyRotations(ProgressiveList[KeyRotation]):
    """
    The key rotations stored in the beacon state, at most one per validator.
    """

    LIMIT = None
```

##### Modified `BeaconState`

`BeaconState` gets three fields after its last one. At the fork the first two are zero and the list is empty.

```python
class BeaconState(ProgressiveContainer):
    # ... the fields of the Izar `BeaconState`, unchanged ...
    # [New]
    key_rotation_balance_to_consume: Gwei
    # [New]
    earliest_key_rotation_epoch: Epoch
    # [New]
    key_rotations: KeyRotations
```

#### Helpers

##### New `get_key_rotation`

```python
def get_key_rotation(state: BeaconState, index: ValidatorIndex) -> KeyRotation | None:
    """
    Return the key rotation of the validator at ``index``, if any.
    """
    for rotation in state.key_rotations:
        if rotation.validator_index == index:
            return rotation
    return None
```

##### New `get_signing_pubkey`

```python
def get_signing_pubkey(state: BeaconState, index: ValidatorIndex, epoch: Epoch) -> XMSSPubkey:
    """
    Return the key with which the validator at ``index`` signs its messages of
    ``epoch``.
    """
    rotation = get_key_rotation(state, index)
    if rotation is None:
        return state.validators[index].pubkey
    if epoch < rotation.epoch:
        return rotation.previous_pubkey
    return rotation.pubkey
```

##### New `get_slashing_pubkeys`

```python
def get_slashing_pubkeys(state: BeaconState, index: ValidatorIndex) -> Sequence[XMSSPubkey]:
    """
    Return the keys whose signatures are slashing evidence against the
    validator at ``index``.
    """
    rotation = get_key_rotation(state, index)
    if rotation is None:
        return [state.validators[index].pubkey]
    return [rotation.previous_pubkey, rotation.pubkey]
```

##### New `is_valid_slashing_signature`

```python
def is_valid_slashing_signature(
    state: BeaconState, index: ValidatorIndex, signing_root: Bytes40, signature: XMSSSignature
) -> bool:
    """
    Check if ``signature`` is slashing evidence that the validator at
    ``index`` signed ``signing_root``.
    """
    return any(
        xmss_verify(pubkey, signing_root, signature)
        for pubkey in get_slashing_pubkeys(state, index)
    )
```

##### New `get_validator_index_of_pubkey`

```python
def get_validator_index_of_pubkey(state: BeaconState, pubkey: XMSSPubkey) -> ValidatorIndex | None:
    """
    Return the index of the validator that holds ``pubkey``, or that a key
    rotation names with it, if any.
    """
    validator_pubkeys = [validator.pubkey for validator in state.validators]
    if pubkey in validator_pubkeys:
        return ValidatorIndex(validator_pubkeys.index(pubkey))
    for rotation in state.key_rotations:
        if pubkey in (rotation.previous_pubkey, rotation.pubkey):
            return rotation.validator_index
    return None
```

##### New `get_key_rotation_churn_limit`

```python
def get_key_rotation_churn_limit(state: BeaconState) -> Gwei:
    """
    Return the balance whose signing key can change per epoch. It has the
    size of the consolidation churn limit and is accounted for separately.
    """
    return get_consolidation_churn_limit(state)
```

##### New `compute_key_rotation_epoch_and_update_churn`

```python
def compute_key_rotation_epoch_and_update_churn(
    state: BeaconState, rotation_balance: Gwei
) -> Epoch:
    earliest_key_rotation_epoch = max(
        state.earliest_key_rotation_epoch, compute_activation_exit_epoch(get_current_epoch(state))
    )
    per_epoch_key_rotation_churn = get_key_rotation_churn_limit(state)
    # New epoch for key rotations
    if state.earliest_key_rotation_epoch < earliest_key_rotation_epoch:
        key_rotation_balance_to_consume = per_epoch_key_rotation_churn
    else:
        key_rotation_balance_to_consume = state.key_rotation_balance_to_consume

    # The rotation does not fit in the current earliest epoch
    if rotation_balance > key_rotation_balance_to_consume:
        balance_to_process = rotation_balance - key_rotation_balance_to_consume
        additional_epochs = (balance_to_process - 1) // per_epoch_key_rotation_churn + 1
        earliest_key_rotation_epoch += Epoch(additional_epochs)
        key_rotation_balance_to_consume += additional_epochs * per_epoch_key_rotation_churn

    # Consume the balance and update state variables
    state.key_rotation_balance_to_consume = key_rotation_balance_to_consume - rotation_balance
    state.earliest_key_rotation_epoch = earliest_key_rotation_epoch

    return state.earliest_key_rotation_epoch
```

#### Key rotation requests

`apply_parent_execution_payload` processes `requests.validator_pq_registrations` again, after the builder exit requests and before the validator preregistration requests, with the function below. A request that fails a check is ignored.

##### Modified `process_validator_pq_registration_request`

```python
def process_validator_pq_registration_request(
    state: BeaconState, request: ValidatorPQRegistrationRequest
) -> None:
    """
    Record a key rotation for the validator with ``request.validator_pubkey``.
    """
    # A request that names a BLS public key was made for the migration
    if is_legacy_pubkey(request.validator_pubkey):
        return
    # So was a request whose PQ data starts with 32 zero bytes, a consolidation
    if request.pq_data[:32] == Bytes32():
        return
    # If there is too little key rotation churn, requests are ignored
    if get_key_rotation_churn_limit(state) <= MIN_ACTIVATION_BALANCE:
        return
    validator_pubkeys = [validator.pubkey for validator in state.validators]
    request_pubkey = XMSSPubkey(request.validator_pubkey[8:])
    if request_pubkey not in validator_pubkeys:
        return
    index = ValidatorIndex(validator_pubkeys.index(request_pubkey))
    validator = state.validators[index]
    # Verify the request comes from the validator's execution address
    if validator.execution_address != request.source_address:
        return
    # Verify the validator is active and has not initiated an exit
    if not is_active_validator(validator, get_current_epoch(state)):
        return
    if validator.exit_epoch != FAR_FUTURE_EPOCH:
        return
    # Verify the validator has no key rotation in the state
    if get_key_rotation(state, index) is not None:
        return
    # Verify no validator holds the new key and no key rotation names it
    pubkey = XMSSPubkey(request.pq_data[:40])
    if get_validator_index_of_pubkey(state, pubkey) is not None:
        return
    # Verify the new key is not preregistered and no pending deposit names it
    if get_validator_preregistration(state, pubkey) is not None:
        return
    if is_pending_validator(state.pending_deposits, pubkey):
        return
    # The rotation takes its turn in the rotation queue
    earliest_epoch = compute_key_rotation_epoch_and_update_churn(state, validator.effective_balance)
    state.key_rotations.append(
        KeyRotation(
            validator_index=index,
            previous_pubkey=validator.pubkey,
            pubkey=pubkey,
            vrf_root=VRFRoot(request.pq_data[40:]),
            slot=state.slot,
            earliest_epoch=earliest_epoch,
            epoch=FAR_FUTURE_EPOCH,
        )
    )
```

#### Epoch processing

`process_epoch` calls `process_key_rotations` as its last step.

##### New `process_key_rotations`

```python
def process_key_rotations(state: BeaconState) -> None:
    """
    Schedule the key rotations whose requests are finalized, apply those that
    take effect in the next epoch and remove those that are old enough.
    """
    current_epoch = get_current_epoch(state)
    next_epoch = current_epoch + 1
    finalized_slot = compute_start_slot_at_epoch(state.finalized_checkpoint.epoch)
    rotations = []
    for rotation in state.key_rotations:
        if rotation.epoch == FAR_FUTURE_EPOCH:
            # Schedule the rotation once its request is finalized
            if rotation.slot <= finalized_slot:
                rotation = KeyRotation(
                    validator_index=rotation.validator_index,
                    previous_pubkey=rotation.previous_pubkey,
                    pubkey=rotation.pubkey,
                    vrf_root=rotation.vrf_root,
                    slot=rotation.slot,
                    earliest_epoch=rotation.earliest_epoch,
                    epoch=max(
                        rotation.earliest_epoch, compute_activation_exit_epoch(current_epoch)
                    ),
                )
        elif rotation.epoch == next_epoch:
            # The validator holds its new key and VRF root from the next epoch
            validator = state.validators[rotation.validator_index]
            validator.pubkey = rotation.pubkey
            validator.vrf_root = rotation.vrf_root
        elif next_epoch >= rotation.epoch + PREVIOUS_KEY_RETENTION_EPOCHS:
            # The previous key is no longer needed, and its pending deposits go to the new key
            for deposit in state.pending_deposits:
                pubkey = compute_deposit_pubkey(deposit.pubkey, deposit.withdrawal_credentials)
                if pubkey == rotation.previous_pubkey:
                    deposit.pubkey = Bytes48(XMSS_DEPOSIT_PREFIX + rotation.pubkey)
            continue
        rotations.append(rotation)
    state.key_rotations = KeyRotations(data=rotations)
```

A rotation waits for two things. When its request is processed it takes its turn in the rotation queue, as a consolidation does in the consolidation queue, and `earliest_epoch` records that turn. Once the slot of its request is finalized, the condition that a pending deposit also waits for, it is scheduled for its turn, or for `compute_activation_exit_epoch(current_epoch)` if its turn comes sooner. That epoch is `1 + MAX_SEED_LOOKAHEAD` epochs ahead, as for an activation. A recorded rotation takes effect even if its validator has since initiated an exit, been slashed or been consolidated into another validator.

#### Signatures

A signature of the validator at `index` over a message of the epoch `epoch` MUST be verified against `get_signing_pubkey(state, index, epoch)`. The epoch of an attestation is its target epoch, and the epoch of any other message is that of the slot it is for, such as the proposal slot of proposer preferences. The rule holds wherever the signature is verified: in the state transition, in fork choice, in gossip validation, in a block and inside an aggregate proof.

`state` is a state of the branch that the message belongs to, not the head of the node that verifies it, advanced to the slot of the message, since an epoch transition in between can schedule a rotation. In gossip validation it is the post-state of the parent of a block, or of the block that an attestation or a payload attestation names, advanced in this way. Equivalent shortcuts are allowed.

`process_key_rotations` writes a new key and VRF root into the registry at the start of their first epoch. Functions that verify a message of the current slot against `state.validators[index].pubkey`, such as `verify_block_signature`, need no change, and neither does `is_valid_vrf_proof`.

A node that checks an older message against a later state, as `verify_backfilled_execution_payload_envelope_signature` does for self-built envelopes, MUST also use `get_signing_pubkey` for the epoch of the message. If the state is more than `PREVIOUS_KEY_RETENTION_EPOCHS` epochs after the message, a rotation in between may have left no record, so the node skips the check, as that function already does for a builder whose key it cannot know.

A signature in a proposer slashing or an attester slashing is valid if `is_valid_slashing_signature` accepts it for its signer, whatever the epoch of the signed message. Only slashing evidence accepts both keys of a record. An attestation outside a slashing MUST be verified against `get_signing_pubkey` alone, even where it shares a helper such as `is_valid_indexed_attestation` with slashings.

##### Modified `process_proposer_slashing`

```python
def process_proposer_slashing(state: BeaconState, proposer_slashing: ProposerSlashing) -> None:
    header_1 = proposer_slashing.signed_header_1.message
    header_2 = proposer_slashing.signed_header_2.message
    # Verify header slots match
    assert header_1.slot == header_2.slot
    # Verify header proposer indices match
    assert header_1.proposer_index == header_2.proposer_index
    # Verify the headers are different
    assert header_1 != header_2
    # Verify the proposer is slashable
    proposer = state.validators[header_1.proposer_index]
    assert is_slashable_validator(proposer, get_current_epoch(state))
    # Verify signatures
    for signed_header in (proposer_slashing.signed_header_1, proposer_slashing.signed_header_2):
        domain = get_domain(
            state, DOMAIN_BEACON_PROPOSER, compute_epoch_at_slot(signed_header.message.slot)
        )
        signing_root = compute_signing_root(signed_header.message, domain)
        # [Modified]
        assert is_valid_slashing_signature(
            state, header_1.proposer_index, signing_root, signed_header.signature
        )
    slash_validator(state, header_1.proposer_index)
```

##### Attester slashings

The Izar specification does not yet define how an indexed attestation proves the signatures of its attesters. Whatever the form, the following holds for both indexed attestations of an attester slashing:

* The signature of each attester is valid if `is_valid_slashing_signature` accepts it for that attester and the signing root of the attestation data.
* The key is chosen for each attester and each attestation separately. The two attestations of a slashing MAY be signed with different keys of the same attester.
* An indexed attestation that carries one signature per attester needs nothing more.
* An indexed attestation that carries an aggregate proof MUST also carry, for each attester, the key that the proof was made for. The proof is verified against the keys so carried, and each of them MUST be in `get_slashing_pubkeys(state, index)` of the state that checks the evidence. A position in that list would not do: block processing, fork choice and gossip check evidence against different states, which disagree on the list when a record is removed.

#### Deposits and other requests

`apply_pending_deposit`, `process_pending_deposits` and `process_validator_preregistration_request` search the registry for a validator that holds a given key. They MUST use `get_validator_index_of_pubkey` instead. A deposit for a key that a rotation names therefore tops up the validator of that rotation, and such a key cannot be preregistered.

Withdrawal, consolidation, voluntary exit and set sweep threshold requests are unchanged. They name a validator by the key that the registry holds for it.

#### Validator

A validator that rotates its key:

1. Generates a new XMSS key and, unless it keeps its VRF root, a new VRF seed. It SHOULD NOT reuse a key or a seed that another validator or a builder uses.
2. Signs the proof of possession at an unused leaf of the new key, and records that leaf as used before it sends the request.
3. Sends the request from its execution address. Until the state of its latest finalized checkpoint, `F`, holds its record with an `epoch` other than `FAR_FUTURE_EPOCH`, it signs a message of epoch `e` with its previous key only if `e < max(compute_activation_exit_epoch(get_current_epoch(F)), earliest_epoch)`, where `earliest_epoch` is that of its record in `F`, or zero if `F` holds none. It signs no message of a later epoch, since no branch that descends from `F` can switch earlier. If, once the block that carried the request is finalized, `F` holds no record and its registry still holds the previous key, the request was ignored and the previous key stays the only one.
4. Once `F` holds the record with an `epoch`, signs every message of an epoch before `epoch` with its previous key, and every message of `epoch` or of a later epoch with its new key. From `epoch` it reveals VRF proofs from the tree of the VRF root in its record. If two signers hold the keys, each signs only the messages that this rule gives its key.
5. Applies the signing history of its previous key to its new key. It MUST NOT sign with the new key a block or an attestation that the conditions of [EIP-3076](./eip-3076.md) forbid after what the previous key signed. A rotation replaces the record of used leaves, not this history. A validator that has also lost its slashing protection history MUST restore it, or set safe source and target watermarks, before it signs with either key.
6. MUST NOT sign with its previous key from `epoch`, and SHOULD destroy that key once its record has left the state.

## Rationale

### Prior discussion

This EIP specifies a mechanism that was outlined before it. Replacing a validator key at once and keeping the old key for a while, so that it can still be slashed, was suggested in the discussion of native distributed validators on Ethereum Research in January 2026. At the post-quantum consensus breakout call of 4 December 2026, an execution request that changes the key, both keys tracked for slashing, key changes that wait for finality and a limit on changes per epoch were each proposed. The Izar validator guide tells a validator to rotate its key once its leaves are used, and the review of that sentence mentions a request for it as possible in a later fork.

What this EIP adds is the rules that make the outline complete: which key verifies which message, how long a previous key remains evidence and why that is long enough, what happens to deposits and to the VRF root, and how fast signers may change.

A research draft of the consensus specifications, [One-time validator signing key rotation](https://github.com/ethereum/consensus-specs/blob/cc8982b41f64a3a8598ce247083939bcb3312f73/specs/_features/pq/key-rotation.md), was published in December 2026. It allows one rotation per validator through a new request type, switches a fixed number of epochs after the request, and keeps the VRF root. This EIP adopts two of its rules: a signature is verified against the state of the branch it belongs to, and a validator that expects a rotation chooses the key of each duty from a finalized state.

### The registration request is reused

EIP-8483 already provides what a rotation needs on the execution layer: authorization by the validator's execution address, a proof of possession of the new key, a deployed contract with a fee, and a switch that turns its queue back on. After the migration, a registration that names an existing validator has no other meaning it could take. A new request type would need a new contract that repeats all of this.

### The execution address authorizes, not the key

The key being replaced may be lost, or may be the reason for the rotation, so it cannot be required to authorize it. The execution address already authorizes withdrawals and consolidations, and it authorized the first registration of the key.

### Finality and a rate limit

A rotation waits for finality and for its turn in a queue. The two do different jobs.

Finality keeps slashing evidence valid on every branch of the chain (see [Accountable safety](#accountable-safety)). Exits, activations and consolidations change, on one branch, which stake can be slashed for a vote, and their churn limits bound how much stake can change within the weak subjectivity period. A rotation that waits for finality changes nothing of the kind, so it does not enter `compute_weak_subjectivity_period`.

The rate limit bounds how fast the power to sign for stake can change hands (see [The execution address appoints the signer](#the-execution-address-appoints-the-signer)). Finality does nothing for that.

The limit has the size of the consolidation churn limit, because a rotation hands stake to a new signer as a consolidation does. It has its own queue, so that consolidations cannot fill it and rotations cannot delay consolidations. At 42.3 million ETH of stake it is 645 ETH per epoch, which lets every validator rotate once in about 290 days. A rotation whose turn comes at once takes effect about seven epochs after its request, around 45 minutes. The size is provisional. A larger limit allows more frequent rotations and a faster change of signers. As for consolidations, requests are ignored while the limit is at most `MIN_ACTIVATION_BALANCE`, which is the case below about 2.2 million ETH of stake.

Two alternatives were considered. Without a limit, every rotation would take effect about seven epochs after its request, and nothing would bound a takeover of signing keys. With the consolidation queue shared, signers could not change faster than they can today, but a full consolidation queue would delay every rotation, including that of a validator that lost its key.

### Either key is slashing evidence

Two branches can schedule the same rotation for different epochs, and a branch that forked before a request does not schedule it at all. A validator that signs on two such branches signs messages of one epoch with two keys. A slashing must be able to pair them, so both keys of a record count for a message of any epoch, and the new key counts before it takes effect. For the same reason the evidence of an attester slashing chooses a key for each attester and each attestation.

### Keys follow the branch and finality

Two branches can schedule the same rotation for different epochs, so the key that a message takes depends on its branch. A verifier takes the key from the state of that branch, since its own head may be on another branch and name another key. A signer takes it from its latest finalized state, from which every branch that it may sign on descends, and does not sign when that state cannot tell yet. That happens only when finality lags by `1 + MAX_SEED_LOOKAHEAD` epochs or more. Both rules come from the research draft cited in [Prior discussion](#prior-discussion).

### One record instead of two keys in every validator

A second key and an epoch in every `Validator` would cost 48 bytes per validator at all times, about 43 MB for 900,000 validators. A record costs 152 bytes for a validator that rotated in the last 4,096 epochs and nothing for the others.

### The retention period

`PREVIOUS_KEY_RETENTION_EPOCHS` has to exceed the weak subjectivity period, so that a key retired by a rotation stays slashable for as long as a checkpoint that names it can be trusted. With the Gloas formula and a safety decay of 10, that period is 1,585 epochs at 42.3 million ETH of stake and stays below 1,700 epochs at any stake. 4,096 epochs is more than twice that.

A record holds one previous key, so the period is also the least time between two rotations of a validator. A validator that needs another key sooner can exit.

### The VRF root can change

The Izar specification gives a validator one VRF root for its whole life. Its validator guide says that the root cannot be changed, and `process_randao` relies on the proposer having committed to its secrets when it registered the root, so that it cannot grind its reveals. A validator that loses its VRF seed can then never propose again.

A rotation keeps what the fixed root is there for. The new root is in the request, and it is first used at least `1 + MAX_SEED_LOOKAHEAD` epochs after the request is finalized. When the validator commits to it, it can know neither the slots it will propose in from that epoch on nor the randomness that its reveals will be mixed into, since both depend on reveals that other proposers have not made yet. A validator can already obtain a new root under the same delay by exiting and depositing again, so a rotation gives it no new ability, only a lower cost.

The change of root is separable. A request keeps the root by repeating it, and a fork that prefers fixed roots can require `pq_data[40:80]` to equal the validator's current VRF root and adopt the rest of this EIP unchanged.

### Validators only

A builder can already replace its key without an interruption. It deposits a second builder with the new key, which is active once the deposit is finalized, moves its bids to it and exits the first. Builders cast no votes, so no slashing evidence depends on their keys.

### Signing the rotation with the previous key

A rotation could also carry a signature of the new key by the previous one. Slashing evidence could then name a key that a branch has never seen, together with that signature, and a rotation would not have to wait for finality. This is left out because it cannot serve a lost key, and because the format of slashing evidence under XMSS is not settled.

## Backwards Compatibility

This EIP changes consensus rules and requires a hard fork of both layers. The validator registration contract of EIP-8483 stays in use after the migration. Registrations that were queued for the migration and are dequeued after it name BLS public keys and are ignored.

A validator's public key is no longer permanent, while its index is. Software that identifies a validator by its key has to follow rotations. This includes indexers, staking contracts that store keys, and tools that send deposits or execution layer requests, which have to name the current key. A deposit for a previous key tops up its validator only if the consensus layer processes its request before the record of the rotation is removed. Deposits for that key that are still pending then are moved to the new key. Clients that check old signatures against a later state, such as block signatures during backfill, have to follow the rule in [Signatures](#signatures).

Signing protection data is keyed by public key, in the interchange formats of EIP-3076 and [EIP-8559](./eip-8559.md) as well. A client that treats a new key as a new validator starts it with an empty history. Clients have to carry the history of blocks and attestations over to the new key.

A validator that never rotates is not affected.

## Test Cases

### Proof of possession

On the chain with `chain_id` 1, a validator whose XMSS public key is 40 bytes of `0x11` rotates to a key that is 40 bytes of `0x22`.

* `POP_DOMAIN`: `0x2fe199f0484c92004a7143682fc0a7d76126031eb8591245f6db46fed8589497`
* `validator_pubkey`: `0x000000000000000011111111111111111111111111111111111111111111111111111111111111111111111111111111`
* Message that the new key signs: `0xc3100b8ae4636a4c0785e22d9a3fd72a3a5fcfedf20c5b3a628b2492b9a9663d0000000000000000`

### Queue

`get_key_rotation_churn_limit` returns 645 ETH, as it does with 42,300,000 ETH of total active balance. `state.earliest_key_rotation_epoch` is zero. In epoch 1,000, three requests are processed in this order, and no check fails:

| Effective balance | `earliest_epoch` of the record | `state.key_rotation_balance_to_consume` afterwards |
| - | - | - |
| 2,048 ETH | 1,008 | 532 ETH |
| 32 ETH | 1,008 | 500 ETH |
| 8,192 ETH | 1,020 | 48 ETH |

### Schedule

A request is processed in slot 32,010, which is in epoch 1,000, and no check fails. Its `earliest_epoch` is 1,005. `K0` is the validator's previous key and `K1` its new one. The table gives `state.finalized_checkpoint.epoch` when `process_key_rotations` runs at the end of an epoch.

| End of epoch | Finalized epoch | Effect |
| - | - | - |
| 1,000 | 999 | None. Slot 31,968 is before slot 32,010 |
| 1,001 | 1,000 | None. Slot 32,000 is before slot 32,010 |
| 1,002 | 1,001 | The `epoch` of the record becomes 1,007 |
| 1,006 | 1,005 | The registry holds `K1` and the new VRF root |
| 5,102 | 5,101 | The record is removed |

With an `earliest_epoch` of 1,020, the `epoch` of the record becomes 1,020 at the end of epoch 1,002, the registry holds `K1` at the end of epoch 1,019, and the record is removed at the end of epoch 5,115.

### Signer

For the validator of the first schedule, `F` is the state of its latest finalized checkpoint.

| Epoch of `F` | Record in `F` | `K0` signs | `K1` signs |
| - | - | - | - |
| 1,000 | None, since slot 32,010 is after slot 32,000 | Messages of epochs before 1,005 | Nothing |
| 1,001 | `epoch` is `FAR_FUTURE_EPOCH` | Messages of epochs before 1,006 | Nothing |
| 1,003 | `epoch` is 1,007 | Messages of epochs before 1,007 | Messages of epoch 1,007 and later |

Neither key signs a message of a later epoch until `F` advances. With finality two epochs behind, the validator never waits: in epoch 1,005, `F` is from epoch 1,003. If the request had been ignored, `F` would never hold a record, and `K0` would keep signing.

### Keys

For the validator of the first schedule:

| Case | Result |
| - | - |
| Attestation with target epoch 1,006, in a state that holds the record | Verified against `K0` |
| Attestation with target epoch 1,007 signed by `K0` | Invalid as an attestation, but slashing evidence until the end of epoch 5,102 |
| Block of a slot of epoch 1,007 | Verified against `K1` |
| Block of epoch 1,008 in gossip, whose parent is from epoch 1,002 | Verified against `K1`, with the parent's state advanced to the block's slot |
| Self-built envelope of epoch 1,006, backfilled against a state from epoch 2,000 | Verified against `K0` |
| The same envelope, backfilled against a state from epoch 6,000 | Not checked |
| Slashing while the state holds the record, from slot 32,010 to the end of epoch 5,102 | A signature by `K0` or by `K1` is evidence |
| Slashing from epoch 5,103 | Only a signature by `K1` is evidence |
| Slashing signed by `K1`, after a later rotation to `K2` is recorded | Still evidence, since `K1` is in `[K1, K2]` |
| Aggregate evidence naming `K1`, checked in epoch 5,103 by a block (keys `[K1]`) and by fork choice on a justified state from epoch 5,102 (keys `[K0, K1]`) | Valid for both |
| Deposit for `K0` or `K1` applied while the state holds the record | Tops up the validator |
| Deposit for `K0` still pending at the end of epoch 5,102 | Moved to `K1` as the record is removed, so it tops up the validator, and only `K1` is evidence from epoch 5,103 |
| Another rotation request for the validator | Ignored until epoch 5,103 |

## Security Considerations

### Accountable safety

Under the usual assumptions of accountable safety, which exclude finalization through the inactivity leak, two conflicting checkpoints can both be finalized only if validators with a third of the stake each signed two votes that break a slashing condition. The claim here is only that rotations keep those votes verifiable: both votes of each such validator verify against its slashing keys on both chains until at least `PREVIOUS_KEY_RETENTION_EPOCHS` after the chains split. Whether the validator can still be slashed by then depends, as without this EIP, on whether it has become withdrawable. The argument has five steps.

1. Let two chains split, and let `A` and `B` be the first checkpoints that they finalize after the split. `A` and `B` conflict, so validators with at least a third of the stake each signed two votes that break a slashing condition. Each of these votes was cast after the split, and no later than the epoch in which its chain finalized `A` or `B`. This step does not involve keys.
2. A rotation whose request is on one chain only was requested after the split. That chain schedules it only once it has a finalized checkpoint at or after the request, so not before it finalizes `A` or `B`, and for an epoch at least `1 + MAX_SEED_LOOKAHEAD` later. No vote of step 1 was signed with the new key of such a rotation.
3. Each vote of step 1 was therefore signed with a key that its signer held at the split, or with the new key of a rotation whose request is older than the split.
4. On each chain, a key that a validator held at the split is its registry key until a rotation takes effect there, and then the `previous_pubkey` of the record of that rotation. The new key of a rotation whose request is older than the split is in a record on both chains, and then in the registry. In all these cases `get_slashing_pubkeys` returns the key.
5. A key of step 4 stops being a slashing key on a chain only when the record that holds it as `previous_pubkey` is removed, `PREVIOUS_KEY_RETENTION_EPOCHS` after a rotation that took effect after the split. The votes of step 1 can therefore be verified on either chain until at least `PREVIOUS_KEY_RETENTION_EPOCHS` after the split.

`PREVIOUS_KEY_RETENTION_EPOCHS` is longer than the weak subjectivity period, so a rotation removes no stake from the reach of slashing within that period, and the period does not change. The argument assumes that both chains apply this EIP. It has not been verified mechanically.

### The execution address appoints the signer

Whoever controls the execution address of a validator can replace its signing key and then sign for its stake. The address can already hand the stake to another signer by a consolidation, at the rate of the consolidation churn, which is 645 ETH per epoch at 42.3 million ETH of stake. A rotation without a limit would do the same within the hour, for every validator of the address at once.

This matters most for pooled stake, where the execution address is a contract and separate operators hold the signing keys. A fault in such a contract, or a takeover of whoever governs it, would hand over votes and not only funds.

Rotations are therefore rate limited by `get_key_rotation_churn_limit`. At 42.3 million ETH of stake, rotations cannot replace the signer of a third of the stake in less than 97 days, counted from the first request, and requests are visible in the beacon state from the block that processes them. An attacker who also fills the consolidation queue needs about half that time. The rotation churn is charged with the balance that a validator has when it requests a rotation. Balance that it gains before the switch comes from deposits, which add stake rather than hand it over, or from consolidations, which that bound already counts. Before this EIP the same takeover needs the 97 days of the consolidation queue alone, so this EIP halves that margin and does not remove it.

### A full rotation queue

The rotation queue is first come, first served, and a rotation costs little. A staker that rotates all its validators as often as it may fills the queue if it holds 645 ETH for each of the 4,096 epochs of the retention period, about 2.6 million ETH or 6% of the stake at 42.3 million ETH. The rotations of other validators then wait longer, and a validator that lost its key stays offline for that time. It can still exit through its execution address.

### A previous key in other hands

A previous key is a slashing key for 4,096 epochs after a rotation takes effect. Whoever holds it can sign a vote that conflicts with one of the validator's own and have the validator slashed. A rotation does not protect a validator whose key was copied. Such a validator SHOULD exit instead, since it stops being slashable `MIN_VALIDATOR_WITHDRAWABILITY_DELAY` epochs after its exit epoch.

A rotation suits a key that is lost, that is about to run out of leaves, or that is weakened by a reused leaf, where nobody else can sign at will. Until the rotation takes effect, the previous key is the validator's key for every purpose, including a voluntary exit.

### Signing history

Both keys of a record are slashing keys, so a vote signed with the new key and a conflicting vote signed with the previous key slash the validator. A client that starts the new key with an empty signing history can produce such a pair. So can two signers that run at the same time, one with each key, unless each follows the rules of [Validator](#validator). The new signer MUST start from the signing history of the previous one.

### Leaf reuse

In leanXMSS as EIP-8483 specifies it, a leaf has 80 hash chains of 4 positions. A signature opens each chain at the position given by one digit of the message digest, and anyone can compute the positions further along a chain. The digits of a valid digest sum to 160, so one signature gives a forger nothing: no other valid digest is at or past every opened position. After two signatures at a leaf, a forger needs a digest whose every digit is at least the lower of the two positions opened on its chain. Counting such digests for random pairs of messages gives a median of one hash output in `2**72`. After three signatures it is one in `2**49`, and after four, one in `2**38`. Eight cases in ten are within about 5 bits of each median.

A key with a leaf that was used twice is therefore not broken at once, and its owner has time to rotate. A fault that keeps signing at the same leaf leaves none.

### Randomness

A validator that rotates can choose a new VRF root. It commits to the root in its request, and the root is first used at least `1 + MAX_SEED_LOOKAHEAD` epochs after the request is finalized. The validator cannot choose between its two roots with knowledge of the randomness that either would produce. As before, a proposer can withhold its block.

The proof of possession covers the new key, not the VRF root. A root whose seed nobody holds leaves the validator unable to propose until it rotates again, so a staking contract that submits requests for operators should take the root from the holder of the seed.

### Front-running the new key

A request is ignored if its new key is preregistered or named by a pending deposit. Such a deposit may carry other withdrawal credentials, so it must not top up the rotating validator. A deposit carries no signature, so anyone who sees a rotation request before it is processed can block it this way, at the cost of a deposit. The owner then repeats the request with another new key.

### A rotation cannot be cancelled

A recorded rotation cannot be cancelled, and the validator cannot rotate again for `PREVIOUS_KEY_RETENTION_EPOCHS` after it takes effect. The proof of possession shows that the new key could sign when the request was made, not that the validator still holds it later. A validator that loses its new key is offline until it can rotate again, or it exits through its execution address.

### Non-finality

Rotations are not scheduled while the chain does not finalize, as deposits are not applied. A validator that lost its key stays offline for that time. A validator whose rotation is not yet scheduled in its finalized state also stops signing once finality lags by `1 + MAX_SEED_LOOKAHEAD` epochs or more, unless the `earliest_epoch` of its record is still ahead.

A request keeps its turn in the queue while it waits for finality. Rotations whose turn has passed are scheduled for the same epoch when their requests are finalized, as are those of the first three epochs of a queue that starts empty. The limit therefore bounds the balance that rotates between a request and any later epoch, and not the balance that rotates in a single epoch.

### State growth

The state holds at most one record of 152 bytes per validator, from the validator's request until 4,096 epochs after its rotation takes effect. A request pays the fee of EIP-8483 whether or not the consensus layer accepts it.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
