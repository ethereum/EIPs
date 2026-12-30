---
eip: 8141
title: Frame Transaction
description: Add frame abstraction for transaction validation, execution, and gas payment
author: Vitalik Buterin (@vbuterin), lightclient (@lightclient), Felix Lange (@fjl), Yoav Weiss (@yoavw), Alex Forshtat (@forshtat), Dror Tirosh (@drortirosh), Shahaf Nacson (@shahafn), Derek Chiang (@derekchiang), Toni Wahrstätter (@nerolation), Stavros Vlachakis (@svlachakis), Thomas Thiery (@soispoke), Etan Kissling (@etan-status)
discussions-to: https://ethereum-magicians.org/t/frame-transaction/27617
status: Draft
type: Standards Track
category: Core
created: 2026-01-29
requires: 1559, 2718, 2780, 3529, 3607, 4844, 6493, 6780, 7495, 7594, 7702, 7708, 7778, 7825, 7851, 7916, 7976, 7997, 8016, 8037, 8246, 8526, 8565
---

## Abstract

Adds a new transaction whose validity and gas payment can be defined abstractly. This is achieved by decomposing the transaction into a sequence of *frames* which are contract calls that validate the transaction, approve gas payment, and execute standard user operations.

## Motivation

The frame transaction type offers UX and security benefits across many areas:

- it provides a native off-ramp from the elliptic curve based cryptographic system used to authenticate transactions today, to post-quantum (PQ) secure systems.
- accounts are unlinked from their ECDSA keys, allowing native key rotation
- smart accounts become simpler and therefore safer by natively providing batch call processing
- alternative fee payment schemes are supported without centralized, third party relayers
- the default account gives the protocol an even stronger guarantee on the lowest common denominator of account functionality
 
Ultimately, frame transactions realize the original vision of account abstraction: an account simply becomes an address with code. It leverages the EVM to support arbitrary *user-defined* definitions of validation and gas payment.

## Specification

### Constants

| Name                       | Value             |
|----------------------------|-------------------|
| `FRAME_TX_TYPE`            | `0x06`            |
| `DOMAIN_FRAME_TX`          | `DomainType('0x06000008')` |
| `FRAME_TX_INTRINSIC_COST`  | `9000`            |
| `FRAME_TX_PER_FRAME_COST`  | `475`             |
| `PROOF_FLOOR_GAS_PER_BYTE` | `48`              |
| `ENTRY_POINT`              | `address(0xaa)`   |
| `EXPIRY_VERIFIER`          | `0x81413f0cF12e9b6a49B1D0439E081c577D57FfFf` |
| `EXPIRY_DATA_LENGTH`       | `8`               |
| `MAX_FRAMES`               | `64`              |
| `MAX_TOPICS_PER_LOG`       | `4`               |
| `SECP256K1N`               | `0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141` |
| `SECP256K1_VERIFIER`       | `address(0x81a1)` |
| `LEANSPHINCS_VERIFIER`     | `address(0x81a3)` |
| `SET_DELEGATE_SELECTOR`    | `0x00`            |
| `SET_DELEGATE_DATA_LENGTH` | `21`              |
| `DEFAULT_ACCOUNT`          | `address(0x8141)` |
| `SET_KEY_SELECTOR`         | `0x01`            |
| `KEY_SLOT`                 | `0x4cf110af0614b7abfdf5bfd60516d2af6541bc1d8bea938b4179b8d8c495c500` |
| `VOUCH_SELECTOR`           | `0x02`            |
| `VOUCH_DATA_LENGTH`        | `65`              |

The two verifier addresses and `DEFAULT_ACCOUNT` above are provisional devnet assignments.

The following parameters are defined in other EIPs and referenced by this specification:

| Name | Value | Source |
|------|-------|--------|
| `TX_MAX_GAS_LIMIT` | `16,777,216` | [EIP-7825](./eip-7825.md) |
| `TX_MAX_TOTAL_GAS_LIMIT` | `4,294,967,295` | [EIP-8037](./eip-8037.md) |
| `TX_VALUE_COST` | `6,000` | [EIP-2780](./eip-2780.md) |
| `CPSB` | `1,530` | [EIP-8037](./eip-8037.md) |
| `STATE_BYTES_PER_NEW_ACCOUNT` | `120` | [EIP-8037](./eip-8037.md) |
| `STATE_BYTES_PER_AUTH_BASE` | `23` | [EIP-8037](./eip-8037.md) |
| `SETSELFDELEGATE_WRITE_GAS` | `9,000` | [EIP-7851](./eip-7851.md) |
| `VOUCH_GAS` | `100` | [EIP-8565](./eip-8565.md) |
| `STANDARD_TOKEN_COST` | `4` | [EIP-7976](./eip-7976.md) |
| `TOTAL_COST_FLOOR_PER_TOKEN` | `16` | [EIP-7976](./eip-7976.md) |
| `FLOOR_GAS_PER_BYTE` | `64` | `TOTAL_COST_FLOOR_PER_TOKEN * 4`, [EIP-7976](./eip-7976.md) |
| `MAX_REFUND_QUOTIENT` | `5` | [EIP-3529](./eip-3529.md) |
| `GAS_PER_BLOB` | `131,072` | [EIP-4844](./eip-4844.md) |
| `VERSIONED_HASH_VERSION_KZG` | `Bytes1(0x01)` | [EIP-4844](./eip-4844.md) |

### Frame Transaction

A new [EIP-2718](./eip-2718.md) transaction with type `FRAME_TX_TYPE` is introduced. Transactions of this type are referred to as **frame transactions**.

#### Payload Encoding

The payload is defined as the RLP serialization of the following:

```
[chain_id, nonce_keys, nonce, sender, frames, fees, blob_versioned_hashes]

frames = [[mode, flags, target, limits, value, data], ...]
limits = [execution, state]
fees = [max_fee, max_priority_fee_per_gas]
```

Every frame, including a proof frame, has these six items, with `limits` a two-item list and `data` an RLP byte string; a frame encoded otherwise is invalid.

#### Field Definitions

Below are high-level definitions of each field in the transaction definition. Detailed behavior is defined in subsequent sections.

##### Outer transaction payload

- `chain_id` -- the chain ID in which the transaction is valid.
- `nonce_keys` -- reserved list that must be empty (see [Reserved nonce keys](#reserved-nonce-keys)).
- `nonce` -- nonce of the sender to prevent replays.
- `sender` -- the address of the intended sender of the transaction.
- `frames` -- list of frames to execute.
- `fees` -- list of fee parameters for the transaction:
  - `max_fee` -- the maximum total fee, in wei, the transaction is willing to pay for all of its execution, state, and blob gas.
  - `max_priority_fee_per_gas` -- the [EIP-1559](./eip-1559.md) priority fee per gas the transaction will pay.
- `blob_versioned_hashes` -- list of EIP-4844 blob versioned hashes.

##### Frame object

- `mode` -- the mode specifies the specific execution semantics the frame will execute with.
- `flags` -- specifies optional frame / mode features.
- `target` -- the destination or `to` address for the frame.
- `limits` -- list of gas limits for the frame:
  - `execution` -- the maximum execution gas allowed to be expended in pursuit of the frame.
  - `state` -- the maximum state gas ([EIP-8037](./eip-8037.md)) allowed to be expended in pursuit of the frame.
- `value` -- the amount in wei that should transferred from the `sender` as part of the frame execution.
- `data` -- the calldata provided to the top level call frame.

###### Mode

The `mode` of each frame sets the context of execution. It allows the protocol to identify
the purpose of the frame within the execution loop.

| `mode`  | Name           | Summary                                    |
|---------|----------------|--------------------------------------------|
| 0       | `DEFAULT` mode | Execute frame as `ENTRY_POINT`             |
| 1       | `VERIFY` mode  | Frame identifies as transaction validation |
| 2       | `SENDER` mode  | Execute frame as `sender`                  |
| 3       | `PROOF` mode   | Prove a claim with the verifier at `target` |

These are the only valid `mode` values. An EIP that extends frame transactions with a new mode adds its value to this set; it does not change how existing values are checked.


###### Flags

The `flags` field configures additional execution constraints. Bit positions are zero-based, with the least significant bit numbered `0`.

| Flag bits | Meaning                      | Valid with  |
|-----------|------------------------------| ----------- |
| 0-1       | Approval scope               | Any mode except `PROOF`       |
| 2         | Atomic batch                 | `DEFAULT`, `SENDER` |
| 3..       | reserved                     | No mode     |

> The `Valid with` column indicates the mode under which the flag is valid. If a flag is not valid under the current mode, the transaction is invalid.

- *Approval scope*: a bitmask with values defined in the `APPROVE` instruction section [Scope Operand](#scope-operand).
- *Atomic batch*: flag indicates that the frame is in a batch with the following frame or frames. All frames in a batch must succeed, or all of them revert. We define `ATOMIC_BATCH_FLAG` constant with value `0x4`.

#### Constraints

Some validity constraints can be determined statically. They are outlined below:

```python
assert tx.chain_id < 2**256
assert tx.nonce_keys == []
assert tx.nonce < 2**64 - 1
assert tx.fees.max_fee < 2**128
assert tx.fees.max_priority_fee_per_gas < 2**128
assert len(tx.frames) > 0 and len(tx.frames) <= MAX_FRAMES
assert len(tx.sender) == 20

for h in tx.blob_versioned_hashes:
    assert len(h) == 32 and h[0] == VERSIONED_HASH_VERSION_KZG

total_frame_execution_gas = 0
total_frame_state_gas = 0
for i, frame in enumerate(tx.frames):
    assert frame.mode in (DEFAULT, VERIFY, SENDER, PROOF)
    assert len(frame.target) == 20
    assert frame.value < 2**256
    assert frame.mode == SENDER or frame.value == 0
    total_frame_execution_gas += frame.limits.execution
    total_frame_state_gas += frame.limits.state

    # Proof frames lead the frame list, so every claim is verified before any other frame executes.
    if frame.mode == PROOF:
        assert i == 0 or tx.frames[i - 1].mode == PROOF
        assert frame.flags == 0
        claim_length(frame.data)  # validate before hashing
        assert frame.limits.state == 0
    else:
        assert frame.flags & ~(APPROVE_SCOPE_MASK | ATOMIC_BATCH_FLAG) == 0

    # Approval of execution is allowed only when target equals tx.sender.
    if frame.flags & APPROVE_EXECUTION:
        assert frame.target == tx.sender

    # Atomic batch flag is only valid on non-VERIFY frames and requires
    # a subsequent non-VERIFY frame to batch with.
    if frame.flags & ATOMIC_BATCH_FLAG:
        assert frame.mode != VERIFY
        assert i + 1 < len(tx.frames)            # must not be last frame
        assert tx.frames[i + 1].mode != VERIFY   # batches never contain VERIFY frames

    # A frame belongs to a batch when it or its predecessor carries ATOMIC_BATCH_FLAG.
    if frame.flags & ATOMIC_BATCH_FLAG or (i > 0 and tx.frames[i - 1].flags & ATOMIC_BATCH_FLAG):
        assert frame.flags & APPROVE_SCOPE_MASK == 0

# Intrinsic and execution gas must fit the EIP-7825 transaction cap.
max_execution_gas = max(
    frame_tx_intrinsic_gas + total_frame_execution_gas,
    calldata_floor_gas,
)
assert max_execution_gas <= TX_MAX_GAS_LIMIT

# Total gas limit must fit the EIP-8037 transaction cap.
max_gas = max_execution_gas + total_frame_state_gas
assert max_gas <= TX_MAX_TOTAL_GAS_LIMIT
```

`frame_tx_intrinsic_gas`, `calldata_floor_gas`, and `max_gas` (the transaction's total gas limit) are defined in [Gas Accounting](#gas-accounting).

#### Proof Frames

A frame with mode `PROOF` is a **proof frame**. It asserts a **claim** `(verifier, key, msg)`: the verifier, which is the frame's target, attests that `key` authorizes `msg`. For a signature scheme, `key` identifies the signer and `msg` is the signed digest. For a proof system such as a STARK, `key` identifies the proven program, for example by the hash of its verification key, and `msg` commits to the public inputs. The frame also carries the **proof**, the witness the verifier checks.

A proof frame's `data` holds the claim and the proof:

```
claim = k (1 byte) || m (1 byte) || key (k bytes) || msg (m bytes)
data  = claim || proof
```

`k` and `m` are unsigned lengths from 32 to 64 bytes inclusive. The key cannot be all zero bytes. An address is left-padded to 32 bytes. A `msg` of exactly 32 or 40 zero bytes stands for the [signature hash](#signature-hash) of the same length. Every other message is literal, including all-zero messages of other lengths. The `proof` is the rest of `data` and may be empty. A proof frame's `flags`, `value`, and `limits.state` are zero.

```python
def claim_length(data):
    assert len(data) >= 2
    k, m = data[:2]
    assert 32 <= k <= 64 and 32 <= m <= 64
    assert len(data) >= 2 + k + m and any(data[2:2+k])
    return 2 + k + m

def resolve_claim(data, sig_hash_40):
    end = claim_length(data)
    start = 2 + data[0]
    m = data[1]
    if m in (32, 40) and data[start:end] == bytes(m):
        return data[:start] + sig_hash_40[:m]
    return data[:end]
```

The verifier is either a [protocol verifier](#protocol-verifiers) or a contract. A proof frame evaluates a protocol verifier as specified by the EIP that defines it, and calls a contract verifier in the [pure context](#pure-context), on the resolved claim (including both length bytes) followed by the proof. For a contract verifier, the claim holds if and only if the call succeeds, whatever it returns. The verifier checks the proof against both `key` and `msg`, including their lengths, and rejects it by reverting or halting exceptionally; the protocol performs no check of its own, so a claim is only as sound as its verifier ([Verifier Trust](#verifier-trust)). If the claim of any proof frame does not hold, the transaction is invalid. A proof frame is charged its full `limits.execution`, whatever its verifier consumes. [Behavior](#behavior) specifies how the frame executes.

Proof frames precede all other frames, so every claim is verified before any other frame executes, and every claim in a valid transaction holds. EVM code tests for claims with `HASCLAIM` and reads each proof frame's data length through `FRAMEPARAM`. No frame can read the `data` of a proof frame: only its verifier receives the proof.

##### Pure Context

A contract verifier executes in a **pure context**, in which it computes a function of its calldata and gas limit, using only its own code and the active precompiles. The pure context adds the following restrictions to those of `STATICCALL`:

- Instructions that read the call's context, other accounts, the chain, the block, or the transaction result in an exceptional halt: `ADDRESS` (`0x30`) through `CALLER` (`0x33`), `GASPRICE` (`0x3A`) through `EXTCODECOPY` (`0x3C`), `EXTCODEHASH` (`0x3F`), `BLOCKHASH` (`0x40`) through `SLOTNUM` (`0x4B`), `SLOAD` (`0x54`), `TLOAD` (`0x5C`), and the instructions this EIP introduces, `APPROVE` (`0xaa`) and `TXPARAM` (`0xb0`) through `HASCLAIM` (`0xb4`). `CALLVALUE` (`0x34`) remains available, since it is always zero.
- `CALL` (`0xF1`), `CALLCODE` (`0xF2`), and `DELEGATECALL` (`0xF4`) result in an exceptional halt, as does a `STATICCALL` (`0xFA`) to an account other than an active precompile, or to a precompile that reads state, such as `ECRECOVER` (`0x01`) when [EIP-8151](./eip-8151.md) is active.
- An instruction introduced by a later EIP results in an exceptional halt unless that EIP permits it in the pure context.

A verifier whose code is an [EIP-7702](./eip-7702.md) delegation indicator results in an exceptional halt, since that code can change. So does a verifier that is an active precompile: existing precompiles do not implement the verifier interface, and some, such as identity (`0x04`), succeed on any input.

A proof frame also uses its own [EIP-2929](./eip-2929.md) access sets, which hold only the active precompiles and the protocol verifiers when the frame begins. Its entry access charge for the verifier is taken against them, and they are discarded when the frame exits. A contract verifier is thus always charged as cold, whatever else in the transaction is warm, and the frame warms no account for later frames. Outside a proof frame, a protocol verifier is not prewarmed merely because it is a verifier; ordinary account access rules apply.

##### Protocol Verifiers

This EIP defines two **protocol verifiers** for the signature schemes the protocol supports. Each is a reserved **claim-only** address, not a precompile: only a proof frame targeting the address directly can invoke the verifier. Final addresses must lie within the range that [EIP-1352](./eip-1352.md) reserves for precompiles, outside the active precompiles and the range that [EIP-7587](./eip-7587.md) reserves for RIPs.

Any other direct message call to the address halts exceptionally in the **called** context, regardless of the code or balance at that address. For an otherwise permitted `CALL`, `CALLCODE`, `DELEGATECALL`, or `STATICCALL`, the callee consumes the forwarded gas, any value transfer is rolled back, and the instruction pushes `0`; the caller can continue. A non-proof frame targeting the address halts under the usual rules for its mode. An otherwise valid transaction of another type sent directly to the address fails execution, not validation: its top-level call consumes all its execution gas and ordinary transaction settlement applies.

If an [EIP-7702](./eip-7702.md) delegation designates a protocol verifier, code resolution yields empty code, as for a delegation to a precompile. An ordinary call or non-proof frame targeting the *delegating account* executes that empty code, not the verifier or the default account code. The usual delegation access charges and frame approval requirements still apply. A proof frame targeting the delegating account itself remains prohibited by the [pure context](#pure-context) rules.

Native evaluation in a proof frame reads no state and does not add the protocol verifier to the [EIP-7928](./eip-7928.md) block access list. Other accesses follow EIP-7928: once the pre-state gas checks pass, record the accessed address even if the call or frame halts. For a contract verifier, record its address and the addresses of any precompiles it actually calls.

A protocol verifier address may be the beneficiary of `SELFDESTRUCT`. The balance transfer neither invokes the verifier nor establishes a claim. The usual `SELFDESTRUCT` gas and block access list rules apply to the beneficiary.

A client evaluates each protocol verifier this EIP defines natively, without executing EVM code. If the frame's remaining execution gas is less than the cost below, the claim fails without verification. Otherwise the claim holds if and only if the verifier accepts the resolved claim and proof.

| Verifier               | `key`                 | `msg`    | `proof` encoding                            | Gas cost |
|------------------------|-----------------------|----------|---------------------------------------------|----------|
| `SECP256K1_VERIFIER`   | signer address        | 32 bytes | `v (1 byte) || r (32 bytes) || s (32 bytes)` | 3000     |
| `LEANSPHINCS_VERIFIER` | public key (40 bytes) | 40 bytes | `signature (6772 bytes)`                    | 23500    |

A key that is an address is left-padded to 32 bytes. Each function below returns whether its signature is valid.

```python
def secp256k1_verifier(input) -> bool:
    if len(input) != 131 or input[:2] != bytes([32, 32]):
        return False
    key, msg, v = input[2:34], input[34:66], input[66]
    r = int.from_bytes(input[67:99], "big")
    s = int.from_bytes(input[99:131], "big")
    # v is the recovery id (0 or 1), matching EIP-2718 typed transactions.
    # r and s must be canonical, with low-s per EIP-2, so each signature has one encoding.
    if v > 1 or not (0 < r < SECP256K1N) or not (0 < s <= SECP256K1N // 2):
        return False
    signer = ecdsa_recover(msg, v, r, s)  # None if recovery fails
    return signer is not None and key == signer.rjust(32, b"\x00")

def leansphincs_verifier(input) -> bool:
    if len(input) != 6854 or input[:2] != bytes([40, 40]):
        return False
    return leansphincs_verify(input[2:42], input[42:82], input[82:])
```

A leanSPHINCS public key is its 20-byte `PK.seed` followed by its 20-byte `PK.root`, the root of its top tree. `leansphincs_verify(pk, msg, signature)` is `verify` in `formal/Scheme/Spec.lean` of the ethereum/lean-sphincs repository at commit `27c690a43fef4df2077002ab50bbbd0fd5c79f49`, which also fixes the encodings. The verifier passes the 40-byte message unchanged. The pinned scheme is under audit. Its parameters may change before activation; any change requires an explicit specification update.

Other EIPs can add protocol verifiers. Each defines a fresh claim-only address, its gas, and its verification, which stays pure and can execute a contract in the pure context. Such an EIP can also add a dependency that the block's aggregate proof must cover.

#### Receipt Encoding

The `ReceiptPayload` is defined as:

```
[cumulative_gas_used, payer, [frame_receipt, ...]]
frame_receipt = [status, gas_used, logs]
gas_used = [execution, state]
```

`payer` is the address of the account that paid the fees for the transaction. `status` is the return code of the top-level call. A new code `0x2` is introduced for frames which are skipped due to failed atomic batch. `gas_used` is the list of gas used by the frame, mirroring the frame's `limits` list. `gas_used.execution` is the execution gas used by the frame, not accounting for refunds. `gas_used.state` is the final state gas attributed to the frame after all state-gas refills and rollbacks in the transaction have been applied (see [Gas Accounting](#gas-accounting)). A later frame may therefore reduce an earlier frame's `gas_used.state`. The sum of all frame `gas_used.state` values is the transaction's final state-gas usage. `cumulative_gas_used` is still computed by adding the total gas used by the transaction with the previous cumulative sum. The transaction's logs, for the purposes of the block header `logsBloom` and log indexing, are the concatenation of the `logs` fields of its frame receipts, in frame order.

The `ReceiptPayload` carries no transaction-level status: the only statuses it holds are the per-frame ones. An interface that has to present a single status for the transaction therefore derives it, rather than reading it from the receipt.

#### Merkleization

The [signature hash](#signature-hash), the [transaction hash](#transaction-hash), and the values that the transaction trie and the receipt trie hold for a frame transaction are computed over SSZ objects in the notation of [EIP-8526](./eip-8526.md), with the types of [EIP-7495](./eip-7495.md), [EIP-7916](./eip-7916.md), and [EIP-8016](./eip-8016.md). These objects are Merkleized and are not serialized.

```python
ExecutionAddress = ByteVector(hash=Hasher.shake256_320)[20]
VersionedHash = Bytes32(hash=Hasher.shake256_320)

class FrameGasAmounts(ProgressiveContainer(active_fields=[1] * 2, hash=Hasher.shake256_320)):
    execution: uint64
    state: uint64

class BasicFrame(ProgressiveContainer(active_fields=[1] * 6, hash=Hasher.shake256_320)):
    mode: uint8
    flags: uint8
    target: ExecutionAddress
    limits: FrameGasAmounts
    value: uint256
    data: ProgressiveByteList(hash=Hasher.shake256_320)

class Frame(CompatibleUnion({
    0x01: BasicFrame,
}, hash=Hasher.shake256_320)):
    pass

class FrameTxFees(ProgressiveContainer(active_fields=[1] * 2, hash=Hasher.shake256_320)):
    max_fee: uint128
    max_priority_fee_per_gas: uint128

class BasicFrameTransactionPayload(ProgressiveContainer(active_fields=[1] * 7, hash=Hasher.shake256_320)):
    chain_id: uint256
    nonce_keys: ProgressiveList(hash=Hasher.shake256_320)[uint256]
    nonce: uint64
    sender: ExecutionAddress
    frames: ProgressiveList(hash=Hasher.shake256_320)[Frame]
    fees: FrameTxFees
    blob_versioned_hashes: ProgressiveList(hash=Hasher.shake256_320)[VersionedHash]

class FrameTransactionPayload(CompatibleUnion({
    0x01: BasicFrameTransactionPayload,
}, hash=Hasher.shake256_320)):
    pass

class Transaction(Container(hash=Hasher.shake256_320)):
    payload: FrameTransactionPayload
    proofs: ProgressiveList(hash=Hasher.shake256_320)[ProgressiveByteList(hash=Hasher.shake256_320)]

class Log(Container(hash=Hasher.shake256_320)):
    address: ExecutionAddress
    topics: List(hash=Hasher.shake256_320)[Bytes32(hash=Hasher.shake256_320), MAX_TOPICS_PER_LOG]
    data: ProgressiveByteList(hash=Hasher.shake256_320)

class BasicFrameReceipt(ProgressiveContainer(active_fields=[1] * 3, hash=Hasher.shake256_320)):
    status: uint8
    gas_used: FrameGasAmounts
    logs: ProgressiveList(hash=Hasher.shake256_320)[Log]

class FrameReceipt(CompatibleUnion({
    0x01: BasicFrameReceipt,
}, hash=Hasher.shake256_320)):
    pass

class FrameTransactionReceipt(ProgressiveContainer(active_fields=[1] * 3, hash=Hasher.shake256_320)):
    cumulative_gas_used: uint64
    payer: ExecutionAddress
    frame_receipts: ProgressiveList(hash=Hasher.shake256_320)[FrameReceipt]

class Receipt(CompatibleUnion({
    0x01: FrameTransactionReceipt,
}, hash=Hasher.shake256_320)):
    pass
```

`ssz_transaction` gives the `Transaction` of a frame transaction, and `ssz_receipt` the `Receipt` of its receipt:

```python
def ssz_frame(frame, data) -> Frame:
    return Frame(selector=0x01, data=BasicFrame(
        mode=frame.mode,
        flags=frame.flags,
        target=frame.target,
        limits=FrameGasAmounts(execution=frame.limits.execution, state=frame.limits.state),
        value=frame.value,
        data=data,
    ))

def ssz_transaction(tx: FrameTx) -> Transaction:
    frames, proofs = [], []
    for frame in tx.frames:
        data = frame.data
        if frame.mode == PROOF:
            end = claim_length(frame.data)
            proof = frame.data[end:]
            data = frame.data[:end] + len(proof).to_bytes(4, "big")
            proofs.append(proof)
        frames.append(ssz_frame(frame, data))
    return Transaction(
        payload=FrameTransactionPayload(selector=0x01, data=BasicFrameTransactionPayload(
            chain_id=tx.chain_id,
            nonce_keys=tx.nonce_keys,
            nonce=tx.nonce,
            sender=tx.sender,
            frames=frames,
            fees=FrameTxFees(
                max_fee=tx.fees.max_fee,
                max_priority_fee_per_gas=tx.fees.max_priority_fee_per_gas,
            ),
            blob_versioned_hashes=tx.blob_versioned_hashes,
        )),
        proofs=proofs,
    )

def ssz_receipt(cumulative_gas_used, payer, frame_receipts) -> Receipt:
    return Receipt(selector=0x01, data=FrameTransactionReceipt(
        cumulative_gas_used=cumulative_gas_used,
        payer=payer,
        frame_receipts=[
            FrameReceipt(selector=0x01, data=BasicFrameReceipt(
                status=frame_receipt.status,
                gas_used=FrameGasAmounts(
                    execution=frame_receipt.gas_used.execution,
                    state=frame_receipt.gas_used.state,
                ),
                logs=[Log(address=log.address, topics=log.topics, data=log.data) for log in frame_receipt.logs],
            ))
            for frame_receipt in frame_receipts
        ],
    ))
```

For a frame transaction, the transaction trie holds `FRAME_TX_TYPE || hash_tree_root(ssz_transaction(tx))` and the receipt trie holds `FRAME_TX_TYPE || hash_tree_root(ssz_receipt(cumulative_gas_used, payer, frame_receipts))`, in place of the type byte followed by the [EIP-2718](./eip-2718.md) `TransactionPayload` and `ReceiptPayload`.

#### Signature Hash

The canonical 32-byte signature hash is the first 32 bytes of the 40-byte signature hash.

```python
def compute_sig_hash_40(tx: FrameTx) -> Hash40:
    return compute_ssz_sig_hash(ssz_transaction(tx).payload, DOMAIN_FRAME_TX)

def compute_sig_hash(tx: FrameTx) -> Hash:
    return compute_sig_hash_40(tx)[:32]
```

The 40-byte signature hash is computed over the payload of [`ssz_transaction(tx)`](#merkleization) with the signature scheme of [EIP-6493](./eip-6493.md). The payload holds each claim as encoded, including both length bytes, before message substitution. It holds no proof, only each proof's byte length. Before computing the hash, a signer must therefore know the byte length of every proof, including its own. Proofs of variable length must be encoded to a length fixed in advance, e.g. by padding, and their verifiers should reject non-canonical padding.

#### Transaction Hash

The identifying hash of a frame transaction is its 32-byte canonical [signature hash](#signature-hash), `compute_sig_hash_40(tx)[:32]`, so transactions that differ only in proofs of the same length share it.

```python
def compute_tx_hash(tx: FrameTx) -> Hash:
    return compute_sig_hash(tx)
```

JSON-RPC uses this hash for transaction submission, lookup, and the `transactionHash` fields of receipts and logs.

#### Expiry Verifier Frame

A `VERIFY` frame whose `frame.target` equals `EXPIRY_VERIFIER` is an **expiry verifier frame**. It calls the expiry verifier contract deployed at `EXPIRY_VERIFIER` with `frame.data` as calldata. The calldata is interpreted as an 8-byte unsigned big-endian expiry timestamp. The call reverts unless `block.timestamp <= expiry_timestamp`.

An expiry verifier frame is invalid unless all of the following hold:

- `frame.flags == 0`
- `frame.value == 0`
- `frame.limits.state == 0`
- `len(frame.data) == EXPIRY_DATA_LENGTH`

A transaction can contain at most one expiry verifier frame.

The expiry verifier contract is an ordinary contract deployed at `EXPIRY_VERIFIER` (see [Deployment](#deployment)); it is not installed by the protocol at activation. The expiry verifier contract's runtime code is:

```asm
push1 0x08
calldatasize
eq
push1 0x0a
jumpi
push0
push0
revert

jumpdest
push0
calldataload
push1 0xc0
shr
timestamp
gt
push1 0x16
jumpi
stop

jumpdest
push0
push0
revert
```

The runtime bytecode is:

```text
0x60083614600a575f5ffd5b5f3560c01c4211601657005b5f5ffd
```

Equivalently, the runtime behavior is:

```python
if len(evm.calldata) != EXPIRY_DATA_LENGTH:
    revert()

expiry_timestamp = int.from_bytes(evm.calldata, "big")
if evm.timestamp > expiry_timestamp:
    revert()

stop()
```

If the check passes, the frame succeeds with no return data and no logs. The frame consumes gas according to normal EVM execution rules.

Clients may omit the explicit EVM execution and directly perform the expiry check above, provided the externally observable result is identical to executing the canonical contract. Note: While this is a valid optimization for Ethereum mainnet, it could be problematic on non-mainnet situations in case a different contract is used.

##### Deployment

The expiry verifier contract is deployed like any other smart contract. A special synthetic address is generated by working backwards from the desired deployment transaction:

```json
{
  "type": "0x0",
  "nonce": "0x0",
  "to": null,
  "gas": "0x3d090",
  "gasPrice": "0xe8d4a51000",
  "maxPriorityFeePerGas": null,
  "maxFeePerGas": null,
  "value": "0x0",
  "input": "0x601a8060095f395ff360083614600a575f5ffd5b5f3560c01c4211601657005b5f5ffd",
  "v": "0x1b",
  "r": "0x539",
  "s": "0x2332f8a31e207466",
  "hash": "0xf68c75d16846350145dec76cd1885236dabbf8e06044073aaf11a0a125a9f14a"
}
```

```
Sender: 0xE514C70E18d981A9A72E83C30db9c13e05a50b97
Address: 0x81413f0cF12e9b6a49B1D0439E081c577D57FfFf
```

#### Behavior

When processing a frame transaction, perform the following steps.

To begin processing a frame transaction:

1. Ensure `tx.chain_id` equals the chain ID returned by `CHAINID` ([EIP-1344](./eip-1344.md)).
1. Ensure `tx.nonce == state[tx.sender].nonce`
1. Compute `sig_hash_40 = compute_sig_hash_40(tx)` once for the transaction.
1. Initialize transaction-scoped variables:
    - `payer = None`
    - `sender_approved = false`

Then for each frame:

1. Execute a call with the specified `mode`, `flags`, `target`, `limits`, `value`, and `data`.
    - Initialize the frame's receipt with `gas_used = [0, 0]`.
    - At frame entry, initialize the frame's gas pools per [Gas Accounting](#gas-accounting): `gas_left = frame.limits.execution` and `state_gas_left = frame.limits.state`.
    - Charge the target's warm or cold account access ([EIP-2929](./eip-2929.md)) from `gas_left`, before the balance check and before dispatch. Resolving the target's code is how the frame is dispatched, so the charge applies uniformly, whether the frame goes on to run contract code, delegated code, or the [default code](#default-code). If `gas_left` cannot cover the charge, the frame halts exceptionally. A proof frame charges it against its own access sets ([Pure Context](#pure-context)).
    - Set frame's `caller`:
        - If mode is `SENDER`:
            - `sender_approved` must be `true`. If not, the transaction is invalid.
            - Set `caller` to `tx.sender`.
        - If mode is `DEFAULT`, `VERIFY`, or `PROOF`:
            - Set `caller` to `ENTRY_POINT`.
        - The `ORIGIN` opcode returns frame's `caller` throughout all call depths.
    - In the top-level frame call, `CALLVALUE` is `frame.value`.
        - As with an ordinary `CALL`, if the caller does not have sufficient balance to transfer `frame.value`, the frame reverts, consuming the gas charged so far.
        - If `frame.value > 0` and `frame.target` does not exist, `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` state gas is charged after the balance check and before the frame's code executes, as in [EIP-2780](./eip-2780.md). If `state_gas_left` cannot cover the charge, the frame halts exceptionally.
        - A non-zero value transfer to an address other than `tx.sender` emits the transfer log specified by [EIP-7708](./eip-7708.md).
    - If `frame.target` is a [protocol verifier](#protocol-verifiers), a proof frame evaluates it as specified there, and any other frame halts exceptionally.
    - Otherwise, if `frame.target` is an active precompile at the current fork, the frame dispatches it as an ordinary call would, except that a proof frame halts exceptionally ([Pure Context](#pure-context)).
    - Otherwise, if `frame.target` code hash is empty, i.e. `0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470`, or the frame is not a proof frame and `frame.target` is [delegated to the default code](#delegation-to-the-default-code), execute the logic described in [default code](#default-code).
    - Otherwise, if `frame.target` uses an [EIP-7702](./eip-7702.md) delegation indicator, apply delegated-code semantics, including the [protocol verifier](#protocol-verifiers) rule above.
    - If a frame's execution reverts or halts exceptionally, its state changes and approval context (`payer`, `sender_approved`) are discarded; the two outcomes differ only in the gas charged, as specified in [Gas Accounting](#gas-accounting). Additionally, if this frame has the atomic batch flag set, mark all subsequent frames in the same atomic group as skipped.
1. If frame has mode `VERIFY` the following additional requirements are imposed:
    - Execute the frame as a `STATICCALL`, disallowing state manipulation.
        - Only `APPROVE` can modify the state or transaction context in `VERIFY`.
    - If the frame fails by reverting or halting exceptionally, the transaction is invalid. This unrolls any effects of `APPROVE`.
1. If frame has mode `PROOF` the following additional requirements are imposed:
    - Let `claim = resolve_claim(frame.data, sig_hash_40)` and `proof = frame.data[len(claim):]`. Execute the contract verifier in the [pure context](#pure-context) with calldata `claim || proof`. A protocol verifier takes the same input.
    - If the frame reverts or halts exceptionally, the claim does not hold and the transaction is invalid.
1. If a frame is part of an atomic batch and it fails, unroll the associated atomic batch.
    - An **atomic batch** is a maximal contiguous sequence of frames `[i, j]` where `j > i`, frames `i` through `j - 1` have `ATOMIC_BATCH_FLAG` set, and frame `j` does not have `ATOMIC_BATCH_FLAG` set.
    - When a frame in the batch fails, the state must be rolled back to the condition it was immediately before the atomic batch began. All remaining frames in the atomic batch are skipped.
    - Logs emitted by frames that executed before the failure are discarded together with their state changes when the batch is unrolled. Changes to any frame receipt's `gas_used.state` during the batch are reverted, as the batch's state modifications are reverted. Executed frame receipts retain their execution status and execution gas used, with empty logs and zero state gas used.
    - Since skipped frames are not executed, the execution and state gas allotted to them are refunded at the end of the transaction.
    - `APPROVE` is not possible within a batch, so it is not necessary to rollback anything related to `payer` or `sender_approved`.
    - If the frame does not have an associated atomic batch, further special handling is not needed, simply revert the individual frame.

After executing all frames, verify that `payer` has been set (i.e. `payer != None`). If it is not, the whole transaction is invalid. Then, settle fees as defined in [Gas Accounting](#gas-accounting), returning `payer_refund` to the payer.

##### Validation prefix and execution body

The **validation prefix** of a frame transaction is the frames up to and including the first frame after whose execution `payer` is set. The frames after it form the **execution body**. A frame that sets `payer` and then reverts or halts exceptionally does not end the prefix, since its approval context is discarded with it. Because `APPROVE` is not possible within an atomic batch, the prefix never ends inside one. A transaction in which no frame sets `payer` has no validation prefix and is invalid.

The boundary has no effect on the processing above. It is defined here so that the [mempool rules](#validation-prefix) and other EIPs can refer to it.

##### Cross-frame interactions

A few cross-frame interactions to note:

- When frame-transaction processing begins, `accessed_addresses` is initialized as in [EIP-2929](./eip-2929.md) and [EIP-3651](./eip-3651.md) (`tx.sender`, the coinbase, and precompiles warm), and `accessed_storage_keys` empty (there is no access list). Being a frame target does not warm an address: a target's warm/cold access is charged at frame entry within the frame's own `limits.execution`. The payer needs no separate warming rule: it is the executing frame's `target`, whose access was charged at frame entry and journaled like any other [EIP-2929](./eip-2929.md) access. `ENTRY_POINT` is not pre-warmed, so `ORIGIN` is cold in `DEFAULT` and `VERIFY` frames (where it is `ENTRY_POINT`) and warm in a `SENDER` frame (where it is `tx.sender`).
- For the purposes of gas accounting of warm / cold state status, the journal of such touches is shared across frames, except that a proof frame uses its own access sets ([Pure Context](#pure-context)).
- If a frame reverts or halts exceptionally, warm / cold status reverts to the state before the frame. If an atomic batch is unrolled, warm / cold status reverts to the state before the batch.
- State-gas ownership records, changes to frame receipts' `gas_used.state` fields, and the approval context (`payer`, `sender_approved`) are journaled alongside the state changes that produced them. Reverting or exceptionally halting a call or frame, or unrolling an atomic batch, restores all of them to the corresponding checkpoint.
- Discard the `TSTORE` and `TLOAD` transient storage between frames.

##### `SELFDESTRUCT`

In a frame transaction, `SELFDESTRUCT` (`0xFF`) does not delete or reset `tx.sender`, even if the transaction created it. Its balance still goes to the beneficiary, and its nonce, code, and storage stay. The [EIP-7928](./eip-7928.md) rule for in-transaction `SELFDESTRUCT` does not apply to it: the block access list records its nonce, code, and storage changes as usual. [EIP-6780](./eip-6780.md) and [EIP-8246](./eip-8246.md) apply unchanged to every other account.

##### Gas Accounting

Frame transactions adopt the two-dimensional gas model of [EIP-8037](./eip-8037.md): **execution gas** meters computation, data, and account access, while **state gas** meters durable state growth. Where EIP-8037 retrofits the split onto envelopes carrying a single gas field via the reservoir model, the frame transaction declares both budgets explicitly: `frame.limits.execution` bounds a frame's execution gas and `frame.limits.state` bounds its state gas. The reservoir model — including the `state_gas_reservoir` split and the `state_gas_from_gas_left` accounting — does not apply within frame transactions.

The total gas limit of the transaction is:

```python
def tokens_in(data):
    zero_bytes = data.count(b"\x00")
    nonzero_bytes = len(data) - zero_bytes
    return zero_bytes + nonzero_bytes * 4

def floor_tokens_in(data):
    return len(data) * 4

def calldata_cost(data):
    return STANDARD_TOKEN_COST * tokens_in(data)

def value_cost(frame):
    if frame.value > 0 and frame.target != tx.sender:
        return TX_VALUE_COST
    return 0

def frame_data_tokens(frame):
    # A proof is elided from the canonical signature hash, so it is priced as if all non-zero:
    # its cost is a function of its length alone, which compute_sig_hash(tx) commits to.
    if frame.mode == PROOF:
        end = claim_length(frame.data)
        return tokens_in(frame.data[:end]) + floor_tokens_in(frame.data[end:])
    return tokens_in(frame.data)

frame_data_cost = sum(STANDARD_TOKEN_COST * frame_data_tokens(frame) for frame in tx.frames)

value_transfer_cost = sum(value_cost(frame) for frame in tx.frames)

frame_tx_intrinsic_gas = (
    FRAME_TX_INTRINSIC_COST
    + len(tx.frames) * FRAME_TX_PER_FRAME_COST
    + frame_data_cost
    + value_transfer_cost
)

standard_gas_limit = (
    frame_tx_intrinsic_gas
    + sum(frame.limits.execution for frame in tx.frames)
    + sum(frame.limits.state for frame in tx.frames)
)

def frame_floor_gas(frame):
    # A protocol verifier accepts only a valid proof of one fixed length, so its proof cannot carry arbitrary data.
    proof_bytes = 0
    if frame.mode == PROOF and frame.target in (SECP256K1_VERIFIER, LEANSPHINCS_VERIFIER):
        proof_bytes = len(frame.data) - claim_length(frame.data)
    return FLOOR_GAS_PER_BYTE * (70 + len(frame.data) - proof_bytes) + PROOF_FLOOR_GAS_PER_BYTE * proof_bytes

calldata_floor_gas = FRAME_TX_INTRINSIC_COST + sum(frame_floor_gas(frame) for frame in tx.frames)

max_gas = max(standard_gas_limit, calldata_floor_gas + sum(frame.limits.state for frame in tx.frames))
```

`frame_tx_intrinsic_gas` is the transaction's intrinsic cost in the sense of [EIP-2780](./eip-2780.md). It is derivable from the transaction fields alone, with no state access. It is charged entirely in the execution dimension and, together with the sum of the declared frame execution-gas limits, is limited by the [EIP-7825](./eip-7825.md) cap, while `max_gas` is limited by `TX_MAX_TOTAL_GAS_LIMIT` ([Constraints](#constraints)). `value_transfer_cost` charges `TX_VALUE_COST` for each frame which carries value, covering the recipient balance write and transfer log exactly as EIP-2780 prices top-level value transfers. State dependent costs do not enter this calculation and are charged at runtime inside frame state-gas budgets, as described below. The standard intrinsic prices `frame.data` at the weighted token rate of [EIP-7976](./eip-7976.md) (`tokens_in`), except the proof in a proof frame's `data`, which it prices uniformly (`floor_tokens_in`) because only its length is committed by `compute_sig_hash(tx)`. The floor prices 70 bytes for every frame and every byte of its `data` at `FLOOR_GAS_PER_BYTE`, except the proof of a proof frame that targets a [protocol verifier](#protocol-verifiers) this EIP defines, which it prices at `PROOF_FLOOR_GAS_PER_BYTE`. The 70 bytes are the sizes of the types of the other fields of a [`BasicFrame`](#merkleization): 1 each for `mode` and `flags`, 20 for `target`, 8 for each limit and 32 for `value`. An EIP that adds a protocol verifier specifies the floor rate of its proofs. The length of a proof frame's `data` is its claim length plus the committed proof length. `frame_tx_intrinsic_gas`, `calldata_floor_gas`, and `max_gas` therefore remain fully determined by `compute_sig_hash(tx)`. Per-frame cost and value cost are charged on the standard side only, as [EIP-7981](./eip-7981.md) keeps the per-entry access-list costs of [EIP-2930](./eip-2930.md) outside the floor.

###### Fee budget

The transaction's `max_fee` is a single budget covering execution, state, and blob gas. Let `base_fee_per_gas` be the [EIP-1559](./eip-1559.md) base fee and `blob_base_fee` the [EIP-4844](./eip-4844.md) blob base fee of the including block. The fee required to cover the worst case at these base fees, and the amount `max_cost` collected from the payer on approval, are:

```python
blob_gas = len(tx.blob_versioned_hashes) * GAS_PER_BLOB
required_max_fee = max_gas * base_fee_per_gas + blob_gas * blob_base_fee
max_priority_fee = min(
    tx.fees.max_priority_fee_per_gas * max_gas,
    tx.fees.max_fee - required_max_fee,
)
max_cost = required_max_fee + max_priority_fee
```

The transaction is invalid if `tx.fees.max_fee < required_max_fee`. This check depends only on the transaction and the including block's base fees and is performed before any frame executes. It guarantees `max_cost <= tx.fees.max_fee`.

`GASPRICE` returns `base_fee_per_gas + max_priority_fee // max_gas`. It depends only on the transaction and the including block's base fees, so every frame observes the same value. Excluding blob fees, the payer pays at least this much per unit of `gas_used`, and exactly this much when `max_fee` covers the full tip.

###### Frame gas pools

Each frame executes against two pools, initialized at frame entry:

```python
gas_left = frame.limits.execution
state_gas_left = frame.limits.state
```

The pools are independent:

- Execution-gas draws from `gas_left`, under unchanged EVM semantics. `gas_left` is the standard callframe gas pool. The `GAS` instruction returns the current callframe's `gas_left` and never observes `state_gas_left`. The `GAS_CALL_STIPEND` pre-state check of EIP-8037 applies to `gas_left` only.
- State-gas draws from `state_gas_left` only. `state_gas_left` is frame-scoped. EVM call frames at any depth within the frame draw from it directly. It is not forwarded, split, or divided per callframe like execution gas.
- A charge exceeding its remaining pool is an exceptional halt of the current callframe, with ordinary out-of-gas semantics. Execution gas can never be spent on state charges.

Charge points follow EIP-8037 unchanged. `SSTORE` state gas at the end of the opcode, the conditional account-creation charge of the `CALL*` and `CREATE`/`CREATE2` families in the creating frame, and code-deposit gas at deposit time. In addition, the frame-level account creation charge for value carrying frames ([Behavior](#behavior)) and the account creation charge applied by [`APPROVE`](#approve-instruction-0xaa) mirror EIP-2780's runtime account creation charges. A charge that exhausts either pool halts the current call frame rather than changing the transaction's static validity. As specified above, failure of a `VERIFY` frame nevertheless makes the transaction invalid.

###### State-gas attribution and refills

Every successful state-gas charge is attributed to the currently executing frame. After deducting the amount from `state_gas_left`, add it to that frame's receipt:

```python
state_gas_left -= amount
frame_receipts[current_frame_index].gas_used.state += amount
```

The receipt mutation is journaled together with the state creation that caused it. Journal entries are retained after a frame completes so that a later refill or atomic-batch rollback can update that frame's receipt. For an `SSTORE` charge, also journal the charging frame's index as the outstanding charge owner for that `(address, storage_key)`. The refill conditions of EIP-8037 apply unchanged, with *original value* meaning the slot value at the start of the transaction.

When a refill fires, subtract the amount from the receipt of the frame that paid the outstanding charge:

```python
owner = outstanding_charge.frame_index
frame_receipts[owner].gas_used.state -= amount
```

The destination of the spendable refill remains frame-isolated:

- If `owner == current_frame_index`, also credit the amount to the current frame's `state_gas_left`. A frame's spendable refills can never exceed its own outstanding charges, so `state_gas_left` never exceeds `frame.limits.state`.
- If `owner != current_frame_index`, reduce the owner frame's `gas_used.state` to return the correct amount during transaction settlement.

In both cases the storage slot's ownership entry is cleared, so a subsequent creation there is charged and attributed to whichever frame performs it.

All changes to `state_gas_left`, outstanding charge ownership, and frame receipts' `gas_used.state` fields are journaled at the same rollback boundaries as the associated state changes:

- When an EVM call frame reverts or halts exceptionally, restore the state-gas journal and the active frame's `state_gas_left` to the checkpoint covering that call and any associated pre-call state charge.
- When a frame reverts, restore the journal and `state_gas_left` to frame entry. Its final `gas_used.state` is therefore zero, and any changes it made to earlier receipts are undone. Both remaining pools count toward `tx_unused_gas`.
- When a frame halts exceptionally, perform the same state-gas restoration, but consume its entire execution-gas pool. Its final `gas_used.state` is zero.
- When an atomic batch is unrolled, restore the state-gas journal to the batch-entry checkpoint. Charges attributed to frames in the batch are removed from their receipts, while refills of charges attributed to frames before the batch are undone. Closed frame pools are not reopened.

EIP-8037 assigns no state-gas refill to `SELFDESTRUCT`, including when it deletes a contract created earlier in the transaction. Such an operation therefore does not modify the creating frame's `gas_used.state`.

###### Transaction settlement

Each frame's receipt reports its execution-gas usage measured at frame exit:

```python
if frame.mode == PROOF:
    # A proof frame is charged its full limit, so its usage does not depend on the proof.
    frame_receipt.gas_used.execution = frame.limits.execution
else:
    frame_receipt.gas_used.execution = frame.limits.execution - gas_left
```

At frame exit, `frame_receipt.gas_used.state` equals `frame.limits.state - state_gas_left`. It remains subject to journaled changes caused by later frames. After all frames and atomic rollbacks have completed, it is the frame's final attributed state gas. The sum of frame execution and state usage does not generally equal the transaction's `gas_used`: intrinsic costs are charged outside frame budgets, while the storage refund and calldata floor apply at the transaction level.

Gas not charged at settlement includes execution and state gas left in frame pools at frame exit, skipped-frame budgets, and state gas removed from a receipt by a later refill or rollback. None of this gas becomes available to a subsequent frame. Let `frame_receipts` be the ordered frame receipt list. After all frames, the total amount not charged can be calculated as:

```python
tx_unused_gas = sum(
    (frame.limits.execution - frame_receipt.gas_used.execution)
    + (frame.limits.state - frame_receipt.gas_used.state)
    for frame, frame_receipt in zip(tx.frames, frame_receipts)
)
```

Storage gas refunds ([EIP-3529](./eip-3529.md)) accumulate across frames into a single transaction-scoped `refund_counter`. Changes made to the counter by a reverted or exceptionally halted frame, or by frames unrolled as part of a failed atomic batch, are discarded together with that frame's state changes. State-gas refills have already reduced the owning frame receipts before settlement. At the end of the transaction, apply the storage refund and the [EIP-7976](./eip-7976.md) calldata floor — compared against the transaction's execution component — to get the final `gas_used` value:

```python
gas_used_before_refund = standard_gas_limit - tx_unused_gas
applied_refund = min(refund_counter, gas_used_before_refund // MAX_REFUND_QUOTIENT)
gas_used_after_refund = gas_used_before_refund - applied_refund

tx_state_gas = sum(fr.gas_used.state for fr in frame_receipts)
tx_execution_gas = max(gas_used_after_refund - tx_state_gas, calldata_floor_gas)

gas_used = tx_execution_gas + tx_state_gas
```

`gas_used` is by construction the sum of the transaction's two block-accounted dimensions. When the calldata floor binds, it exceeds EIP-7976's transaction-total floor: state gas never absorbs into the data floor (see [Calldata floor and payment](#calldata-floor-and-payment)).

Because a state-gas refill directly reduces `frame_receipt.gas_used.state`, it reduces `gas_used_before_refund` and is not subject to the refund cap. Per EIP-8037, a refill reverses a charge for state that was never durably created, while a refund rebates work that was actually performed.

The payer's refund is then computed below using the final `gas_used` value:

```python
base_fee_paid = gas_used * base_fee_per_gas + blob_gas * blob_base_fee
priority_fee_paid = min(
    tx.fees.max_priority_fee_per_gas * gas_used,
    max_cost - base_fee_paid,
)
payer_refund = max_cost - base_fee_paid - priority_fee_paid
```

`base_fee_paid` is burned and `priority_fee_paid` is credited to the coinbase. Since `gas_used <= max_gas`, `base_fee_paid <= required_max_fee <= max_cost`, so `payer_refund` is never negative and the payer never pays more than `tx.fees.max_fee`.

After execution, return `payer_refund` to the payer. This is the `frame.target` that called `APPROVE(APPROVE_PAYMENT)` or `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)`.

###### Block-level gas accounting

Blocks account for the two dimensions separately, per EIP-8037. Because this EIP requires [EIP-7778](./eip-7778.md), the storage refund does not reduce the gas counted toward the block gas limit, so the execution dimension is accounted before the refund. This is the EIP-8037 EIP-7778 integration applied to the frame transaction's explicit dimensions: the state dimension stays net, since a state-gas refill reverses a charge for state that was never durably created rather than rebating performed work.

```python
block_execution_gas = max(gas_used_before_refund - tx_state_gas, calldata_floor_gas)

block_output.block_execution_gas_used += block_execution_gas
block_output.block_state_gas_used += tx_state_gas
```

All intrinsic costs are execution gas, so the execution dimension is the transaction total less its net state gas. The payer is charged `gas_used = tx_execution_gas + tx_state_gas` (post-refund), while the block counts `block_execution_gas + tx_state_gas` (execution pre-refund): the refund lowers the payer's cost without freeing the block capacity the transaction occupied, exactly as EIP-7778 intends. The block header `gas_used`, the block validity condition, and the base fee update rule follow EIP-8037 unchanged.

A frame transaction may be included in a block only if its worst case fits the remaining capacity of **each** dimension:

```python
execution_reservation = max(
    frame_tx_intrinsic_gas + sum(frame.limits.execution for frame in tx.frames),
    calldata_floor_gas,
)
state_reservation = sum(frame.limits.state for frame in tx.frames)

assert execution_reservation <= block_gas_limit - block_output.block_execution_gas_used
assert state_reservation <= block_gas_limit - block_output.block_state_gas_used
```

Because both budgets are explicit, these reservations are exact per dimension; no portion of the transaction's gas is reserved in both dimensions at once, as it must be under EIP-8037's reservoir model.

##### Blob handling

When `blob_versioned_hashes` is non-empty, the transaction is a blob-carrying transaction and follows [EIP-4844](./eip-4844.md), where the payer is also the blob-fee payer. The following distinctions from EIP-4844 must also be adhered to:

- Blob gas is paid from the `max_fee` budget at `blob_base_fee` (see [Fee budget](#fee-budget)); there is no separate per-blob-gas fee cap. The payer is charged `blob_gas * blob_base_fee`, which is burned.
- It contributes `len(blob_versioned_hashes) * GAS_PER_BLOB` to the block's `blob_gas_used` and counts against the blob limits of the active fork. The per-transaction blob limit of [EIP-7594](./eip-7594.md) applies unchanged.
- Unlike EIP-4844 transactions, a frame transaction is not required to carry blobs.
- The `BLOBHASH` instruction returns `tx.blob_versioned_hashes[index]` in every frame other than a proof frame, per EIP-4844. In a proof frame it results in an exceptional halt, as the [pure context](#pure-context) requires.

##### Default code

Frame transactions can be used by accounts who do not have deployed code via the "default code" mechanism. A frame executes the default code when its target has no code or, unless it is a proof frame, is [delegated to the default code](#delegation-to-the-default-code). The default code is defined by this specification and evaluated natively: it is not EVM code, and no account holds it. Its behavior is defined below:

- If `mode` is `VERIFY`:
  - Read the allowed approval scope from the flags field: `allowed_scope = frame.flags & APPROVE_SCOPE_MASK`.
  - If `allowed_scope == APPROVE_NONE`, revert.
  - If `frame.data` is not empty, revert.
  - If the transaction does not [prove the key](#account-key) of `frame.target`, revert.
  - Call `APPROVE(allowed_scope)`.
- If `mode` is `PROOF`:
  - Revert. An account without code is not a verifier.
- If `mode` is `SENDER`, `frame.target == tx.sender`, `len(frame.data) >= 1` and `frame.data[0] == SET_DELEGATE_SELECTOR`:
  - Perform the [set-delegate operation](#set-delegate-operation).
- If `mode` is `SENDER`, `frame.target == tx.sender`, `len(frame.data) >= 1` and `frame.data[0] == SET_KEY_SELECTOR`:
  - Perform the [set-key operation](#set-key-operation).
- If `mode` is `SENDER`, `frame.target == tx.sender`, `len(frame.data) >= 1` and `frame.data[0] == VOUCH_SELECTOR`:
  - Perform the [vouch operation](#vouch-operation).
- Otherwise, if `mode` is `SENDER` or `DEFAULT`:
  - Return successfully as if calling empty code.

Apart from the set-delegate, set-key, and vouch operations, and the storage reads wherever it tests the [key](#account-key) of a keyed account, the default code draws no execution gas of its own: the frame's only other execution charge is the target's access, taken at frame entry ([Behavior](#behavior)). Its `APPROVE` may charge state gas for sender-account creation, as specified in the [`APPROVE`](#approve-instruction-0xaa) instruction's behavior. A frame whose `limits.execution` cannot cover the entry access charge halts exceptionally before the default code is evaluated — which, for a `VERIFY` or `PROOF` frame, invalidates the transaction.

###### Delegation to the default code

`DEFAULT_ACCOUNT` is a reserved address that stands for the default code. It holds no code. An account is **delegated to the default code** (a **keyed account**) if its code is the ECDSA-disabled delegation indicator `0xef0101 || DEFAULT_ACCOUNT`. A frame whose target is such an account executes the default code, as it does for an account without code. A proof frame does not: a verifier cannot be a delegated account, so it halts exceptionally, as for any other delegation ([Pure Context](#pure-context)).

In every other respect the indicator is an ordinary ECDSA-disabled delegation indicator. `SETSELFDELEGATE` of [EIP-7851](./eip-7851.md) and the [set-key operation](#set-key-operation) write `0xef0101 || DEFAULT_ACCOUNT`, and the [set-delegate operation](#set-delegate-operation) replaces it with a delegation to a wallet. An [EIP-7702](./eip-7702.md) delegation `0xef0100 || DEFAULT_ACCOUNT` does not execute the default code: frames follow it as an ordinary delegation to an address without code, and its ECDSA key remains active to replace or clear the delegation via EIP-7702. A message call to a keyed account follows the indicator as EIP-7702 specifies, with the usual access charge for the delegate, and executes the empty code at `DEFAULT_ACCOUNT`, as a call to an account without code does. `EXTCODESIZE`, `EXTCODECOPY` and `EXTCODEHASH` read the 23 bytes of the indicator. A frame that executes the default code does not follow the indicator. Nothing is loaded from `DEFAULT_ACCOUNT`, so the frame pays no access for it, and the address is not added to `accessed_addresses` or to the [EIP-7928](./eip-7928.md) block access list. Unlike an ECDSA-disabled delegation to any other address without code, one to `DEFAULT_ACCOUNT` does not by itself leave an account unable to act: it acts through the default code, with the key in its storage.

A keyed account's ECDSA key is off, as EIP-7851 specifies, and the default code authenticates it against the [key](#account-key) in its storage.

###### Account key

The default code authenticates an account with one key: a verifier, together with the `key` of a [claim](#proof-frames) under that verifier.

- A [keyed account](#delegation-to-the-default-code) holds its key in its storage. The byte string `verifier (20 bytes) || k (1 byte) || key (k bytes)`, right-padded with zero bytes to a multiple of 32 bytes, is stored as 32-byte words in consecutive slots starting at `KEY_SLOT`: two words if `k <= 43`, otherwise three.
- For an account without code, the verifier is `SECP256K1_VERIFIER` and the key is the account's address, left-padded to 32 bytes.

```python
def account_key(account):
    if state[account].code != bytes.fromhex("ef0101") + DEFAULT_ACCOUNT:
        return SECP256K1_VERIFIER, account.rjust(32, b"\x00")
    data = sload(account, KEY_SLOT) + sload(account, KEY_SLOT + 1)
    verifier, k = data[:20], data[20]
    if not 32 <= k <= 64:
        revert()
    if k > 43:
        data += sload(account, KEY_SLOT + 2)
    return verifier, data[21:21 + k]

def proves_key(tx, verifier, key):
    sig_hash_40 = compute_sig_hash_40(tx)
    claims = [bytes([len(key), m]) + key + sig_hash_40[:m] for m in (32, 40)]
    for frame in tx.frames:
        if frame.mode == PROOF and frame.target == verifier and resolve_claim(frame.data, sig_hash_40) in claims:
            return True
    return False
```

The transaction **proves the key** of an account if `proves_key(tx, *account_key(account))`: one of its proof frames proves, under the account's verifier, a claim with the account's key and the [signature hash](#signature-hash) of 32 or 40 bytes as its `msg`. This is the test that [`HASCLAIM`](#hasclaim-instruction-0xb4) makes for each of the two claims. The verifier decides which of the two lengths it accepts.

`sload(account, slot)` reads a slot of the account's storage as an `SLOAD` executed by that account does: it charges the slot's warm or cold storage access ([EIP-2929](./eip-2929.md)) from `gas_left`, halting the frame exceptionally if `gas_left` cannot cover it, and it adds the slot to `accessed_storage_keys`.

###### Set-key operation

The set-key operation sets the [key](#account-key) of `tx.sender` and makes it a [keyed account](#delegation-to-the-default-code) if it is not one yet. For an account whose ECDSA key is still on, it turns that key off. For a keyed account, it replaces the key. `frame.data` is `SET_KEY_SELECTOR || verifier || key`, where `verifier` is a 20-byte address and `key` is 32 to 64 bytes. The operation is evaluated as follows:

1. If `len(frame.data)` is less than 53 or greater than 85, revert.
2. If the transaction does not [prove the key](#account-key) of `tx.sender`, revert.
3. If `proves_key(tx, verifier, key)` is false, i.e. the transaction does not prove the new key, revert.
4. If `tx.sender` is not a keyed account (its code is empty), write the indicator as the [set-delegate operation](#set-delegate-operation) writes its own:
    - If `tx.sender` does not exist under the existence rule of [EIP-8037](./eip-8037.md), charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` from `state_gas_left`.
    - Charge `SETSELFDELEGATE_WRITE_GAS` from `gas_left` and `STATE_BYTES_PER_AUTH_BASE * CPSB` from `state_gas_left`.
    - Set the code of `tx.sender` to `0xef0101 || DEFAULT_ACCOUNT`.
5. Store `verifier || len(key) || key` at `KEY_SLOT`, in the layout of the [account key](#account-key): two words if `len(key) <= 43`, otherwise three. The words are written in increasing slot order, each as an `SSTORE` to its slot executed by `tx.sender`, with the checks, charges, refunds and journaling of that instruction. A third word that the new key does not use is neither read nor cleared.

The frame then ends successfully, with no return data and no logs. A failed check in steps 1 to 3 reverts. A charge that its pool cannot cover, including one for reading the current key, halts the frame exceptionally, which consumes its execution gas. `verifier` is not accessed. `frame.value` is handled at frame entry, as for the set-delegate operation. The operation does not change the sender's nonce or the approval context. Its writes are ordinary state changes of the frame: they are undone if the frame's atomic batch is unrolled, and [EIP-7928](./eip-7928.md) records them as it records any other code change and storage write of `tx.sender`. A later test of the account's key in the same transaction reads the new key.

###### Set-delegate operation

The set-delegate operation gives `tx.sender` an ECDSA-disabled delegation, as defined in [EIP-7851](./eip-7851.md). `frame.data` is `SET_DELEGATE_SELECTOR || delegate`, where `delegate` is a 20-byte address. The operation is evaluated as follows:

1. If `len(frame.data) != SET_DELEGATE_DATA_LENGTH`, or `delegate` is the zero address or `DEFAULT_ACCOUNT`, revert.
2. If the transaction does not [prove the key](#account-key) of `tx.sender`, revert.
3. If `tx.sender` does not exist under the existence rule of [EIP-8037](./eip-8037.md), charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` from `state_gas_left`.
4. Charge `SETSELFDELEGATE_WRITE_GAS` from `gas_left`. If the code of `tx.sender` is empty, also charge `STATE_BYTES_PER_AUTH_BASE * CPSB` from `state_gas_left`.
5. Set the code of `tx.sender` to `0xef0101 || delegate`. The frame ends successfully, with no return data and no logs.

A failed check in steps 1 and 2 reverts. A charge that its pool cannot cover, including one for reading the key of a keyed account, halts the frame exceptionally, which consumes its execution gas. `delegate` is not accessed. `frame.value` is handled at frame entry as for any frame ([Behavior](#behavior)), before the operation is evaluated; the transfer from `tx.sender` to itself changes no balance. The operation does not execute the `SETSELFDELEGATE` instruction of EIP-7851, which halts on an existing account without code. It makes the write that the instruction causes for a delegated account.

The write is made when the frame ends, so the next frame already runs the code of `delegate`. [EIP-7928](./eip-7928.md) records it as any other code change of `tx.sender`. Where this specification refers to an [EIP-7702](./eip-7702.md) delegation or delegation indicator, an ECDSA-disabled delegation is included, except under [Transaction origination](#transaction-origination).

###### Vouch operation

The vouch operation writes to the [EIP-8565](./eip-8565.md) vouch storage of `tx.sender`, allowing a [keyed account](#delegation-to-the-default-code) on the default code to vouch for a single `ecRecover` signature (or clear a vouch) for later frames of the same transaction. `frame.data` is `VOUCH_SELECTOR || key || value`, where `key` and `value` are 32-byte words. The operation is evaluated as follows:

1. If `len(frame.data) != VOUCH_DATA_LENGTH`, revert.
2. If the transaction does not [prove the key](#account-key) of `tx.sender`, revert.
3. Charge `VOUCH_GAS` from `gas_left`.
4. Set the [EIP-8565](./eip-8565.md) vouch storage of `tx.sender` at `key` to `value`. The frame ends successfully, with no return data and no logs.

A failed check in steps 1 and 2 reverts. A charge that `gas_left` cannot cover, including one for reading the key of a keyed account, halts the frame exceptionally, which consumes its execution gas. `frame.value` is handled at frame entry, as for the set-delegate operation. The operation does not change the sender's nonce or the approval context, charges no state gas, adds nothing to `accessed_storage_keys`, and creates no [EIP-7928](./eip-7928.md) block access list record (beyond any storage reads of `KEY_SLOT` for a keyed account).

A `value` of zero clears the vouch with no refund. The write follows the vouch storage rules of EIP-8565: it lasts to the end of the transaction across subsequent frames unless cleared, and is undone if the frame's atomic batch is unrolled. Like the `VOUCH` instruction, any account running the default code may execute the operation, though `ecRecover` consults vouch storage only when the [EIP-8151](./eip-8151.md) account code check rejects the recovered address.

### `APPROVE` Instruction (`0xaa`)

The `APPROVE` instruction exits the current EVM call frame successfully and updates the transaction-scoped approval context based on the `scope` operand. The `offset` and `length` operands designate a memory region that becomes the call frame's return data, following `RETURN` semantics.

#### Stack

| Stack      | Value        |
| ---------- | ------------ |
| `top - 0`  | `offset`     |
| `top - 1`  | `length`     |
| `top - 2`  | `scope`      |

#### Scope Operand

The `scope` operand is a bitmask. Define the following constants:

- `APPROVE_NONE` (`0x0`): No approval scope allowed - the current frame is not allowed to approve any scope.
- `APPROVE_PAYMENT` (`0x1`): Approval of payment - the contract approves paying the total gas cost for the transaction.
- `APPROVE_EXECUTION` (`0x2`): Approval of execution - the sender contract approves future frames calling on its behalf.
    - Note this is only valid when `frame.target` equals `tx.sender`.
- `APPROVE_EXECUTION_AND_PAYMENT` (`0x3`): Approval of payment and execution.

`APPROVE_SCOPE_MASK` is defined as an alias for `APPROVE_EXECUTION_AND_PAYMENT`.

#### Behavior

The behavior of `APPROVE` is defined as follows:

- If the current transaction is not a frame transaction, an exceptional halt occurs.
- If execution is in a static context ([EIP-214](./eip-214.md)) and `frame.mode` is not `VERIFY`, an exceptional halt occurs.
- If `ADDRESS != frame.target`, revert.
- Ensure that `scope` is one of the caller's allowed scopes in `frame.flags`, otherwise revert.
    - To check this, evaluate that `scope != 0` and `scope & ~(frame.flags & APPROVE_SCOPE_MASK) == 0`.
- Depending on the value of `scope`, perform the following:
    - For `APPROVE_EXECUTION`:
        - If `sender_approved == true`, revert the current call frame.
        - If `frame.target != tx.sender`, revert the current call frame.
        - Set `sender_approved = true`.
    - For `APPROVE_PAYMENT`
        - If `payer` was already set, revert the current call frame.
        - If `frame.target` has insufficient balance, revert the current call frame.
        - If `sender_approved == false`, revert the current call frame.
        - If the sender's nonce is `2**64 - 1`, halt the current call frame exceptionally.
        - Immediately before incrementing the sender's nonce, if `tx.sender` does not exist under the existence rule of [EIP-8037](./eip-8037.md), charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` from the current frame's `state_gas_left`. If the pool cannot cover the charge, halt the current call frame exceptionally without applying any approval effects.
        - Increment the sender's nonce, set `payer = frame.target`, and collect the transaction's `max_cost` from `payer`.
    - For `APPROVE_EXECUTION_AND_PAYMENT`:
        - If `sender_approved` or `payer` was already set, revert the current call frame.
        - If `frame.target` != `tx.sender`, revert the current call frame.
        - If `frame.target` has insufficient balance, revert the current call frame.
        - If the sender's nonce is `2**64 - 1`, halt the current call frame exceptionally.
        - Immediately before incrementing the sender's nonce, if `tx.sender` does not exist under the existence rule of [EIP-8037](./eip-8037.md), charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` from the current frame's `state_gas_left`. If the pool cannot cover the charge, halt the current call frame exceptionally without applying any approval effects.
        - Set `sender_approved = true`, increment the sender's nonce, set `payer = frame.target`, and collect the transaction's `max_cost` from `payer`.

#### Gas

`APPROVE` charges the memory expansion gas for the return-data region `[offset, offset + length)`, with no additional execution-gas base cost, matching `RETURN`. Updating the transaction-scoped approval context has no additional execution-gas cost: its once-per-transaction effects — the sender nonce increment, setting `payer`, and collecting the maximum cost — are already covered by the frame transaction's intrinsic cost, exactly as they are for a standard transaction. If incrementing the nonce creates the sender account, the state-gas charge specified above applies in addition.

### Introspection

The instructions in this section provide the needed introspection capabilities of the new frame transaction type and the frame objects themselves, including some runtime information like the execution result status.

The instructions in this section are defined only during the execution of a frame transaction. Executing any of them in the context of any other transaction type results in an exceptional halt.

`FRAMEDATALOAD` and `FRAMEDATACOPY` use the following data source, including for a zero-length copy. `current_frame` is the executing **transaction frame**, also during nested EVM calls. The `data` of a proof frame cannot be read.

```python
def frame_data(tx, current_frame, frame_index):
    if current_frame.mode == PROOF or frame_index >= len(tx.frames):
        exceptional_halt()
    frame = tx.frames[frame_index]
    if frame.mode == PROOF:
        exceptional_halt()
    return frame.data
```

#### `TXPARAM` Instruction `(0xb0)`

This instruction gives access to transaction-scoped information. The gas cost of this operation is `2`. It takes one value from the stack, `param`, and returns the associated transaction value to the stack. See the table for the full mapping.

| `param` | Name                               | Return value                                                                                                                 |
|---------|------------------------------------|------------------------------------------------------------------------------------------------------------------------------|
| 0x00    | `TXPARAM_TYPE`                     | current transaction type                                                                                                     |
| 0x01    | `TXPARAM_NONCE`                    | `nonce`                                                                                                                      |
| 0x02    | `TXPARAM_SENDER`                   | `sender`                                                                                                                     |
| 0x03    | `TXPARAM_MAX_PRIORITY_FEE_PER_GAS` | `fees.max_priority_fee_per_gas`                                                                                              |
| 0x04    | `TXPARAM_MAX_FEE`                  | `fees.max_fee`                                                                                                               |
| 0x07    | `TXPARAM_BLOB_COUNT`               | `len(blob_versioned_hashes)`                                                                                                 |
| 0x09    | `TXPARAM_FRAME_COUNT`              | `len(frames)`                                                                                                                |
| 0x0A    | `TXPARAM_CURRENT_FRAME_INDEX`      | currently executing frame index                                                                                              |
| 0x0B    | `TXPARAM_STATE_GAS_LEFT`           | `state_gas_left` remaining in the currently executing frame                                                                  |


Undefined `param` values result in an exceptional halt.

#### `FRAMEDATALOAD` Instruction `0xb1`

This opcode loads one 32-byte word of data from frame input. Gas cost: 3 (matches CALLDATALOAD).

It takes two values from the stack and places the retrieved word on the stack:

| Stack     | Value        |
| --------- | ------------ |
| `top - 0` | `offset`     |
| `top - 1` | `frameIndex` |

The operation semantics match CALLDATALOAD, returning a word of data from the chosen
frame's `data`, starting at the given byte `offset`.

#### `FRAMEDATACOPY` Instruction (`0xb2`)

This opcode copies data frame input into the contract's memory. Its gas cost is calculated
exactly as for `CALLDATACOPY`, including the fixed cost of 3, the per-word copy cost, and
the standard EVM memory expansion cost.

It takes four values from the stack and produces no output:

| Stack     | Value        |
| --------- | ------------ |
| `top - 0` | `memOffset`  |
| `top - 1` | `dataOffset` |
| `top - 2` | `length`     |
| `top - 3` | `frameIndex` |

The operation semantics match CALLDATACOPY, copying `length` bytes from the chosen frame's
`data`, starting at the given byte `dataOffset`, into a memory region starting at
`memOffset`.

#### `FRAMEPARAM` Instruction (`0xb3`)

This instruction gives access to frame-scoped information. The gas cost of this operation is `2`. It takes two values from the stack, `frameIndex` on top and `param` second from top.

| `param` | Name                             | `frameIndex` | Return value                                              |
|---------|----------------------------------|--------------|-----------------------------------------------------------|
| 0x00    | `FRAMEPARAM_TARGET`              | frameIndex   | `target`                                                  |
| 0x01    | `FRAMEPARAM_EXECUTION_GAS_LIMIT` | frameIndex   | `limits.execution`                                        |
| 0x02    | `FRAMEPARAM_MODE`                | frameIndex   | `mode`                                                    |
| 0x03    | `FRAMEPARAM_FLAGS`               | frameIndex   | `flags`                                                   |
| 0x04    | `FRAMEPARAM_DATA_LENGTH`         | frameIndex   | `len(data)`                                               |
| 0x05    | `FRAMEPARAM_STATUS`              | frameIndex   | `status` (exceptional halt if current/future)             |
| 0x06    | `FRAMEPARAM_ALLOWED_SCOPE`       | frameIndex   | `allowed_scope` (`frame.flags & APPROVE_SCOPE_MASK`)      |
| 0x07    | `FRAMEPARAM_ATOMIC_BATCH`        | frameIndex   | `atomic_batch` (`(frame.flags >> 2) & 0x01`, returns 0/1) |
| 0x08    | `FRAMEPARAM_VALUE`               | frameIndex   | `value`                                                   |
| 0x09    | `FRAMEPARAM_STATE_GAS_LIMIT`     | frameIndex   | `limits.state`                                            |
| 0x0A    | `FRAMEPARAM_EXECUTION_GAS_USED`  | frameIndex   | `gas_used.execution` (exceptional halt if current/future) |
| 0x0B    | `FRAMEPARAM_STATE_GAS_USED`      | frameIndex   | `gas_used.state` (exceptional halt if current/future)     |

Notes:

- The `status` field (0x05) returns `0` for failure, `1` for success, or `2` for a frame skipped due to a failed atomic batch.
- The `gas_used.execution` (0x0A) and `gas_used.state` (0x0B) fields return the current values recorded in the frame's receipt. Like `status`, they are defined only for frames that have completed; accessing them for the current frame or a subsequent frame results in an exceptional halt. A completed frame's `gas_used.state` may subsequently decrease when another frame refills state gas attributed to it, or be restored if that later change is rolled back. `gas_used.execution` does not change after frame completion.
- Undefined `param` values result in an exceptional halt.
- Out-of-bounds access for `frameIndex` results in an exceptional halt.
- Attempting to access the return `status` of the current frame or a subsequent frame results in an exceptional halt.


#### `HASCLAIM` Instruction (`0xb4`)

`HASCLAIM(verifier, offset, length)` pops three words, top first. Let `slice` be the memory slice `[offset, offset + length)` and `sig_hash_40 = compute_sig_hash_40(tx)`. It pushes `1` if `claim_length(slice) == length` and a proof frame's target, left-padded to 32 bytes, equals `verifier` and `resolve_claim(frame.data, sig_hash_40)` equals `resolve_claim(slice, sig_hash_40)` byte for byte. Otherwise, including when `claim_length(slice)` fails, it pushes `0`.

| Stack     | Value      |
|-----------|------------|
| `top - 0` | `verifier` |
| `top - 1` | `offset`   |
| `top - 2` | `length`   |

If `length` is outside 66 to 130 inclusive, the instruction costs 3 gas and returns `0` without accessing memory. Otherwise it costs `3 + 3 * ceil(length / 32)` gas plus the usual memory expansion cost for the slice. Memory expands even on a miss.

Notes:

- The slice includes both length bytes and excludes the proof. As in a proof frame, a `msg` of exactly 32 or 40 zero bytes stands for the signature hash of the same length, so code tests for a signature over the transaction with a zero `msg`. No claim of such a literal zero message exists, so code that passes a caller's `msg` to `HASCLAIM` should reject a zero one unless it means the signature hash.
- `verifier` is compared as a full 32-byte word: a `verifier` with any of its upper 12 bytes set matches no claim.
- Within a transaction, the result depends only on the set of claims its proof frames prove, not on their order, on how many prove the same claim, or on their proofs. A threshold check must count each authorized signer at most once.
- A transaction is valid only if every claim holds, so `1` means that `verifier` accepted a proof for `key` and `msg`. A claim is only as sound as its verifier, so code must pass a `verifier` it trusts ([Verifier Trust](#verifier-trust)).
- The claims are fixed before any other frame executes, so a client can index the resolved claims by verifier and encoded bytes once per transaction.

### Transaction origination

Do not apply the restriction put in place by [EIP-3607](./eip-3607.md) to frame transactions.
Specifically, `SENDER` frames originate calls where `tx.sender` is a contract account.
Validation logic for other transaction types remains unchanged, i.e. the transaction is only valid if the sender account's code is either empty or an EIP-7702 delegation indicator `0xef0100 || address`. An ECDSA-disabled delegation `0xef0101 || address` does not qualify, as EIP-7851 specifies.

### Mempool

The public mempool admits only frame transactions in which the sender approves both execution and payment in one frame. The following rules govern public propagation, not block validity. Nodes MAY accept other transactions locally or privately but MUST NOT propagate them through the public mempool.

#### Structural Rules

The [validation prefix](#validation-prefix-and-execution-body) MUST consist of the following frames, in order:

1. Zero or more `PROOF` frames, each targeting a [protocol verifier](#protocol-verifiers) defined by this EIP.
2. Optionally, one [expiry verifier frame](#expiry-verifier-frame).
3. Optionally, one **deploy frame**, which creates `tx.sender`. It is a `DEFAULT` frame with zero `flags` that targets the `FACTORY_ADDRESS` of [EIP-7997](./eip-7997.md). Its `data` is `salt || initcode`, where `salt` is 32 bytes and `keccak256(0xff || FACTORY_ADDRESS || salt || keccak256(initcode))[12:] == tx.sender`.
4. One `VERIFY` frame with `flags == APPROVE_EXECUTION_AND_PAYMENT` (`0x3`) targeting `tx.sender`.

No `VERIFY` frame may follow this prefix. The public mempool places no further restrictions on the execution body.

The sum of `limits.execution` over the prefix MUST NOT exceed `MAX_VERIFY_GAS = 100_000`, and the sum of `limits.state` MUST NOT exceed `MAX_VERIFY_STATE_GAS = 500_000`. Both sums include the proof, expiry and deploy frames. Intrinsic gas, including the cost of frame data, does not count toward either limit.

#### Validation Prefix

Before reading sender state, the node checks the [static constraints](#constraints), chain ID and structural rules above. If the pool already holds a validated transaction with the same [transaction hash](#transaction-hash), the node drops the arrival; transactions still awaiting validation do not count and are not incumbents for replacement. The node then verifies the proofs in frame order, stopping at the first failure. Each proof frame must cover both its entry access charge and its verifier's cost.

The node checks that `tx.nonce` equals the sender's current nonce and that the sender's balance covers `tx.fees.max_fee`. If an expiry verifier frame is present, the code at `EXPIRY_VERIFIER` must match the canonical runtime code and the current head's timestamp must not exceed the deadline. If a deploy frame is present, `tx.nonce` must be zero, `tx.sender` must have no code, and the code at `FACTORY_ADDRESS` must be the runtime code that EIP-7997 specifies.

The node simulates the prefix against the current head, retaining the full transaction for introspection. Every frame must succeed. The sender's `VERIFY` frame must execute `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)` and leave `payer == tx.sender`. The node stops there, without executing the body. It MAY evaluate the default code and expiry check directly if the result, including gas charges, is identical.

The sender may use the [default code](#default-code), its own contract code, or an [EIP-7702](./eip-7702.md) or [EIP-7851](./eip-7851.md) delegation to an existing, non-delegated contract. A deploy frame can install any of these except an EIP-7702 delegation.

In addition to the usual static execution rules, the node MUST reject the transaction if the sender's `VERIFY` frame:

- reads storage outside `tx.sender`, or executes `BALANCE`, `SELFBALANCE`, `EXTCODESIZE`, `EXTCODECOPY` or `EXTCODEHASH`;
- executes `GASPRICE`, `BLOCKHASH`, `COINBASE`, `TIMESTAMP`, `NUMBER`, `PREVRANDAO`, `GASLIMIT`, `BASEFEE`, `BLOBBASEFEE` or `SLOTNUM` ([EIP-7843](./eip-7843.md));
- makes any call other than a `STATICCALL` to a precompile permitted in the [pure context](#pure-context);
- executes `GAS` except immediately before such a `STATICCALL`, or reads `FRAMEPARAM_EXECUTION_GAS_USED`.

The same rules apply to the `initcode` of a deploy frame, which is not static. It may also write the storage of `tx.sender` and execute `SETSELFDELEGATE` ([EIP-7851](./eip-7851.md)). It MUST NOT execute `CREATE`, `CREATE2` or `SELFDESTRUCT`.

#### Replacement and Eviction

A node MUST keep at most one pending frame transaction per sender. A replacement must have the same nonce and pass all admission checks before the old transaction is removed. Both `max_fee` and `max_priority_fee_per_gas` should increase by at least a node-configured increment (10% by default).

On each new head, including after a reorg, the node removes included transactions and MUST drop any transaction whose deadline is less than the head timestamp. It revalidates the remaining transactions and evicts those that no longer qualify. Unchanged results may be reused, including verified proofs. Revalidation must account for changes to the sender's nonce, balance, code, storage read during validation (including, for a keyed account, its [key](#account-key)), the delegate's code, the factory's code and the expiry verifier's code, as applicable.

Under resource pressure, nodes should evict invalid transactions first, then those nearest expiry, then those with the lowest effective priority fee. Evicted or replaced transactions must not be propagated again without fresh admission.

#### Peer Handling

A node MUST disconnect a peer that supplies a provably invalid frame transaction payload under the network and fork rules shared by both peers. This includes malformed encoding, violations of the static consensus constraints and failed protocol proofs. An announcement alone is not evidence of a failed proof.

A node MUST NOT disconnect a peer solely for a mempool policy rejection, a difference in fork view or a state-dependent failure, including a stale nonce, insufficient funds, failed sender approval or expired deadline. Nodes SHOULD rate-limit repeated state-dependent failures per peer.

### Networking

A frame transaction has two hashes in the mempool:

- The **payload hash**, the first 32 bytes of `hash_tree_root(ssz_transaction(tx))`, identifies the transaction with its proofs. It is computed from the transaction itself, not from a pooled wrapper or blob sidecar.
- The [transaction hash](#transaction-hash) is shared by variants that differ only in proofs of the same length.

Nodes MUST use the payload hash wherever they track a frame transaction by hash to decide whether to request, validate, or relay it, including announcements (`NewPooledTransactionHashes`), requests (`GetPooledTransactions`), the set of transactions a peer is known to have, pending requests, transactions awaiting validation, and the pool index used to check announcements and serve `GetPooledTransactions`. A node that records rejected transactions MUST key them by payload hash, never by transaction hash. A delivery satisfies a request only if its payload hash matches the requested hash. A delivery that fails wrapper or blob sidecar validation does not complete the request. Failure to validate a pooled wrapper or blob sidecar is not grounds for recording its transaction payload as invalid.

The only exception is the duplicate check in [validation prefix](#validation-prefix), which drops an arrival if the pool already holds a validated transaction with the same transaction hash. Transactions still awaiting validation do not count, and are not incumbents for replacement either.

So a variant with an invalid proof frame cannot count as a validated duplicate, match a valid variant in a payload-hash lookup, or satisfy a request for that valid variant. Rejecting one variant does not reject another.

Outside request, validation, and relay decisions, JSON-RPC uses the transaction hash, and removing included transactions from the pool MAY use the transaction hash or the [replacement key](#replacement-and-eviction).

In the `Receipts` message of the protocol version carrying this fork, a frame transaction receipt is encoded mirroring its consensus `ReceiptPayload`:

```
receipt = [tx-type, cumulative-gas, payer, [[status, [execution-gas-used, state-gas-used], logs], ...]]
```

A frame transaction with non-empty `blob_versioned_hashes` is propagated with its blob sidecar exactly as an [EIP-4844](./eip-4844.md) blob transaction. During transaction gossip responses (`PooledTransactions`), its [EIP-2718](./eip-2718.md) `TransactionPayload` is wrapped per [EIP-7594](./eip-7594.md):

```
rlp([tx_payload_body, wrapper_version, blobs, commitments, cell_proofs])
```

The wrapper is validated with the same rules as EIP-7594: matching counts, `commitments` corresponding to `blob_versioned_hashes` via `kzg_to_versioned_hash`, and cell proof verification. Like blob transactions, blob-carrying frame transactions are not broadcast in full `Transactions` messages; they are announced via `NewPooledTransactionHashes` and requested on demand.

For body retrieval responses (`BlockBodies`), the plain `TransactionPayload` is used, as for blob transactions.

A frame transaction with empty `blob_versioned_hashes` uses the plain `TransactionPayload` with no wrapper.

## Rationale

### Canonical signature hash

The signature hash is SHAKE256, the standard extendable-output function of FIPS 202, so clients compute it with an existing library rather than reading past the end of a Keccak-256 digest. A proof frame or `HASCLAIM` refers to either length of the same output by a zero `msg` of that length. The 40-byte hash targets 160 bits of classical collision resistance. Padding or rehashing a 32-byte digest would preserve every collision in it. The two hashes share a prefix and are not independent. The identifying transaction hash still uses the 32-byte hash, as does the default code for an account whose verifier is `SECP256K1_VERIFIER`.

Computing the signature hash in EVM is complicated and expensive. While using the canonical signature hash is not mandatory, it is strongly recommended. Creating a bespoke signature requires precise commitment to the underlying transaction data. Without this, it's possible that some elements can be manipulated in-the-air while the transaction is pending and have unexpected effects. The canonical signature hash covers the full frame list, with the exception for proof bytes described below.

The proofs of proof frames are elided from the canonical signature hash, which commits to their claims and lengths instead. This is done for two reasons:

1. A signature over `compute_sig_hash(tx)` cannot commit to its own raw bytes.
1. In the future it may be desired to aggregate or otherwise externalize proofs for data and compute efficiency reasons.

Proofs for explicit `msg` values do not induce this circularity, but are elided under the same rule ([Unsigned proof bytes](#unsigned-proof-bytes)).

### Transaction identity

Two transactions that differ only in their choice of same-length proof have the same signature hash. If both are valid, they prove the same claims, execute their other frames identically and cost the same ([Unsigned proof bytes](#unsigned-proof-bytes)).

The [transaction hash](#transaction-hash) is therefore the 32-byte canonical [signature hash](#signature-hash) itself: a wallet knows it before any proof exists, clients and provers hash the elided transaction only once, replacing a proof with one of the same length does not change it, and [aggregation](#aggregation) can strip a proof without leaving a digest behind. Because the transaction hash equals the 32-byte canonical signature hash, signers and protocols must not sign a raw transaction hash without domain separation unless authorizing that transaction. Peers must still request one variant rather than another, since one may carry an invalid proof, so they announce the payload hash ([Networking](#networking)).

### Committing to elided proof lengths

Elided bytes are still paid for by the payer through `frame_data_cost`. If neither their length nor their content were committed, any party relaying the transaction could pad the proof of a contract verifier, which has no protocol-defined length, without changing `compute_sig_hash(tx)`. Every verifier that only reads a fixed-length prefix of its proof would accept the padded transaction, the payer would be charged for the padding, and a builder would collect additional priority fees on it. A frame transaction has no signed transaction-level gas limit to bound this.

The canonical signature hash therefore commits to the length of elided bytes, and the intrinsic cost prices them by length alone. Committing to the length alone is insufficient: if a proof contains bytes its verifier ignores, those bytes can still be rewritten from zero to non-zero to raise `tokens_in`. With both rules, a wallet can compute the exact intrinsic gas before any proof exists. Uniform pricing adds 12 gas per zero byte in the proof. For leanSPHINCS this applies to the 6,772-byte signature, not the 40-byte public key.

Alternatives considered:

- Requiring custom verifiers to reject unused bytes. This leaves the payer's safety to every user-deployed verifier.
- Committing to a hash of the elided bytes. For a proof over the canonical signature hash, this reintroduces the circularity that eliding them avoids. For a proof of an explicit `msg`, the length already fixes the charge, and the bytes need no commitment ([Unsigned proof bytes](#unsigned-proof-bytes)).
- A signed transaction-level gas limit. This bounds the payer's exposure, but bytes can still be padded up to the limit, and a signer of the canonical signature hash would have to choose a loose limit to accommodate proofs added after it signs. Committing to lengths requires each length to be known up front instead, which fixed-length schemes satisfy trivially and variable-length schemes satisfy by padding.

### Unsigned proof bytes

A proof over an explicit `msg`, such as a signature that the transaction relies on during execution rather than for its validation, could be committed to, but the commitment would pin only which valid proof the transaction carries:

- The canonical signature hash covers the claim, so which `key` authorized which `msg` under which verifier cannot change.
- Only the verifier reads the proof, and it can only accept or reject it: it is pure, uses its own access sets, and its frame is charged its full limit ([Pure verification](#pure-verification)). Replacing a valid proof with another valid proof of the same claim and length therefore changes neither what other frames execute nor what the transaction costs.
- Other code that needs a signature's bytes cannot read them from a proof frame, committed or not; it takes them from the `data` of a non-proof frame, which the canonical signature hash covers.

Leaving proof bytes unsigned also keeps signing unordered: a sponsor can sign an explicit message after the sender signs the canonical signature hash. Replacing a proof with one of the same length does not change the [transaction hash](#transaction-hash), but can change the precompiles its contract verifier calls, which the block access list records. A proof over the canonical signature hash, which cannot be committed to, can be replaced the same way ([Proof Malleability](#proof-malleability)).

This departs from transactions today, whose signing hash covers every signature they carry in calldata. Code should rely on the claims a transaction proves, never on which proof it carries.

### Tree hashes

A frame transaction's hashes and trie values are derived from a SHAKE256/320 based [`hash_tree_root`](./eip-8526.md#merkleization), regardless of the encoding. A Merkle proof can then prove a single frame or log against a block's transaction root or receipt root.

### leanSPHINCS signatures

leanSPHINCS gives frame transactions a stateless hash-based signature scheme. Devices sharing a key need no per-signature index, but must coordinate their [signing budgets](#leansphincs-signature-limit). Verification uses only Keccak-256, which clients already implement.

The public key and message each fit directly in the claim. Accepting only 40-byte messages prevents a signature over a padded short message from also proving a different, longer claim.

A full verification makes 900 Keccak-256 calls and takes 920 Keccak-f[1600] permutations: one for the message digest, 190 for FORS, 699 for the three WOTS+C keys and 30 for their authentication paths. Invalid inputs can fail earlier. The proposed native price uses only the marginal `KECCAK256` rate of 6 gas per 32 bytes, not its 30-gas base per call. At 25.5 gas per 136-byte permutation, 23,460 rounds up to 23,500. With warm access the frame needs at least 23,600 execution gas. This is not a native client benchmark.

### Proof frames instead of a signature list

A transaction could carry its signatures in a separate list of `[scheme, signer, msg, signature]` entries, validated before any frame executes. Proof frames provide the same inputs without a second list and also cover bespoke signature schemes and proof systems such as STARKs:

| Signature list                                 | Proof frames                                                 |
|------------------------------------------------|--------------------------------------------------------------|
| `scheme` byte                                  | verifier at `target`: a protocol verifier or any contract    |
| `signer`, defaulting to `tx.sender`            | `key`, 32 to 64 bytes given explicitly                       |
| `msg`, empty for the canonical signature hash  | `msg`, 32 or 40 zero bytes for the corresponding signing hash |
| `signature`, elided when `msg` is empty        | `proof`, always elided                                       |
| validated before any frame executes            | proof frames precede all other frames                        |
| `ARBITRARY` entries, verified by account code   | a contract verifier, run in the pure context                 |
| entry metadata read by entry index             | `HASCLAIM`, tested by verifier, key, and message             |
| default code checks the entry at index 0 or 1  | default code tests for its account's claim                   |

The verifier is named by its address rather than by a scheme number, so supporting a new signature scheme or proof system does not change the transaction format: it is a contract any account can target, or a protocol verifier that a network upgrade adds. Ordering, gas limits, receipts, and the `MAX_FRAMES` bound come from the frame machinery, and verification is metered like any other execution.

A verifier receives the claimed key and checks the proof against it, as a signature verification function receives a public key, and the protocol reads only whether the verifier succeeds. Having each verifier return the key its proof authenticates, for the protocol to compare, would only constrain a verifier already trusted with the rest of the check, and would cost a scheme without key recovery, like leanSPHINCS, a copy of its key in every proof.

Authorization that depends on state follows the same pattern: a proof frame verifies the signature, and `VERIFY` code tests for a claim whose verifier, key, and message match state, such as the keys an account accepts. A contract that signs for an account can do the same, testing its owners' claims with `HASCLAIM` when the account's `VERIFY` code calls it. `HASCLAIM` tests a whole claim rather than reading one by frame index, so every test names its verifier and the message the verifier checked: for a transaction signature, the message field is 32 or 40 zero bytes. `TXPARAM` does not return the signature hash: a test for a claim needs only the zero `msg`, and the 40-byte hash does not fit one stack word. A scheme that needs the hash itself runs as a contract verifier, whose claim carries the resolved hash. Code cannot read a key by index. It tests the keys it stores, or takes a candidate key from the `VERIFY` frame's `data`, which the canonical signature hash covers, and checks that the key is authorized.

Proof frames precede all other frames so that every claim is settled before any code tests for it. A claim that does not hold invalidates the transaction, as a failing `VERIFY` frame does, and because the validation prefix always contains the proof frames, the mempool bounds their work together.

Proof frames could instead appear anywhere, each claim becoming testable once its frame executes. Since verification is pure, a proof's position would only matter if the proof could fail without invalidating the transaction, and such a proof is an ordinary call to a contract verifier, which a `SENDER` or `DEFAULT` frame can already make and which no aggregate can stand in for.

Beyond its verification, a proof frame costs `FRAME_TX_PER_FRAME_COST` plus the verifier's account access. For a protocol verifier the access is warm, for a total of 575 gas. For a contract verifier the access is cold, for a total of 3,475 gas when [EIP-8038](./eip-8038.md) is active. The secp256k1 protocol verifier charges what `ECRECOVER` charges, 200 gas more than the signature list did. A proof frame's encoding adds the 20-byte verifier address and a claim of 66 to 130 bytes, where a signature entry could leave the signer and message empty.

The two lengths distinguish different splits of the same bytes. The copy charge covers at most five words, independent of memory expansion.

### Claim-only protocol verifiers

Protocol verifiers are claim-only addresses rather than precompiles that any contract can call:

1. A post-quantum signature that a contract verifies from its calldata cannot be aggregated. Claim-only, every leanSPHINCS verification goes through a proof frame, which an aggregate can stand in for.
2. Contracts cannot use them as a cheaper route to the computation of `ECRECOVER`, so the pricing of that precompile can change on its own.
3. A protocol verifier added later can add a dependency that the block's aggregate proof must cover. A call from EVM code adds no such dependency, so it could not be checked.

EVM code that needs a signature checked requires a proof frame and tests its claim with `HASCLAIM`.

### Pure verification

Executed as a `STATICCALL`, a verifier could read storage, balances, the block, and the transaction, so a claim could hold in one block and fail in the next, and a single state change could invalidate every pending transaction relying on one verifier. In the pure context, a verifier instead computes a function of its calldata and gas limit using only its own code and the precompiles. Contract code cannot change once deployed ([EIP-6780](./eip-6780.md)), and a delegated account, whose code can, cannot be a verifier, so the function is fixed. A claim can then be checked wherever the verifier's code, the frame, and the proof are available, whether before execution, in a later block, or inside an aggregate proof, with no other context to reconstruct. Policy that does depend on state, such as which keys an account accepts or which root a proof must commit to, belongs to the frame that tests for the claim with `HASCLAIM`.

Among calls, only `STATICCALL` to a precompile remains. `CALL` and `DELEGATECALL` add nothing on a precompile, and `CALLCODE` may send value even in static execution ([EIP-214](./eip-214.md)), so whether it succeeds would reveal whether the verifier's balance covers that value.

The gas limit is the one input besides the verifier calldata that metered execution cannot avoid, and a verifier may observe it, through `GAS` or through a precompile call that runs short of gas. Its result is no less fixed for that, since the limit is part of the signed frame. Calls therefore keep their ordinary semantics, so a failed precompile call returns failure and consumes the gas passed to it whatever the cause, and clients need not agree on why it failed. An aggregate that proves a verifier's execution proves it under the frame's limit.

A proof could still affect the rest of the transaction through the gas its verifier consumes and the accounts it warms. Charging the full execution limit removes the first effect, and the frame's own access sets remove the second.

The cost of this isolation is that a verifier is a single contract that can call only precompiles. It cannot use libraries or other contract verifiers, and it must fit within the contract size limit; a scheme that does not fit belongs in a protocol verifier.

### Aggregation

Other frames can test which claims the transaction proves and read a proof frame's data length, but cannot read its proof. Its verifier is pure, uses its own access sets, and the frame is charged its full limit. A proof can therefore move out of the transaction without changing what was signed or how the transaction executes, as long as its claim is still proved and its length is retained.

[EIP-8288](./eip-8288.md) describes a similar dependency, but its scheme identifier is not a verifier address and its 32-byte fields cannot hold the 40-byte leanSPHINCS key and message. A later EIP could let the protocol strip a proof if the aggregate binds the verifier and the resolved claim, including both length bytes, and the frame's limit covers verification.

Stripping a proof leaves the [transaction hash](#transaction-hash) unchanged, since it is the 32-byte signature hash and commits to the claim and the proof's length but not to its bytes, and no digest of the proof is left behind: the aggregate must prove that a valid proof of the signed length exists for the claim. This EIP does not define a stripped transaction encoding.

A contract verifier's proof cannot leave while validators execute the contract, which reads its proof as calldata. This holds even when the contract calls a precompile to verify the polynomial commitment openings of a STARK: the openings are still the contract's calldata. To omit that whole proof, an aggregate would have to prove its whole verification.

A protocol verifier can split the work instead. The EIP that defines it also defines the dependency its proof frames add, which need not be the claim itself. A verifier for polynomial commitment openings, for example, can run a contract in the pure context on the proof to derive the statement that the aggregate must cover. That part of the proof stays in the transaction, and the openings never enter it.

### Non-EVM verifiers

The pure context is defined by what a verifier computes rather than by the EVM, so a later EIP could let a verifier's code be a program for another instruction set, such as RISC-V, that is cheaper to prove with a STARK. Such code would need a new `0xEF`-prefixed format, which [EIP-3541](./eip-3541.md) keeps from being deployed today, and because a proof frame whose verifier code begins with `0xEF` cannot succeed under this EIP, adding one changes no valid transaction. If those proofs were always aggregated, validating a block would never run the program, and consensus clients would need no second virtual machine.

### `APPROVE` calling convention

Originally `APPROVE` was meant to extend the space of return statuses from 0 and 1 today to 0 to 4. However, this would mean smart accounts deployed today would not be able to modify their contract code to return with a different value at the top level. For this reason, we've chosen behavior above: `APPROVE` terminates the executing frame successfully like `RETURN`, but it actually updates the transaction scoped values `sender_approved` and `payer` during execution. It is still required that only the sender can toggle the `sender_approved` to `true`. Only the frame's target can call `APPROVE` generally, because it can allow the transaction pool and other frames to better reason about `VERIFY` mode frames.

Because `DELEGATECALL` preserves `ADDRESS`, code executed via `DELEGATECALL` from the target may also execute `APPROVE` successfully. Contracts that rely on `APPROVE` should therefore treat delegatecalled libraries as fully trusted.

### Payer in receipt

The payer cannot be determined statically from a frame transaction and is relevant to users. The only way to provide this information safely and efficiently over the JSON-RPC is to record this data in the receipt object.

### No authorization list

The EIP-7702 authorization list heavily relies on ECDSA cryptography to determine the authority of accounts to delegate code. While delegations could be used in other manners later, it does not satisfy the PQ goals of the frame transaction.

### No access list

The access list was introduced to address a particular backwards compatibility issue that was caused by [EIP-2929](./eip-2929.md). The risk-reward of using an access list successfully is high. A single miss, paying to warm a storage slot that does not end up getting used, causes the overall transaction cost to be greater than had it not been included at all.

Future optimizations based on pre-announcing state elements a transaction will touch will be covered by block level access lists.

### Reserved nonce keys

A later fork may let a transaction take its replay protection from one or more keyed nonce sequences of its sender instead of the account nonce ([EIP-8250](./eip-8250.md)). `nonce_keys` would list the selected keys and, for sequential use, `nonce` would give the expected value of every selected sequence, so transactions with disjoint key sets could advance their nonces independently, for example when many users share one sender. Adding the list only at that fork would either change the encoding and canonical signature hash of frame transactions after they are live, or require clients to support two payload layouts, under the same transaction type or separate ones. Reserving it now, required to be empty, avoids both: a transaction valid under this EIP keeps the same encoding and signature hash when keys are allowed. The empty list itself encodes as the single byte `0xc0`.

### Atomic batching

Atomic batching allows multiple frames to be grouped into a single all-or-nothing unit. This is useful when a sequence of calls is only meaningful if all succeed together, such as an approval followed by a swap, or a series of interdependent state changes. Without this feature, a revert in one frame would leave the preceding frames' state changes applied, potentially leaving the account in an undesirable intermediate state.

Using a flag to indicate atomic batches saves us from having to introduce a new mode. Batches are identified purely by consecutive frames with the flag set, terminated by a frame without it. This design enables consecutive atomic batches since the batch boundary is clearly indicated by the frame without the flag.

Approval scope flags are disallowed on the frames of an atomic batch, including its terminating frame. Since `APPROVE` requires its scope to be present in `frame.flags`, this restriction is statically checkable, and it keeps the approval context constant across a batch. Unrolling a failed batch therefore never rolls back the sender nonce increment or the `max_cost` collection, a batch failure cannot retroactively withdraw an execution approval that later `SENDER` frames rely on, and whether the transaction sets `payer` never depends on a batch outcome. Approval can always be placed in a frame preceding the batch instead.

### Keeping `tx.sender` after `SELFDESTRUCT`

A frame transaction can deploy its own sender. If the sender executes `SELFDESTRUCT` in the same transaction, [EIP-6780](./eip-6780.md) and [EIP-8246](./eip-8246.md) reset its nonce to 0 and clear its code and storage at the end of the transaction. This erases the nonce increment made when payment was approved. A transaction with `tx.nonce == 0` could then pass the nonce check again and charge the payer more than once. Keeping `tx.sender` prevents this.

The rule covers one account per transaction. Contracts that create and destroy other accounts in one transaction work the same way as in every other transaction type. As a result, the sender's code and storage persist, and no later creation can target its address.

### Per-frame cost

Each frame incurs a fixed CALL execution-context overhead (100) plus `G_log` (375) for the receipt sub-entry it produces, giving `FRAME_TX_PER_FRAME_COST = 475`. The execution-context component covers context setup, mode dispatch, and the two-pool gas accounting at the frame boundary, analogous to the fixed overhead of a CALL. The `G_log` component covers the `[status, gas_used, logs]` receipt sub-entry that each frame adds to the transaction receipt, which must be serialized, hashed into the receipt trie, and proven by ZK-EVM implementations. Cold/warm access costs for the frame's target account are charged within the frame's own `limits.execution` through the normal EVM warm/cold accounting, not through the per-frame cost.

### Frame entry access charge

The target's warm/cold access is charged at frame entry, before the balance check and before dispatch, because resolving the target's code — the read the charge prices — is what dispatch is. Charging at entry makes the cost uniform across dispatch outcomes: a frame pays the same access whether its target carries contract code, an [EIP-7702](./eip-7702.md) delegation, or no code at all. This follows the same principle as the expiry verifier frame, which consumes gas according to normal EVM execution rules even when clients evaluate it directly: protocol-defined evaluation is an optimization, never a pricing change. It also keeps sponsorship neutral: a code-less payer approving through the default code and a contract payer approving through its own code price identically, and the payer needs no separate warming rule, since the payer is always the executing frame's target. The intrinsic cost covers the sender's account write, as for other transaction types; the payer's first account touch is this charge.

### Per-frame value

A design goal of the frame transaction is to provide a good experience out-of-the-box for users and to reduce the threat surface of smart contract wallets. Like batching, sending native value is a part of achieving that.

Restricting non-zero `value` to `SENDER` frames keeps `VERIFY` and `DEFAULT` frames side-effect-free with respect to ETH transfer semantics, preserves the intended `STATICCALL`-like behavior of `VERIFY`, and avoids requiring the protocol-defined `ENTRY_POINT` caller to fund top-level ETH transfers.

### Two-dimensional gas budgets

[EIP-8037](./eip-8037.md) meters execution gas and state gas separately, but its transactions carry a single gas field. The split must therefore be derived at runtime. `gas_left` is capped at the [EIP-7825](./eip-7825.md) limit and the excess becomes a reservoir spendable only on state gas. Under this model the sender cannot bound either dimension individually, the split does not exist below the cap, and a block builder must reserve the transaction's full gas in both dimensions since either could consume it.

The frame transaction is a new envelope, so the split is explicitly declared. Each frame's `limits` list carries a `state` budget next to its `execution` budget, and the two pools never mix. This avoids the reservoir accounting entirely, keeps the EIP-7825 check static, lets the mempool bound the validation prefix per dimension without simulation, and makes block reservations exact. A deploy frame that needs tens of millions of state gas for a code deposit just declares it.

Budgets are per-frame rather than per-transaction for the same reason unused gas does not roll over between frames. Frames belong to mutually distrusting parties. With a shared pool, a user operation could drain the state gas a paymaster's `post_op` frame depends on. [ERC-4337](./eip-4337.md) works around this by reserving `postOp` gas in the `EntryPoint`; here the reservation is part of the transaction. Since `GAS` never reports state gas, `FRAMEPARAM` and `TXPARAM` expose state budgets and usage directly, allowing a paymaster to check budgets before approving payment and attribute usage afterwards.

### Calldata floor and payment

The EIP-7976 calldata floor participates in block accounting per dimension, exactly as under EIP-8037: the floor is compared against the transaction's execution component alone, because calldata is an execution-dimension resource and the bytes-per-block bound must be a property of that dimension's counter. Comparing against the transaction total would let state-gas padding carry calldata into the execution dimension below the floor rate.

The payment rule departs from EIP-8037. EIP-8037 retrofits two-dimensional accounting onto existing transaction types and therefore keeps EIP-7976's transaction-total floor, accepting that a transaction's block-accounted dimensions can sum to more than it pays; state gas may absorb into floor headroom just as execution gas does today. The frame transaction is a new envelope with no such compatibility constraint, so it defines `gas_used = tx_execution_gas + tx_state_gas`. The payer buys exactly the capacity the transaction denies other transactions in each dimension, state growth never rides free under the data floor, and receipt `cumulative_gas_used` deltas reconcile with block accounting. The stricter rule costs only transactions that are simultaneously floor-bound and state-growing, which pay `calldata_floor_gas + tx_state_gas` where an EIP-8037 transaction with the identical workload pays its transaction-total floor.

### Aggregate fee budget

A frame transaction consumes up to three priced resources: execution gas and state gas, which share the EIP-1559 base fee, and blob gas, priced by the EIP-4844 blob base fee. The fee fields could cap each price separately, as `max_fee_per_gas` and `max_fee_per_blob_gas` do for EIP-4844 transactions. However, under per-resource caps, a transaction becomes ineligible as soon as any one base fee rises above its cap, even when the total it offers still covers the total the protocol requires. Users must then buffer every cap against that resource's own volatility, overstating what they are actually willing to pay. A single `max_fee` budget, denominated in wei, avoids this. The headroom in one resource absorbs a base-fee rise in another, and one buffer covers the aggregate volatility. It also matches how users and paymasters reason about cost, as one amount of ETH, and extends to further resource dimensions without adding fee fields.

The budget changes only how fees are capped, not how resources are priced or accounted. Base fees, the EIP-7976 calldata floor, and EIP-8037 block accounting apply unchanged, and `required_max_fee` is the transaction's worst-case base-fee charge at the including block.

The amount collected on approval, `max_cost`, is that worst case plus the largest tip the budget allows, rather than the full `max_fee`. A payer therefore never locks more ETH than the transaction can be charged in that block. Because `max_cost` depends on the base fees of the including block, the public mempool checks the sender's balance against `max_fee`, its upper bound across blocks.

The tip remains `max_priority_fee_per_gas`, so it scales with the gas actually used. With no per-gas fee cap, the tip cannot be limited to `max_fee_per_gas - base_fee_per_gas` per gas as under EIP-1559. It is bounded instead by `max_priority_fee_per_gas * gas_used` and by what remains of the budget after base fees. A transaction that uses less than `max_gas` can therefore pay its full requested tip where an EIP-1559 transaction with equivalent limits would have its tip reduced by a rising base fee, since the unused gas headroom backs the tip. The tip per gas never exceeds what the user specified, and the total payment remains capped by `max_fee`.

### Floor over frames

The number of frames is chosen by the sender, and so are each frame's `target`, `limits` and `value`, so the floor must cover every field of a frame, not only its `data`. A `SENDER` frame with empty `data`, `tx.sender` as target and a 32-byte `value` encodes to 62 bytes. It owes no `TX_VALUE_COST`, and with a zero execution limit it halts at its entry access charge, so it costs `FRAME_TX_PER_FRAME_COST` alone, under 8 gas per byte. Non-zero `limits` add a few bytes more at no cost, since unused budgets are refunded. Pricing only `data` at the floor would let a transaction filled with such frames up to `MAX_FRAMES` reach about 11 gas per byte with `FRAME_TX_INTRINSIC_COST` and the proof and `VERIFY` frames that approve it included, roughly six times the bytes the [EIP-7976](./eip-7976.md) floor is meant to allow. Charging every frame for its `data` and for the sizes of its other fields' types at `FLOOR_GAS_PER_BYTE`, the rate [EIP-7981](./eip-7981.md) applies to access-list addresses and storage keys, keeps the bytes-per-block bound independent of how a transaction splits its bytes between `data` and the other frame fields. A type's size is the most that a field can hold, so the count does not depend on how a transaction is encoded, and a frame of small numbers pays for more bytes than its RLP has. The bytes outside the frames, which are the outer fields and the list headers, stay below 150 for a transaction without blobs, comparable to the 140 that `FRAME_TX_INTRINSIC_COST` pays for at that rate. Blob versioned hashes are not counted, as for the blob transactions of [EIP-4844](./eip-4844.md). They add at most 199 bytes under the limit of 6 blobs per transaction of [EIP-7594](./eip-7594.md), and pricing them is left to [EIP-8131](./eip-8131.md), for all transaction types alike.

The proof of a protocol verifier is priced at `PROOF_FLOOR_GAS_PER_BYTE` instead. The rate of `FLOOR_GAS_PER_BYTE` bounds the bytes of a block and also keeps arbitrary data out of calldata. Only the first purpose applies to such a proof: the verifier accepts one length and rejects every proof that is not a valid signature, so the bytes cannot be padded or chosen freely, and an invalid one makes the transaction invalid. Every other byte of the frame, the claim included, and every proof of a contract verifier, which may accept any input, stay at `FLOOR_GAS_PER_BYTE`. At that rate the floor of a simple leanSPHINCS transfer would be about 460,000 gas, nearly three times its standard cost; at `PROOF_FLOOR_GAS_PER_BYTE` it is about 350,000. The lower rate raises the largest possible block by about 3%.

`FRAME_TX_PER_FRAME_COST` and `TX_VALUE_COST` are not part of the floor. They price work, not bytes, as the per-authorization charges that [EIP-2780](./eip-2780.md) keeps out of the floor's base do.

### Cross-frame state-gas refills

EIP-8037's refill conditions are transaction-scoped and so a slot's *original value* is its value at transaction start. A refill can cross a frame boundary only when `SSTORE` clears a slot created by an earlier frame. Account creation and code-deposit charges have no cross-frame refill. Per EIP-8037, the creation charge a `CALL`, `CREATE`, or `CREATE2` takes is refilled to the creating frame when that opcode does not succeed; otherwise it is returned only by rolling back an enclosing call, frame, or atomic batch ([Gas Accounting](#gas-accounting)). Which creations survive a failure is a matter of frame structure: unrolling an atomic batch rolls back every frame in it, so a creation that must outlive a failed batch belongs in a frame outside that batch.

Crediting a cross-frame refill to the executing frame would hand it budget it never declared. Dropping the refill would overcharge common patterns like approve-and-swap and cause `block_state_gas_used` to overstate real state growth, which the `CPSB` derivation depends on. Reducing the owning frame's `gas_used.state` avoids both. The payer is made whole at settlement, receipts sum to the transaction's net state gas, and no frame gains spendable budget. Since receipt mutations are journaled with the state changes that cause them, atomic-batch unrolls reverse them automatically.

### Intrinsic cost decomposition

`FRAME_TX_INTRINSIC_COST` is [EIP-2780](./eip-2780.md)'s `TX_BASE_COST` (`12,000`) minus the `3,000` gas allocated for one ECDSA recovery, leaving `9,000` gas for the sender's account access and write and inclusion of the transaction's bytes in a block. Frame transactions verify signatures later inside frames and charge for recovery there, so the `3,000` gas recovery charge is postponed until verification actually happens. Like EIP-2780 and [EIP-8038](./eip-8038.md), these values are provisional benchmark targets.

Value-bearing frames are charged `TX_VALUE_COST` for the recipient balance write and transfer log, as EIP-2780 charges top-level transfers. The charge is static because `value` and `target` are transaction fields. Frame targets do not pay EIP-2780's unconditional cold-rate recipient touch. Frames behave like internal calls, which stay on the [EIP-2929](./eip-2929.md) warm/cold model, and a transaction repeatedly targeting the same account would otherwise overpay.

EIP-2780's split between intrinsic and runtime gas carries over. Intrinsic gas is state-independent and decides validity. Every state-dependent charge, including frame-entry account creation and sender creation by `APPROVE`, is metered inside a frame's `limits.state`. Exhausting it halts the current call frame. After approval the transaction is still included and pays for the gas consumed, while a failed `VERIFY` frame invalidates the transaction as usual.

### Transaction gas caps

[EIP-7825](./eip-7825.md) caps the transaction's full execution budget: `frame_tx_intrinsic_gas` plus the sum of all `limits.execution` values must not exceed `TX_MAX_GAS_LIMIT`, and the calldata floor is checked against the same cap. State gas is excluded from this cap, while the transaction's total gas limit `max_gas` must not exceed `TX_MAX_TOTAL_GAS_LIMIT`, matching [EIP-8037](./eip-8037.md).

### Public Key Aliases

Future signature schemes with large public keys may benefit from a state-backed alias mechanism. Such an alias could be a 20-byte address that identifies a public key stored in state, allowing transactions to reference the address instead of carrying the full public key each time.

A future extension could represent the alias account as non-executable code containing a canonical public key object, for example:

```text
0xef02 || version || key_type || pubkey_len || pubkey
```

where `key_type` defines the cryptosystem, public key encoding, valid lengths, and validation rules for `pubkey`.

That extension could also define a `PUBLISHPK` instruction to validate a public key, wrap it in the canonical alias-code format, derive the alias address, and install the alias code.

### `ECRECOVER` from claims

Contracts that authenticate users only through `ECRECOVER` (`0x01`) could accept post-quantum signatures without being redeployed. `ECRECOVER` rejects a zero `r` today, so a later EIP could give such a signature, with `v` of 27 or 28 and a frame index in `s`, a meaning: if that frame is a proof frame whose explicit `msg` equals the hash being checked, return the signer of its claim. That signer would be the key itself for `SECP256K1_VERIFIER` and `P256_VERIFIER`, whose keys are addresses, and otherwise an address derived from both the verifier and the key, so that a contract verifier cannot claim someone else's address. For a post-quantum key, that address would be the key's [public key alias](#public-key-aliases), the account the key controls. Such a signature holds only within the transaction that carries its claim, and `ECRECOVER` would keep its current behavior in the pure context, so verifiers stay pure. Because the claim's `msg` is explicit, an aggregate could also stand in for its proof.

### Externally Owned Account (EOA) support

While we expect EOA users to migrate to smart accounts eventually, we recognize that most Ethereum users today are using EOAs, so we want to improve UX for them where we can.

Thanks to the default code, EOAs today can use frame transactions to reap many benefits of account abstraction, including sending sponsored transactions, paying gas in [ERC-20](./eip-20.md) tokens, batch transactions, and more.

### Set-delegate in the default code

Under [EIP-7851](./eip-7851.md), an account turns ECDSA off by running `SETSELFDELEGATE` from delegated code: its key can then no longer send transactions of other types or sign [EIP-7702](./eip-7702.md) authorizations. Claims at `SECP256K1_VERIFIER` are not affected ([Accounts After Set-delegate](#accounts-after-set-delegate)). An account without code has no delegation to run it from, and a frame transaction carries no authorization list to set one. The set-delegate operation closes this gap: the default code writes the ECDSA-disabled delegation for the sender. It is specified here and not as a case of `SETSELFDELEGATE`, since an account on the default code executes no instruction. The account's [key](#account-key) authorizes it: the operation requires a claim of that key over the transaction's signature hash, which covers all frames. For an account without code this is a secp256k1 claim of its address.

The operation tests this claim itself and does not infer it from the sender's approval. The two need not coincide: an account can approve through its wallet, move to the default code with `SETSELFDELEGATE` in one frame, and reach the operation in a later frame of the same transaction.

The operation makes the writes that no contract code can make: the first delegation of an existing account without code, and the move of an account on the default code to a wallet. Nothing else about delegated accounts changes, and a later change of the delegate is up to the wallet, through `SETSELFDELEGATE`.

The operation does not require that the wallet is set up, as a `SETSELFDELEGATE` that a wallet executes does not. The sender should set `ATOMIC_BATCH_FLAG` on the frame and follow it with a call to the account. That call already runs the wallet, which can test a proof of its new key with `HASCLAIM` and store the key. If the call fails, the write is reverted with the batch and the account stays as it was.

The operation accepts every non-zero `delegate`, as `SETSELFDELEGATE` and an EIP-7702 authorization do, so that an account on the default code can do what a delegated account can. The one exception is `DEFAULT_ACCOUNT`, which is left to the [set-key operation](#set-key-operation), since that writes it together with a key. A following call does not show that `delegate` holds code, since a call to an account without code succeeds. The software that builds the transaction has to check it.

The operation charges `SETSELFDELEGATE_WRITE_GAS`, which `SETSELFDELEGATE` charges for the same write, so that a repricing covers both. It does not charge that instruction's access cost, since the frame's entry charge already covers the access of `tx.sender`. For an account without code the indicator is new state, so the operation also charges the state gas that an EIP-7702 authorization pays when it first sets one. An account delegated to the default code replaces an indicator it already holds, which creates no state.

`frame.data` is not ABI-encoded, like the data of an [expiry verifier frame](#expiry-verifier-frame). Default-code operations use compact 1-byte, 0-indexed selectors (`SET_DELEGATE_SELECTOR`, `SET_KEY_SELECTOR`, and `VOUCH_SELECTOR`) rather than 4-byte ABI selectors, since their payloads are protocol-defined rather than ABI-encoded. `SET_DELEGATE_SELECTOR` (`0x00`) keeps the operation apart from a call of the account to itself with other data, which succeeds as a call to empty code unless it is a [set-key](#set-key-operation) or [vouch](#vouch-operation) operation.

### Delegating to the default code

An account without code runs the default code, but its ECDSA key keeps every power it has today: it sends transactions of other types, signs [EIP-7702](./eip-7702.md) authorizations, and is what `ecRecover` returns for its signatures. The key is off only once the account holds an ECDSA-disabled delegation, and so far such a delegation had to name a wallet. Delegating to the default code lets an account turn its ECDSA key off and stay where it is. No wallet has to be chosen, deployed or audited, and the account still sends batches, can be sponsored, and can move to a wallet later with the [set-delegate operation](#set-delegate-operation).

The default code is specified here and evaluated natively, and `DEFAULT_ACCOUNT` holds no code. Deployed code would need an install step at the fork and EVM execution for the simplest transaction, and one part of it could not be code at all: an account without code cannot run the instruction that sets its own. The delegation reuses the indicator of EIP-7702 and [EIP-7851](./eip-7851.md), so a keyed account is not a new kind of account. Calls resolve it on the path that clients have, and contracts and tools see an ECDSA-disabled delegation, the existing sign that an address has turned its ECDSA key off. With [EIP-8151](./eip-8151.md) active, `ecRecover` returns nothing for it. A frame pays nothing for the delegate, as a client loads nothing from `DEFAULT_ACCOUNT`: the indicator alone selects the default code.

A keyed account is authenticated by whatever a proof frame can prove. Its storage names the verifier, so the default code holds no list of schemes: a verifier that a later EIP adds, or a contract verifier, works without a change here. The key is stored in full next to it and not as a hash. The `VERIFY` frame of a keyed account then carries no data, like that of an account without code, and a wallet that is handed the account can read which scheme and which key control it. `KEY_SLOT` is the [ERC-7201](./eip-7201.md) location of the namespace `eip8141.key`, so the words that follow it are free and no contract's storage layout reaches them by accident.

The set-key operation requires a claim under the new key as well as under the current one. No transaction can prove a key that cannot sign, a verifier that does not exist, or a key with a mistyped byte: either its proof frame fails and the transaction is invalid, or the claim is missing and the operation reverts. With a sound verifier, none of them can lock the account. The operation writes the key and the indicator together, so it never leaves an account keyed with a key the account has not proven, and the set-delegate operation rejects `DEFAULT_ACCOUNT` for the same reason.

Only the ECDSA-disabled delegation `0xef0101 || DEFAULT_ACCOUNT` executes the default code and reads the key from storage. An account without code is authenticated by its ECDSA key alone, whatever an earlier delegate left in its storage, so clearing a delegation still returns an account to its ECDSA key and to nothing else. An EIP-7702 delegation `0xef0100 || DEFAULT_ACCOUNT` is not given default-code semantics: it executes the empty code at `DEFAULT_ACCOUNT` like a delegation to any other empty address, avoiding a hybrid state with delegation code still authenticated by ECDSA.

`frame.data` of the set-key operation is not ABI-encoded, like that of the set-delegate operation. `SET_KEY_SELECTOR` (`0x01`) is followed by the verifier's 20 bytes, and the key is what remains.

The [vouch operation](#vouch-operation) exposes [EIP-8565](./eip-8565.md)'s `VOUCH` storage to accounts on the default code without requiring them to delegate to a wallet. `VOUCH_SELECTOR` (`0x02`) is followed by the 32-byte `key` (`keccak256(hash || v || r || s)`) and 32-byte `value`. Taking both `key` and `value` mirrors the `VOUCH` instruction directly so a later `SENDER` frame can clear a vouch with a zero `value`, and taking the pre-hashed `key` avoids passing the full 128-byte `ecRecover` input in `frame.data`. Like the set-delegate and set-key operations, it checks the account's key itself rather than relying on sender approval alone.

A new account can also be born directly as a keyed account with no ECDSA key, deriving its address offline from its public key much like an EOA derives `keccak256(pubkey)[12:]`. Given a `(verifier, key)` pair, a wallet packs `verifier || len(key) || key` into two or three 32-byte words (in the [account key](#account-key) layout) and constructs minimal deterministic `initcode` that writes those words with `SSTORE` at `KEY_SLOT` (and `KEY_SLOT + 1`, plus `KEY_SLOT + 2` if `len(key) > 43`) and then executes `SETSELFDELEGATE(DEFAULT_ACCOUNT)` ([EIP-7851](./eip-7851.md)). Using the [EIP-7997](./eip-7997.md) deterministic `CREATE2` factory (`0x4e59b44847b379578588920cA78FbF26c0B4956C`) and a fixed 32-byte `salt` (such as `bytes32(0)`), the account's counterfactual address is:

```python
address = keccak256(b"\xff" + EIP7997_FACTORY + salt + keccak256(initcode))[12:]
```

Because `initcode` embeds `verifier` and `key` directly, the address is deterministic across chains, commits cryptographically to the key (so deployment cannot be frontrun with a different key or code), and can receive funds before deployment with no ECDSA public key ever generated or revealed. Its first frame transaction pairs a `PROOF` frame for `key`, a `DEFAULT` deploy frame calling the EIP-7997 factory with `salt || initcode` (which writes the key slots and deposits `0xef0101 || DEFAULT_ACCOUNT`), and a `VERIFY` frame targeting `tx.sender`, which immediately authenticates against the newly stored key through the default code. If the account pays for it, this first transaction is eligible for the public mempool like later ones ([Public mempool scope](#public-mempool-scope)).

The default code answers frames only. A message call to an account that is delegated to it executes empty code, so the account implements no interface that contracts call, such as [ERC-1271](./eip-1271.md) or the receiver hooks of [ERC-721](./eip-721.md) and [ERC-1155](./eip-1155.md) ([Backwards Compatibility](#backwards-compatibility)).

### Public mempool scope

A shared payer can invalidate many senders' transactions by spending its balance. Requiring the sender to pay and admitting only one transaction per sender makes a single balance check sufficient. Restricting proofs to protocol verifiers lets nodes check them before reading any account state. A proof alone does not authorize a transaction: the sender's account decides which claims to accept.

The sender can read its own keys and use stateless precompiles without relying on another account's storage. The public mempool excludes separate payment approvals and wallets that need to call another contract during validation, including proxies that use `DELEGATECALL`. These restrictions do not apply to calls in the execution body.

Deployment during validation is admitted in one case, in which the sender creates its own account and pays for it. An account that never had an ECDSA key can receive funds at its address before it exists, but it can only act once its code is there. Without the deploy frame, its owner needs someone else to deploy it or a private route to a builder.

The case is narrow so that it adds no shared dependency. The factory is fixed and keeps no state, and the node derives the created address from the frame, so it knows that the frame creates the sender before it reads any state. The initcode follows the rules of the `VERIFY` frame, so its result does not depend on state that others can change. The deployment counts toward the same gas limits. A keyed account with a leanSPHINCS key needs about 64,000 of the 100,000 execution gas and 231,030 of the 500,000 state gas for the whole prefix. The state limit also keeps larger contracts out: a wallet should delegate to code that is already deployed.

Someone else can create the account first, which invalidates the pending transaction. This costs them a deployment for each transaction, and the owner then sends the transaction again without the deploy frame ([Deploy Frame Front-Running](#deploy-frame-front-running)).

### Examples

#### Example 1: Simple Transaction

| Frame | Mode   | Caller      | Flags                         | Target             | Value | Data             |
| ----- | ------ | ----------- | ----------------------------- | ------------------ | ----- | ---------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | SECP256K1_VERIFIER | 0     | Sender signature |
| 1     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Sender             | 0     | Empty            |
| 2     | SENDER | Sender      | APPROVE_NONE                  | Target             | 0     | Call data        |

Frame 0 proves the sender's signature over the canonical signature hash, with the sender's address as `key` and a zero `msg`. Frame 1 checks that claim and calls `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)` to approve both payment and execution. Frame 2 executes and exits normally via `RETURN`.

The public mempool verifies the proof in frame 0 and checks the sender's approval in frame 1 without running frame 2. To set a deadline, the sender can insert an expiry verifier frame between frames 0 and 1 before signing.

#### Example 1a: Simple ETH transfer

| Frame | Mode   | Caller      | Flags                         | Target             | Value  | Data             |
| ----- | ------ | ----------- | ----------------------------- | ------------------ | ------ | ---------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | SECP256K1_VERIFIER | 0      | Sender signature |
| 1     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Sender             | 0      | Empty            |
| 2     | SENDER | Sender      | APPROVE_NONE                  | Destination        | Amount | Empty            |

A simple transfer is performed by setting the `SENDER` frame target to the destination account and the frame `value` to the transfer amount. Validation and execution need separate frames for mempool compatibility, since the validation phase of the transaction has to be static.

#### Example 1b: Simple account deployment

| Frame | Mode    | Caller      | Flags                         | Target        | Value  | Data           |
| ----- | ------- | ----------- | ----------------------------- | ------------- | ------ | -------------- |
| 0     | PROOF   | ENTRY_POINT | APPROVE_NONE                  | Verifier      | 0      | Sender proof   |
| 1     | DEFAULT | ENTRY_POINT | APPROVE_NONE                  | Factory       | 0      | Salt, Initcode |
| 2     | VERIFY  | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Sender        | 0      | Empty          |
| 3     | SENDER  | Sender      | APPROVE_NONE                  | Destination   | Amount | Empty          |

This example deploys a smart account at the `sender` address before verification. It is eligible for the public mempool if frame 1 is a deploy frame as defined in the [Structural Rules](#structural-rules) and the verifier is a protocol verifier. The proof frame executes before the deployment, so its verifier is a protocol verifier or another existing contract, not the new account.

The deploy frame calls the [EIP-7997](./eip-7997.md) deterministic factory predeploy. The factory determines the address in a deterministic way from the salt and initcode. However, since the transaction sender is not authenticated at this point, the user must choose an initcode which is safe to deploy by anyone.

#### Example 1c: Moving an account without code to a wallet

| Frame | Mode   | Caller      | Flags                         | Target               | Value | Data                            |
| ----- | ------ | ----------- | ----------------------------- | -------------------- | ----- | ------------------------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | SECP256K1_VERIFIER   | 0     | Sender signature                |
| 1     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | LEANSPHINCS_VERIFIER | 0     | New public key, msg, signature  |
| 2     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Sender               | 0     | Empty                           |
| 3     | SENDER | Sender      | ATOMIC_BATCH_FLAG             | Sender               | 0     | SET_DELEGATE_SELECTOR, delegate |
| 4     | SENDER | Sender      | APPROVE_NONE                  | Sender               | 0     | Call that sets up the wallet    |

An account without code moves to a wallet and turns ECDSA off with the [set-delegate operation](#set-delegate-operation). Frame 2 runs the default code, which approves on the claim of frame 0. Frame 3 delegates the account to the wallet at `delegate`. Frame 4 already runs the wallet: it tests the claim of frame 1 with `HASCLAIM` and stores the new key. Frames 3 and 4 form an atomic batch: if frame 4 fails, the delegation of frame 3 is undone. Later transactions carry only a proof of the new key.

#### Example 1d: Moving an account without code to a post-quantum key

| Frame | Mode   | Caller      | Flags                         | Target               | Value | Data                                            |
| ----- | ------ | ----------- | ----------------------------- | -------------------- | ----- | ----------------------------------------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | SECP256K1_VERIFIER   | 0     | Sender signature                                |
| 1     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | LEANSPHINCS_VERIFIER | 0     | New public key, msg, signature                  |
| 2     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Sender               | 0     | Empty                                           |
| 3     | SENDER | Sender      | APPROVE_NONE                  | Sender               | 0     | SET_KEY_SELECTOR, LEANSPHINCS_VERIFIER, new key |

An account without code turns ECDSA off and stays on the default code with the [set-key operation](#set-key-operation). Frame 2 approves on the claim of frame 0, the last one that the account's ECDSA key makes for it. Frame 3 tests the claims of frames 0 and 1, writes `0xef0101 || DEFAULT_ACCOUNT`, and stores the verifier and the key of frame 1. Later transactions need only a proof of the stored key, and no wallet is involved. The same four frames, with a proof of the current key in frame 0, replace the key.

#### Example 2: Atomic Approve + Swap

| Frame | Mode   | Caller      | Flags                         | Target             | Value | Data                 |
| ----- | ------ | ----------- | ----------------------------- | ------------------ | ----- | -------------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | SECP256K1_VERIFIER | 0     | Sender signature     |
| 1     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Sender             | 0     | Empty                |
| 2     | SENDER | Sender      | ATOMIC_BATCH_FLAG             | ERC-20             | 0     | approve(DEX, amount) |
| 3     | SENDER | Sender      | APPROVE_NONE                  | DEX                | 0     | swap(...)            |

Frame 1 checks the claim of frame 0 and calls `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)`. Frames 2 and 3 form an atomic batch: if the swap in frame 3 reverts, the ERC-20 approval from frame 2 is also reverted, preventing the account from being left with a dangling approval.

#### Example 3: Sponsored Transaction (Fee Payment in ERC-20)

| Frame | Mode    | Caller      | Flags              | Target             | Value | Data                   |
| ----- | ------- | ----------- | ------------------ | ------------------ | ----- | ---------------------- |
| 0     | PROOF   | ENTRY_POINT | APPROVE_NONE       | SECP256K1_VERIFIER | 0     | Sender signature       |
| 1     | VERIFY  | ENTRY_POINT | APPROVE_EXECUTION  | Sender             | 0     | Empty                  |
| 2     | VERIFY  | ENTRY_POINT | APPROVE_PAYMENT    | Sponsor            | 0     | Sponsor data           |
| 3     | SENDER  | Sender      | APPROVE_NONE       | ERC-20             | 0     | transfer(Sponsor,fees) |
| 4     | SENDER  | Sender      | APPROVE_NONE       | Target addr        | 0     | Call data              |
| 5     | DEFAULT | ENTRY_POINT | APPROVE_NONE       | Sponsor            | 0     | Post op call           |

- Frame 0: Proves the sender's signature over the canonical signature hash.
- Frame 1: Checks the claim of frame 0 and calls `APPROVE(APPROVE_EXECUTION)` to authorize execution from sender.
- Frame 2: Checks claims with `HASCLAIM` if needed, and checks that the next frame is an ERC-20 send of the right size to the sponsor. Calls `APPROVE(APPROVE_PAYMENT)` to authorize payment.
- Frame 3: Sends tokens to sponsor.
- Frame 4: User's intended call.
- Frame 5 (optional): Check unpaid gas, refund tokens, possibly convert tokens to ETH on an AMM.

This transaction is not eligible for the public mempool because the sponsor, not the sender, approves payment.

#### Example 4: Post-Quantum Account with an Application Proof

| Frame | Mode   | Caller      | Flags                         | Target               | Value | Data                       |
| ----- | ------ | ----------- | ----------------------------- | -------------------- | ----- | -------------------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | LEANSPHINCS_VERIFIER | 0     | Public key, msg, signature |
| 1     | PROOF  | ENTRY_POINT | APPROVE_NONE                  | STARK verifier       | 0     | Program, input hash, STARK |
| 2     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Sender               | 0     | Empty                      |
| 3     | SENDER | Sender      | APPROVE_NONE                  | Application          | 0     | Call data                  |

Frame 0 carries the account's 40-byte leanSPHINCS public key and 40 zero bytes for `msg`. Frame 1 proves an application claim with a STARK: its `key` identifies the proven program and its `msg` commits to the public inputs. The signature of frame 0 covers this claim, though not the STARK itself. Frame 2 checks the stored key with the same 40 zero bytes. `HASCLAIM` resolves them to the 40-byte [signature hash](#signature-hash):

```text
memory[0:82] = 0x2828 || stored_key || bytes(40)
require(HASCLAIM(LEANSPHINCS_VERIFIER, 0, 82))
APPROVE(APPROVE_EXECUTION_AND_PAYMENT)
```

Frame 3 calls the application, which checks the claim of frame 1 without ever seeing the STARK:

```text
memory[0:66] = 0x2020 || PROGRAM || keccak256(public_inputs)
require(HASCLAIM(TRUSTED_STARK_VERIFIER, 0, 66))
```

This transaction is not eligible for the public mempool because frame 1 uses a contract verifier. Every validator executes that contract, so the STARK stays in the transaction; it could leave only if a protocol verifier whose claims an aggregate proof covers replaced the contract, as described in [Aggregation](#aggregation).

### Data Efficiency

**Basic transaction sending ETH from a smart account:**

| Field                             | Bytes |
| --------------------------------- | ----- |
| Tx wrapper                        | 1     |
| Chain ID                          | 1     |
| Nonce keys (empty)                | 1     |
| Nonce                             | 2     |
| Sender                            | 20    |
| Max priority fee                  | 5     |
| Max fee                           | 7     |
| Blob versioned hashes (empty)     | 1     |
| Nonempty list prefixes            | 13    |
| Nonempty string prefixes          | 13    |
| Proof frame: mode                 | 1     |
| Proof frame: flags                | 1     |
| Proof frame: target               | 20    |
| Proof frame: execution gas        | 2     |
| Proof frame: state gas            | 1     |
| Proof frame: value                | 1     |
| Proof frame: data                 | 131   |
| Sender validation frame: mode     | 1     |
| Sender validation frame: flags    | 1     |
| Sender validation frame: target   | 20    |
| Sender validation frame: execution gas      | 2     |
| Sender validation frame: state gas | 1    |
| Sender validation frame: value    | 1     |
| Sender validation frame: data     | 1     |
| Execution frame: mode             | 1     |
| Execution frame: flags            | 1     |
| Execution frame: target           | 20    |
| Execution frame: execution gas              | 2     |
| Execution frame: state gas        | 1     |
| Execution frame: value            | 5     |
| Execution frame: data             | 1     |
| **Total**                         | 279   |

The wrapper is the transaction type byte. Field sizes exclude the RLP prefixes listed separately. Empty strings and lists each count as one byte. This example uses chain ID 1, nonce 256, `max_fee` of `10**16` wei, a tip of 5 gwei per gas and a transfer of `10**12` wei to an existing account without code. Execution gas limits are 3,100, 50,000 and 10,000 respectively. All state gas limits are zero. The proof frame carries `0x2020 || leftpad32(sender) || bytes(32)` followed by a 65-byte signature.

Creating an account instead requires 183,600 state gas. This adds three bytes to the execution frame, for a total of 282 bytes.

Compared with an EIP-1559 transaction, the extra overhead is mainly the need to specify the sender, the proof frame's verifier and claim, and the per-frame wrappers explicitly.

**Adding a deployment frame:**

The three encoded frames above occupy 164, 31 and 36 bytes. A `DEFAULT` frame with zero flags and value, a 20-byte factory target, limits `[100000, 500000]` and 100 bytes of data occupies 137 bytes: 1 each for mode and flags, 21 for the target, 9 for the limits, 1 for value, 102 for data and 2 for the frame list prefix. The frames list payload grows from 231 to 368 bytes. Its prefix grows by one byte, bringing the total to 417 bytes. For a first transaction with nonce zero instead of 256, the total is 415 bytes.

**Adding a sponsor instead:**

As in Example 3, change the sender's approval scope from `0x3` to `0x2` and add a `VERIFY` frame for payment, a `SENDER` frame for the ERC-20 transfer and a `DEFAULT` frame for the sponsor's post-operation call. Assume a sponsor contract that needs no additional proof. Each added frame has a 20-byte target, limits `[100000, 0]` and zero value. With empty, 68-byte and empty data respectively, the frames occupy 32, 102 and 32 bytes. The frames list payload grows to 397 bytes. Including the increase of its prefix, the total is 446 bytes. Budgeting 97,920 state gas for a fresh token balance slot adds three bytes, for 449 bytes.

These are encoding examples. The deployment above exceeds `MAX_VERIFY_GAS`, and sponsorship is not eligible for the public mempool regardless of gas limits.

### Blob support

Blobs are optional for frame transactions because `FRAME_TX_TYPE` is a general-purpose transaction type, unlike [EIP-4844](./eip-4844.md) transactions which exist only to carry blobs. The networking wrapper is reused from [EIP-7594](./eip-7594.md) unchanged so that existing blob pool handling and future data availability sampling changes apply to frame transactions uniformly.

## Backwards Compatibility

For `FRAME_TX_TYPE`, the transaction and receipt tries hold the type byte followed by a `hash_tree_root`, where [EIP-2718](./eip-2718.md) has the type byte followed by the `TransactionPayload` or the `ReceiptPayload`. Software that reads a transaction or a receipt from a trie, or that builds a trie from the EIP-2718 encodings, as a consensus client does to check the block hash of an execution payload, has to handle frame transactions separately.

The 40-byte zero message is reserved from the first activation of proof frames. A contract verifier that needs a literal zero of this length must use a different application encoding.

The `ORIGIN` opcode behavior changes for frame transactions, returning the frame's caller rather than the traditional transaction origin. This is consistent with the precedent set by EIP-7702, which already modified `ORIGIN` semantics. Contracts that rely on `ORIGIN = CALLER` for security checks (a discouraged pattern) may behave differently under frame transactions.

The `GASPRICE` opcode returns a lower bound on the price per gas for frame transactions, as defined in [Fee budget](#fee-budget), since the tip per gas depends on `gas_used`. It is exact whenever `max_fee` covers the full tip. Contracts that reimburse `gas * GASPRICE` may refund slightly less than the gas paid.

Wallets and gas estimators must produce two-dimensional, per-frame gas estimates: each frame's `limits.execution` covers its execution gas and its `limits.state` covers its state gas, and neither budget can borrow from the other or from other frames. Under-provisioned state gas halts a frame exactly like out-of-gas. Over-provisioned budgets are refunded at settlement, except a proof frame's execution budget, which is charged in full, and larger budgets can raise `required_max_fee`. Raising an execution limit leaves `max_gas` unchanged if the calldata floor still binds. The up-front `max_cost` can also stay capped at `max_fee`. When the calldata floor binds, `gas_used` is `calldata_floor_gas + tx_state_gas`, so fee estimation for data-heavy transactions must add the state dimension on top of the floor rather than assuming EIP-7976's transaction-total floor.

Wallets set one `max_fee` budget rather than per-gas caps: the expected cost `max_gas * base_fee_per_gas + blob_gas * blob_base_fee`, plus the intended tip, plus a single buffer for base-fee movement across all resources before inclusion.

A `SENDER` frame that targets a `tx.sender` on the default code and whose `frame.data` starts with `SET_DELEGATE_SELECTOR`, `SET_KEY_SELECTOR`, or `VOUCH_SELECTOR` does not return as a call to empty code: it performs the [set-delegate](#set-delegate-operation), [set-key](#set-key-operation), or [vouch](#vouch-operation) operation or reverts. An account [delegated to the default code](#delegation-to-the-default-code) holds 23 bytes of code, so contracts treat it as a contract, while a call to it executes empty code. A contract that requires an answer from a recipient with code gets none: a safe transfer of an [ERC-721](./eip-721.md) or [ERC-1155](./eip-1155.md) token to such an account reverts, and a contract that asks it to validate a signature through [ERC-1271](./eip-1271.md) gets no reply. An account that an EIP-7702 authorization delegates to an address without code behaves this way today.

### Forward Compatibility

Contracts, wallets and tooling that depend on the current behavior of anything listed below may break. A later fork may:

1. Assign meaning to undefined frame modes, flag bits, and `TXPARAM`/`FRAMEPARAM` parameters, which currently halt execution or invalidate the transaction. Code that inspects other frames before approving should reject any mode or flag bit it does not recognize.
2. Add protocol verifiers, add signature schemes for the default account, and permit new instructions in the pure context.
3. Allow non-empty nonce keys. `TXPARAM(0x01)` is not guaranteed to equal the account nonce.
4. Strip proofs from transactions. Only a proof frame's verifier can read its proof.
5. Change gas costs and limits defined in this EIP, and gas values exposed through `TXPARAM` and `FRAMEPARAM`.
6. Raise `MAX_FRAMES`. A wallet that checks only the first 64 frames before approving could then approve `SENDER` frames it never looked at.

## Test Cases

The [transaction hash vectors](../assets/eip-8141/transaction-hash-vectors.json) give the full typed transaction, its signing preimage, both signature hashes (`sigHash` and `wideSigHash`), its transaction hash, its payload hash, and the roots of each proof, of `proofs` and of the transaction. They cover a transaction without proof frames, an empty proof, `mixed`, whose first proof frame has a zero `msg` and whose second has an explicit `msg`, variable-length claims, and 40-byte message resolution (`resolvedClaims`). Each proof-replacement vector differs from `mixed` only in one proof of the same length: it has the same signature hashes and transaction hash and a different payload hash. The [receipt vector](../assets/eip-8141/receipt-vectors.json) gives the fields of a receipt and the root of its `Receipt`. These vectors test hashing, not proof validity.

The [mixed signature vector](../assets/eip-8141/mixed-signatures.json) gives two valid proof frames in one transaction. The secp256k1 frame carries 32 zero bytes for `msg` and signs `sigHash`. The leanSPHINCS frame carries 40 zero bytes and signs `wideSigHash`. `resolvedClaims` lists the claims after substitution, in frame order, without the proofs. The sender differs from the secp256k1 signer. This example requires custom account code that accepts these keys, not default code. The validation prefix budgets 3,100 + 23,600 + 60,000 = 86,700 execution gas. The vector tests proof validity, not account state or relay eligibility.

[`frame_tx_hashes.py`](../assets/eip-8141/frame_tx_hashes.py) computes the signature hashes without an SSZ library, and [`tests.py`](../assets/eip-8141/tests.py) compares them with the vectors.

## Security Considerations

### Transaction Propagation

Frame transactions introduce new denial-of-service vectors for transaction pools that node operators must mitigate. Because validation logic is arbitrary EVM code, attackers can craft transactions that appear valid during initial validation but become invalid later. Without any additional policies, an attacker could submit many transactions whose validity depends on some shared state, then submit one transaction that modifies that state, and cause all other transactions to become invalid simultaneously. This wastes the computational resources nodes spent validating and storing these transactions.

#### Example Attack

A simple example is transactions that check `block.timestamp`, without using expiry verifier frame:

```solidity
function validateTransaction() external {
    require(block.timestamp < SOME_DEADLINE, "expired");
    // ... rest of validation
    APPROVE(APPROVE_EXECUTION_AND_PAYMENT);
}
```

Such transactions are valid when submitted but become invalid once the deadline passes, without any on-chain action required from the attacker.

#### Deploy Frame Front-Running

If a transaction uses a `deploy` frame, that frame executes before the sender is authenticated. An observer can front-run the same deterministic deployment. This sets the nonce of `tx.sender` to 1, so the transaction, whose nonce is 0, is then invalid. Accordingly, the deploy frame's calldata (and any initcode it carries) must be safe to submit by any party, and wallets should expect resubmission without the `deploy` frame once deployment has already occurred.

#### Explicit Sender State-Read Amplification

Because `tx.sender` is explicit in the transaction envelope, even a valid proof can accompany an arbitrary sender address. Checking proofs before sender-state access filters out invalid proofs but does not prevent repeated reads of unrelated accounts. This is why [peer handling](#peer-handling) distinguishes invalid proofs from failed account validation.

#### Cross-frame Data Visibility During Validation

`FRAMEPARAM`, `FRAMEDATALOAD`, and `FRAMEDATACOPY` allow validation code to inspect other frames, including later `SENDER` frames and their `value`s. Paymasters and other `VERIFY` frames can observe user operation parameters before approval and may condition their behavior on that information.

#### Proof Malleability

The canonical signature hash commits to the claim of a proof frame and the length of its proof, but not to the proof's bytes ([Unsigned proof bytes](#unsigned-proof-bytes)). Anyone relaying the transaction can replace a proof with another valid proof of the same claim and length without changing the signature hash, the intrinsic gas, or the charge for the proof frame. Neither does the [transaction hash](#transaction-hash) change; the payload hash that peers announce does ([Networking](#networking)). The protocol verifiers require canonical encodings. Resistance to producing a new valid signature for the same key and message relies on strong unforgeability, not on uniqueness of signatures. Contract verifiers should enforce canonical encodings and reject unused bytes. For proof systems such as STARKs, which admit many valid proofs of one claim, the payload hash is malleable by design.

#### Mitigations

The [public mempool rules](#mempool) bound validation work and restrict mutable account dependencies to the sender. The sole time dependency is an explicit expiry deadline, which a node can check on each new head without running account code. Keying replacements by sender and nonce rather than by transaction hash prevents different proofs for the same transaction from occupying multiple slots.

### State Gas Isolation Between Frames

Frame state-gas budgets are deliberately not shared. A shared, transaction-scoped state budget would allow one frame to exhaust the state gas a later frame depends on: for example, a user operation could drain the budget a paymaster's `post_op` frame needs to write its accounting slot, causing it to halt. Because each frame's `limits.state` is declared in the transaction and unavailable to other frames, validation code and paymasters can verify via `FRAMEPARAM`, before approving, that every frame they depend on carries the state budget it needs. The cross-frame refill rules preserve this isolation: clearing state paid for by an earlier frame reduces that earlier frame's `gas_used.state` and credits the payer at settlement, but never increases the executing frame's spendable budget.

### Execution Approval Authorizes All Subsequent Sender Frames

`sender_approved` is a single transaction-scoped flag. Once a frame grants `APPROVE_EXECUTION` (or `APPROVE_EXECUTION_AND_PAYMENT`), every subsequent `SENDER` frame executes with `caller` set to `tx.sender`, not only the frame the approving code inspected. The approval is not scoped to a particular frame or call target.

Validation code must therefore bind its approval to the entire set of frames it is willing to authorize. Both signature hashes cover the full frame list. The default code checks the hash of the length that the account's verifier accepts, which is 32 bytes for `SECP256K1_VERIFIER`. A validator picks the length by the length of its zero `msg`, and a claim of one length does not stand for the other. A verifier accepting multiple message lengths must bind the length as well as the bytes, so it cannot accept the same proof for a short message and its padded form.

A validator that instead approves on the basis of a proof over an explicit `msg` that does not commit to the frames authorizes an open-ended list. Because a frame transaction carries no outer signature over the whole envelope, an observer can then reuse that approval with a different set of `SENDER` frames, since those frames were never part of what the validator verified. This is the "unchecked fields" class of issue familiar from account-abstraction relaying, now expressed in-protocol.

Custom validation contracts that grant `APPROVE_EXECUTION` should verify against the canonical signature hash, or otherwise constrain every subsequent `SENDER` frame, before approving.

### Accounts After Set-delegate

A [set-delegate operation](#set-delegate-operation) cannot be undone. The ECDSA key can no longer send transactions of other types or sign [EIP-7702](./eip-7702.md) authorizations, and the default code no longer runs for the account, unless its wallet moves it back with `SETSELFDELEGATE` ([Keyed Accounts](#keyed-accounts)). The account is controlled through its wallet alone. The protocol does not check `delegate`: if it is a precompile or is itself delegated, the account can never act again, and if it holds no code, not until code is deployed there. Whoever can deploy code at `delegate` then controls the account. A wallet that cannot reach `SETSELFDELEGATE`, in its own code or in code it runs through `DELEGATECALL` or `CALLCODE`, keeps its delegate for good.

A delegation copies no storage, and the protocol does not check that the wallet is set up. The operation should be sent with `ATOMIC_BATCH_FLAG` and be followed by a `SENDER` frame that calls the wallet, so that a failed setup undoes the delegation. Without this, a failed or missing setup leaves the account ECDSA-disabled with a wallet that holds no key. A wallet that is meant to be delegated to should store the account's key in that call after testing a claim for it, should accept the call only from the account itself, and should fail every other call until the key is set. It should not rely on storage that an earlier delegation of the account left behind. It should also not require a signature from the account's old secp256k1 key in that call, through `ecRecover` or through a claim.

The ECDSA key is not erased, but contracts may stop accepting it. With [EIP-8151](./eip-8151.md#account-code-check) active, the account fails the `ecRecover` account code check once the delegation is written. The precompile returns empty output unless [EIP-8565](./eip-8565.md#ecrecover) is also active and the account vouches for that exact input. A token's `permit`, and every other contract that checks the account's signature this way, rejects unvouched signatures. If the wallet cannot vouch, the owner should move assets accessible only through such signatures or arrange another authorization path before migration. Without EIP-8151, these signatures stay valid, also for anyone who breaks the key.

`HASCLAIM`, as specified here, does not look at the account's code. A contract that tests a secp256k1 claim for the account keeps accepting the key. The owner should revoke any such authorizations before the operation.

### Keyed Accounts

The first [set-key operation](#set-key-operation) turns the account's ECDSA key off for good: it can no longer send transactions of other types or sign [EIP-7702](./eip-7702.md) authorizations, and nothing restores it. From then on the account is controlled by the key in its storage alone. Whoever holds that key can replace it, or move the account to a wallet with the [set-delegate operation](#set-delegate-operation). If the key is lost, the account is lost.

A keyed account is only as secure as the verifier it names ([Verifier Trust](#verifier-trust)). The operation shows that the verifier accepts a proof for the new key, not that the verifier is sound: a verifier that accepts every proof hands the account to anyone. Wallets should name a protocol verifier or a contract verifier they have checked, and never one that an application or a sponsor supplies. Nothing keeps an account from naming `SECP256K1_VERIFIER`, with its own address or another one. The account then answers to an ECDSA key again and is not post-quantum, although its own key stays off for transactions of other types.

The account's signature covers every frame of the transaction. That includes a set-key frame that someone else added, together with a proof of their own key, so one signature can hand the account over for good, and any [vouch](#vouch-operation) frame that vouches for an `ecRecover` signature. Wallets should build set-key and vouch frames only in flows of their own and should show them clearly to the user.

The ECDSA key is turned off in the protocol and on this chain only. It still controls the same address on other chains, and a contract that tests a secp256k1 claim for the account keeps accepting it, as after a set-delegate operation ([Accounts After Set-delegate](#accounts-after-set-delegate)). With [EIP-8151](./eip-8151.md) active, the account fails the `ecRecover` account code check, so `ecRecover` returns empty output unless [EIP-8565](./eip-8565.md) is active and the account vouches for that exact input via a [vouch operation](#vouch-operation) earlier in the same transaction. Unvouched off-chain signatures, such as standalone token `permit`s simulated or submitted without a vouch frame, are rejected; when a transaction vouches for a signature, it should clear the vouch in a later `SENDER` frame if untrusted frames follow, since an uncleared vouch persists until the end of the transaction. Without EIP-8151, these signatures stay valid, also for anyone who breaks the key.

The default code authenticates every account that holds `0xef0101 || DEFAULT_ACCOUNT` against the key in its storage, however the indicator got there. Code that moves its account to the default code with `SETSELFDELEGATE`, be it a wallet or the initcode of a new account, must first store the key in the layout of the [account key](#account-key). A wallet should test a claim for the key before it does. If the key is not stored, the account answers to whatever the slots hold: a key that an earlier set-key operation or an earlier delegate left there, or no key at all, in which case the account can never act again. The set-delegate operation does not clear the key when an account leaves the default code.

Every transaction that a keyed account sends is one more message signed with its key. For a scheme that limits them, such as [leanSPHINCS](#leansphincs-signature-limit), the owner has to count them and replace the key with the set-key operation before the limit.

### Nonce Introspection

If a later fork allows non-empty `nonce_keys` (see [Reserved nonce keys](#reserved-nonce-keys)), a transaction's `nonce` need not be the sender's account nonce, and transactions from the same sender with different key sets may all be included with the same `TXPARAM(0x01)` value. Code deployed under this EIP should not rely on `TXPARAM(0x01)` being the account nonce. An authorization bound to `nonce` but not to `nonce_keys` could be replayed under other keys; authenticating the canonical signature hash binds it to both.

### Payer Fee Exposure

A payer's charge is bounded by `tx.fees.max_fee`, readable before approval through `TXPARAM(0x04)`, regardless of the base fees at inclusion. The amount actually collected on approval, `max_cost`, depends on the including block's base fees and may be lower. Execution, state, and blob gas draw from the same budget with no per-resource cap, so a paymaster that prices sponsorship against a per-gas rate should instead bound its exposure against `max_fee`.

### Verifier Trust

A claim is only as sound as its verifier. Any contract can be a verifier and can accept any proof for any key, so a claim proves nothing until its verifier is known to be sound. A sound verifier checks the proof against both the key and the message it receives, and rejects a proof by reverting or halting exceptionally: the protocol reads only whether the call succeeds, so a verifier that signals failure through its return data, for example by returning `false`, accepts every proof. Code that relies on a claim must pass `HASCLAIM` a `verifier` it trusts, never one taken from untrusted input.

### leanSPHINCS Signature Limit

The pinned scheme specifies at most 130,687 signing requests per standard key or 33,981,680 per automated key. The profile is fixed at key generation. Every request counts, including repeats and requests that return no signature. Signers must track the total across all devices and rotate keys before exceeding the limit. Neither the verifier nor the protocol enforces it.

The security analysis in `formal/SECURITYMODEL.md` at the [pinned revision](#protocol-verifiers) gives a 159-bit single-user bound against strong forgery in the classical random permutation model. It counts the adversary's permutation queries and the 920 permutations needed to verify the forgery. This is neither a quantum bound nor a bound for the transaction system. The multi-user theorems treat one profile at a time and count signing requests across all users. The reduction for mixed profiles is a sketch, not a formalized proof.

Strong unforgeability does not imply that a signature identifies a unique message or key. The analysis describes a failure of message binding with effort significantly below `2**100`. Accounts must check the expected key and the full message, not use a signature as an identifier.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
