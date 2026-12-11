---
eip: 8141
title: Frame Transaction
description: Add frame abstraction for transaction validation, execution, and gas payment
author: Vitalik Buterin (@vbuterin), lightclient (@lightclient), Felix Lange (@fjl), Yoav Weiss (@yoavw), Alex Forshtat (@forshtat), Dror Tirosh (@drortirosh), Shahaf Nacson (@shahafn), Derek Chiang (@derekchiang), Toni Wahrstätter (@nerolation), Stavros Vlachakis (@svlachakis), Thomas Thiery (@soispoke)
discussions-to: https://ethereum-magicians.org/t/frame-transaction/27617
status: Draft
type: Standards Track
category: Core
created: 2026-01-29
requires: 1559, 2718, 2780, 3529, 3607, 4844, 7594, 7702, 7708, 7778, 7825, 7851, 7976, 8037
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
| `FRAME_TX_INTRINSIC_COST`  | `12000`           |
| `FRAME_TX_PER_FRAME_COST`  | `475`             |
| `ENTRY_POINT`              | `address(0xaa)`   |
| `EXPIRY_VERIFIER`          | `0x81413f0cF12e9b6a49B1D0439E081c577D57FfFf` |
| `EXPIRY_DATA_LENGTH`       | `8`               |
| `MAX_FRAMES`               | `64`              |
| `SECP256K1N`               | `0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141` |
| `SECP256K1_VERIFIER`       | `address(0x81a1)` |
| `LEANSPHINCS_VERIFIER`     | `address(0x81a3)` |
| `SET_DELEGATE_SELECTOR`    | `0xca5eb5e1`      |
| `SET_DELEGATE_DATA_LENGTH` | `24`              |

The two verifier addresses above are provisional devnet assignments.

The following parameters are defined in other EIPs and referenced by this specification:

| Name | Value | Source |
|------|-------|--------|
| `TX_MAX_GAS_LIMIT` | `16,777,216` | [EIP-7825](./eip-7825.md) |
| `TX_VALUE_COST` | `6,000` | [EIP-2780](./eip-2780.md) |
| `CPSB` | `1,530` | [EIP-8037](./eip-8037.md) |
| `STATE_BYTES_PER_NEW_ACCOUNT` | `120` | [EIP-8037](./eip-8037.md) |
| `STATE_BYTES_PER_AUTH_BASE` | `23` | [EIP-8037](./eip-8037.md) |
| `SETSELFDELEGATE_WRITE_GAS` | `9,000` | [EIP-7851](./eip-7851.md) |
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
| 0-1       | Approval scope               | `DEFAULT`, `VERIFY`, `SENDER` |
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
assert tx.fees.max_fee < 2**256
assert tx.fees.max_priority_fee_per_gas < 2**256
assert len(tx.frames) > 0 and len(tx.frames) <= MAX_FRAMES
assert len(tx.sender) == 20

for h in tx.blob_versioned_hashes:
    assert len(h) == 32 and h[0] == VERSIONED_HASH_VERSION_KZG

total_frame_gas = 0
total_frame_execution_gas = 0
for i, frame in enumerate(tx.frames):
    assert frame.mode in (DEFAULT, VERIFY, SENDER, PROOF)
    assert frame.target is None or len(frame.target) == 20
    assert frame.value < 2**256
    assert frame.mode == SENDER or frame.value == 0
    total_frame_execution_gas += frame.limits.execution
    total_frame_gas += frame.limits.execution + frame.limits.state
    assert total_frame_gas < 2**64

    # Proof frames lead the frame list, so every claim is verified before any other frame executes.
    if frame.mode == PROOF:
        assert i == 0 or tx.frames[i - 1].mode == PROOF
        assert frame.flags == 0
        assert frame.limits.state == 0
        assert len(frame.data) >= 64 and frame.data[0:32] != bytes(32)
    else:
        assert frame.flags & ~(APPROVE_SCOPE_MASK | ATOMIC_BATCH_FLAG) == 0

    # Approval of execution is allowed only when target equals to None or tx.sender.
    if frame.flags & APPROVE_EXECUTION:
        assert frame.target is None or frame.target == tx.sender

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
assert max(
    frame_tx_intrinsic_gas + total_frame_execution_gas,
    calldata_floor_gas,
) <= TX_MAX_GAS_LIMIT
```

#### Proof Frames

A frame with mode `PROOF` is a **proof frame**. It asserts a **claim** `(verifier, key, msg)`: the verifier, which is the frame's resolved target, attests that `key` authorizes `msg`. For a signature scheme, `key` identifies the signer and `msg` is the signed digest. For a proof system such as a STARK, `key` identifies the proven program, for example by the hash of its verification key, and `msg` commits to the public inputs. The frame also carries the **proof**, the witness the verifier checks.

A proof frame's `data` holds the claim and the proof:

```
data = key (32 bytes) || msg (32 bytes) || proof
```

`key` is not zero, and an address is left-padded to 32 bytes. A zero `msg` stands for the canonical signature hash `compute_sig_hash(tx)`, since the encoded `msg` is itself covered by the hash. The `proof` is the rest of `data`. A proof frame's `flags`, `value`, and `limits.state` are zero.

```python
def resolve_claim(frame, sig_hash):
    key, msg, proof = frame.data[0:32], frame.data[32:64], frame.data[64:]
    if msg == bytes(32):
        msg = sig_hash
    return key, msg, proof
```

The verifier is either a [protocol verifier](#protocol-verifiers) or a contract. A proof frame evaluates a protocol verifier as specified by the EIP that defines it, and calls a contract verifier in the [pure context](#pure-context), on the input `key || msg || proof`: its `data`, with the canonical signature hash in place of a zero `msg`. For a contract verifier, the claim holds if and only if the call succeeds, whatever it returns. The verifier checks the proof against both `key` and `msg` and rejects it by reverting or halting exceptionally; the protocol performs no check of its own, so a claim is only as sound as its verifier ([Verifier Trust](#verifier-trust)). If the claim of any proof frame does not hold, the transaction is invalid. A proof frame is charged its full `limits.execution`, whatever its verifier consumes. [Behavior](#behavior) specifies how the frame executes.

Proof frames precede all other frames, so every claim is verified before any other frame executes, and every claim in a valid transaction holds. EVM code tests for claims with `HASCLAIM` and reads each proof frame's data length through `FRAMEPARAM`. No frame can read the `data` of a proof frame: only its verifier receives the proof.

##### Pure Context

A contract verifier executes in a **pure context**, in which it computes a function of its input, `key || msg || proof`, and its gas limit, using only its own code and the active precompiles. The pure context adds the following restrictions to those of `STATICCALL`:

- Instructions that read the call's context, other accounts, the chain, the block, or the transaction result in an exceptional halt: `ADDRESS` (`0x30`) through `CALLER` (`0x33`), `GASPRICE` (`0x3A`) through `EXTCODECOPY` (`0x3C`), `EXTCODEHASH` (`0x3F`), `BLOCKHASH` (`0x40`) through `SLOTNUM` (`0x4B`), `SLOAD` (`0x54`), `TLOAD` (`0x5C`), and the instructions this EIP introduces, `APPROVE` (`0xaa`) and `TXPARAM` (`0xb0`) through `HASCLAIM` (`0xb4`). `CALLVALUE` (`0x34`) remains available, since it is always zero.
- `CALL` (`0xF1`), `CALLCODE` (`0xF2`), and `DELEGATECALL` (`0xF4`) result in an exceptional halt, as does a `STATICCALL` (`0xFA`) to an account other than an active precompile, or to a precompile that reads state, such as `ECRECOVER` (`0x01`) when [EIP-8151](./eip-8151.md) is active.
- An instruction introduced by a later EIP results in an exceptional halt unless that EIP permits it in the pure context.

A verifier whose code is an [EIP-7702](./eip-7702.md) delegation indicator results in an exceptional halt, since that code can change. So does a verifier that is an active precompile: existing precompiles do not take `key || msg || proof`, and some, such as identity (`0x04`), succeed on any input.

A proof frame also uses its own [EIP-2929](./eip-2929.md) access sets, which hold only the active precompiles and the protocol verifiers when the frame begins. Its entry access charge for the verifier is taken against them, and they are discarded when the frame exits. A contract verifier is thus always charged as cold, whatever else in the transaction is warm, and the frame warms no account for later frames. Outside a proof frame, a protocol verifier is not prewarmed merely because it is a verifier; ordinary account access rules apply.

##### Protocol Verifiers

This EIP defines two **protocol verifiers** for the signature schemes the protocol supports. Each is a reserved **claim-only** address, not a precompile: only a proof frame targeting the address directly can invoke the verifier. Final addresses must lie within the range that [EIP-1352](./eip-1352.md) reserves for precompiles, outside the active precompiles and the range that [EIP-7587](./eip-7587.md) reserves for RIPs.

Any other direct message call to the address halts exceptionally in the **called** context, regardless of the code or balance at that address. For an otherwise permitted `CALL`, `CALLCODE`, `DELEGATECALL`, or `STATICCALL`, the callee consumes the forwarded gas, any value transfer is rolled back, and the instruction pushes `0`; the caller can continue. A non-proof frame targeting the address halts under the usual rules for its mode. An otherwise valid transaction of another type sent directly to the address fails execution, not validation: its top-level call consumes all its execution gas and ordinary transaction settlement applies.

If an [EIP-7702](./eip-7702.md) delegation designates a protocol verifier, code resolution yields empty code, as for a delegation to a precompile. An ordinary call or non-proof frame targeting the *delegating account* executes that empty code, not the verifier or the default account code. The usual delegation access charges and frame approval requirements still apply. A proof frame targeting the delegating account itself remains prohibited by the [pure context](#pure-context) rules.

Native evaluation in a proof frame reads no state and does not add the protocol verifier to the [EIP-7928](./eip-7928.md) block access list. Other accesses follow EIP-7928: once the pre-state gas checks pass, record the accessed address even if the call or frame halts. For a contract verifier, record its address and the addresses of any precompiles it actually calls.

A protocol verifier address may be the beneficiary of `SELFDESTRUCT`. The balance transfer neither invokes the verifier nor establishes a claim. The usual `SELFDESTRUCT` gas and block access list rules apply to the beneficiary.

A client evaluates each protocol verifier this EIP defines natively, without executing EVM code. It takes the input `key (32 bytes) || msg (32 bytes) || proof`, and the claim holds if `proof` is a valid signature of `msg` under `key` and the frame's remaining execution gas covers the gas cost in the table below.

| Verifier               | `key`              | `proof` encoding                             | Gas cost |
|------------------------|--------------------|----------------------------------------------|----------|
| `SECP256K1_VERIFIER`   | signer address     | `v (1 byte) || r (32 bytes) || s (32 bytes)` | 3000     |
| `LEANSPHINCS_VERIFIER` | public key hash    | `pk (36 bytes) || signature (5646 bytes)`    | 21200    |

A key that is an address is left-padded to 32 bytes. The hash of a leanSPHINCS public key is `keccak256(pk)`. Each function below returns whether its signature is valid.

```python
def secp256k1_verifier(input) -> bool:
    if len(input) != 129:
        return False
    key, msg, v = input[0:32], input[32:64], input[64]
    r = int.from_bytes(input[65:97], "big")
    s = int.from_bytes(input[97:129], "big")
    # v is the recovery id (0 or 1), matching EIP-2718 typed transactions.
    # r and s must be canonical, with low-s per EIP-2, so each signature has one encoding.
    if v > 1 or not (0 < r < SECP256K1N) or not (0 < s <= SECP256K1N // 2):
        return False
    signer = ecdsa_recover(msg, v, r, s)  # None if recovery fails
    return signer is not None and key == signer.rjust(32, b"\x00")

def leansphincs_verifier(input) -> bool:
    if len(input) != 5746:
        return False
    key, msg, pk, signature = input[0:32], input[32:64], input[64:100], input[100:5746]
    if key != keccak256(pk):
        return False
    # Every 5646-byte string encodes exactly one leanSPHINCS signature, and the scheme is
    # strongly unforgeable, so a valid signature cannot be altered without the secret key.
    return leansphincs_verify(pk, msg + b"\x00" * 4, signature)
```

A leanSPHINCS public key `pk` is its 18-byte `PK.seed` followed by its 18-byte `PK.root`, the root of its top tree. leanSPHINCS is the stateless hash-based signature scheme over Keccak-256 specified in `formal/Scheme/Spec.lean` of the ethereum/lean-sphincs repository at commit e03316dff00781c6e11a9ddaba15d3f6b63a87d5, which also fixes both encodings. `leansphincs_verify(pk, m, signature)` is that specification's `verify`: it returns whether `signature` is a valid signature of the 36-byte message `m` under the public key `pk`. The message is the 32-byte `msg` followed by four zero bytes.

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

#### Signature Hash

The canonical signature hash is defined such that the proof of every proof frame is elided and replaced by its byte length.

```python
def compute_sig_hash(tx: FrameTx) -> Hash:
    # Hash an elided copy, so the proofs in tx stay intact for verification.
    elided = copy.deepcopy(tx)
    for frame in elided.frames:
        if frame.mode == PROOF:
            # Elide the proof, but commit to the claim and to the proof's length.
            claim, proof = frame.data[0:64], frame.data[64:]
            frame.data = [claim, len(proof)]
    return keccak(bytes([FRAME_TX_TYPE]) + rlp(elided))
```

The elided `data` is RLP-encoded as a list of the 64-byte claim and the proof's length, an unsigned integer. Before computing the hash, a signer must therefore know the byte length of every proof, including its own. Proofs of variable length must be encoded to a length fixed in advance, e.g. by padding, and their verifiers should reject non-canonical padding.

#### Transaction Hash

The identifying hash of a frame transaction binds its [signature hash](#signature-hash) to the witnesses in its proof frames:

```python
def compute_tx_hash(tx: FrameTx) -> Hash:
    proof_digests = (keccak(frame.data[64:]) for frame in tx.frames if frame.mode == PROOF)
    witness_hash = keccak(b"".join(proof_digests))
    return keccak(bytes([FRAME_TX_TYPE]) + rlp([compute_sig_hash(tx), witness_hash]))
```

Each proof frame contributes one 32-byte Keccak-256 digest in frame order, including duplicates. An empty proof contributes `keccak(b"")`; with no proof frames, `witness_hash` itself is `keccak(b"")`. The two items in the outer RLP list are 32-byte strings.

JSON-RPC uses this hash for transaction submission, lookup, and the `transactionHash` fields of receipts and logs. The two-item list is only a hash preimage: the [EIP-2718](./eip-2718.md) transaction trie still stores the type byte followed by the [transaction payload](#payload-encoding). `TXPARAM(0x08)` returns the signature hash, not the identifying hash.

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
1. Compute the canonical transaction signature hash: `sig_hash = compute_sig_hash(tx)`.
1. Initialize transaction-scoped variables:
    - `payer = None`
    - `sender_approved = false`

Then for each frame:

1. Execute a call with the specified `mode`, `flags`, `target`, `limits`, `value`, and `data`.
    - Initialize the frame's receipt with `gas_used = [0, 0]`.
    - At frame entry, initialize the frame's gas pools per [Gas Accounting](#gas-accounting): `gas_left = frame.limits.execution` and `state_gas_left = frame.limits.state`.
    - Let `resolved_target = frame.target if frame.target is not None else tx.sender`
        - Unless otherwise stated, checks that refer to the target account during execution use the resolved target.
    - Charge the resolved target's warm or cold account access ([EIP-2929](./eip-2929.md)) from `gas_left`, before the balance check and before dispatch. Resolving the target's code is how the frame is dispatched, so the charge applies uniformly, whether the frame goes on to run contract code, delegated code, or the [default code](#default-code). If `gas_left` cannot cover the charge, the frame halts exceptionally. A proof frame charges it against its own access sets ([Pure Context](#pure-context)).
    - Set frame's `caller`:
        - If mode is `SENDER`:
            - `sender_approved` must be `true`. If not, the transaction is invalid.
            - Set `caller` to `tx.sender`.
        - If mode is `DEFAULT`, `VERIFY`, or `PROOF`:
            - Set `caller` to `ENTRY_POINT`.
        - The `ORIGIN` opcode returns frame's `caller` throughout all call depths.
    - In the top-level frame call, `CALLVALUE` is `frame.value`.
        - As with an ordinary `CALL`, if the caller does not have sufficient balance to transfer `frame.value`, the frame reverts, consuming the gas charged so far.
        - If `frame.value > 0` and `resolved_target` does not exist, `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` state gas is charged after the balance check and before the frame's code executes, as in [EIP-2780](./eip-2780.md). If `state_gas_left` cannot cover the charge, the frame halts exceptionally.
        - A non-zero value transfer to an address other than `tx.sender` emits the transfer log specified by [EIP-7708](./eip-7708.md).
    - If `resolved_target` is a [protocol verifier](#protocol-verifiers), a proof frame evaluates it as specified there, and any other frame halts exceptionally.
    - Otherwise, if `resolved_target` is an active precompile at the current fork, the frame dispatches it as an ordinary call would, except that a proof frame halts exceptionally ([Pure Context](#pure-context)).
    - Otherwise, if `resolved_target` code hash is empty, i.e. `0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470`, execute the logic described in [default code](#default-code).
    - Otherwise, if `resolved_target` uses an [EIP-7702](./eip-7702.md) delegation indicator, apply delegated-code semantics, including the [protocol verifier](#protocol-verifiers) rule above.
    - If a frame's execution reverts, its state changes and approval context (`payer`, `sender_approved`) are discarded. Additionally, if this frame has the atomic batch flag set, mark all subsequent frames in the same atomic group as skipped.
1. If frame has mode `VERIFY` the following additional requirements are imposed:
    - Execute the frame as a `STATICCALL`, disallowing state manipulation.
        - Only `APPROVE` can modify the state or transaction context in `VERIFY`.
    - If the frame fails by reverting or halting exceptionally, the transaction is invalid. This unrolls any effects of `APPROVE`.
1. If frame has mode `PROOF` the following additional requirements are imposed:
    - Execute the frame in the [pure context](#pure-context), with calldata `key || msg || proof` in place of `frame.data`, where `key, msg, proof = resolve_claim(frame, sig_hash)`. A protocol verifier takes the same input.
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

The **validation prefix** of a frame transaction is the frames up to and including the first frame after whose execution `payer` is set. The frames after it form the **execution body**. A frame that sets `payer` and then reverts does not end the prefix, since its approval context is discarded with it. Because `APPROVE` is not possible within an atomic batch, the prefix never ends inside one. A transaction in which no frame sets `payer` has no validation prefix and is invalid.

The boundary has no effect on the processing above. It is defined here so that the [mempool rules](#validation-prefix) and other EIPs can refer to it.

##### Cross-frame interactions

A few cross-frame interactions to note:

- When frame-transaction processing begins, `accessed_addresses` is initialized as in [EIP-2929](./eip-2929.md) and [EIP-3651](./eip-3651.md) (`tx.sender`, the coinbase, and precompiles warm), and `accessed_storage_keys` empty (there is no access list). Being a frame target does not warm an address: a `resolved_target`'s warm/cold access is charged at frame entry within the frame's own `limits.execution`. The payer needs no separate warming rule: it is the executing frame's `resolved_target`, whose access was charged at frame entry and journaled like any other [EIP-2929](./eip-2929.md) access. `ENTRY_POINT` is not pre-warmed, so `ORIGIN` is cold in `DEFAULT` and `VERIFY` frames (where it is `ENTRY_POINT`) and warm in a `SENDER` frame (where it is `tx.sender`).
- For the purposes of gas accounting of warm / cold state status, the journal of such touches is shared across frames, except that a proof frame uses its own access sets ([Pure Context](#pure-context)).
- If a frame reverts, warm / cold status reverts to the state before the frame.
- State-gas ownership records, changes to frame receipts' `gas_used.state` fields, and the approval context (`payer`, `sender_approved`) are journaled alongside the state changes that produced them. Reverting a call, frame, or atomic batch restores all of them to the corresponding checkpoint.
- Discard the `TSTORE` and `TLOAD` transient storage between frames.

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
    if frame.value > 0 and frame.target is not None and frame.target != tx.sender:
        return TX_VALUE_COST
    return 0

def frame_data_tokens(frame):
    # A proof is elided from the canonical signature hash, so it is priced as if all non-zero:
    # its cost is a function of its length alone, which compute_sig_hash(tx) commits to.
    if frame.mode == PROOF:
        return tokens_in(frame.data[0:64]) + floor_tokens_in(frame.data[64:])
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

content_bytes = sum(len(rlp(frame)) for frame in tx.frames)

calldata_floor_gas = FRAME_TX_INTRINSIC_COST + FLOOR_GAS_PER_BYTE * content_bytes

max_gas = max(standard_gas_limit, calldata_floor_gas + sum(frame.limits.state for frame in tx.frames))
```

`frame_tx_intrinsic_gas` is the transaction's intrinsic cost in the sense of [EIP-2780](./eip-2780.md). It is derivable from the transaction fields alone, with no state access. It is charged entirely in the execution dimension and, together with the sum of the declared frame execution-gas limits, is limited by the [EIP-7825](./eip-7825.md) cap explained in [Constraints](#constraints). `value_transfer_cost` charges `TX_VALUE_COST` for each frame which carries value, covering the recipient balance write and transfer log exactly as EIP-2780 prices top-level value transfers. State dependent costs do not enter this calculation and are charged at runtime inside frame state-gas budgets, as described below. The standard intrinsic prices `frame.data` at the weighted token rate of [EIP-7976](./eip-7976.md) (`tokens_in`), except the proof in a proof frame's `data`, which it prices uniformly (`floor_tokens_in`) because only its length is committed by `compute_sig_hash(tx)`. The floor prices every byte of every frame, as encoded in the transaction payload, at `FLOOR_GAS_PER_BYTE`. A proof frame's `data` is at least 64 bytes, so its encoded length depends only on the committed length of its proof. `frame_tx_intrinsic_gas`, `calldata_floor_gas`, and `max_gas` therefore remain fully determined by `compute_sig_hash(tx)`. Per-frame cost and value cost are charged on the standard side only, as [EIP-7981](./eip-7981.md) keeps the per-entry access-list costs of [EIP-2930](./eip-2930.md) outside the floor.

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

Storage gas refunds ([EIP-3529](./eip-3529.md)) accumulate across frames into a single transaction-scoped `refund_counter`. Changes made to the counter by a reverted frame, or by frames unrolled as part of a failed atomic batch, are discarded together with that frame's state changes. State-gas refills have already reduced the owning frame receipts before settlement. At the end of the transaction, apply the storage refund and the [EIP-7976](./eip-7976.md) calldata floor — compared against the transaction's execution component — to get the final `gas_used` value:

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

After execution, return `payer_refund` to the payer. This is the `resolved_target` that called `APPROVE(APPROVE_PAYMENT)` or `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)`.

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

Frame transactions can be used by accounts who do not have deployed code, nor an [EIP-7702](./eip-7702.md) delegation indicator via the "default code" mechanism. The behavior of the default code is defined below:

- If `mode` is `VERIFY`:
  - Read the allowed approval scope from the flags field: `allowed_scope = frame.flags & APPROVE_SCOPE_MASK`.
  - If `allowed_scope == APPROVE_SCOPE_NONE`, revert.
  - If `frame.data` is not empty, revert.
  - If the transaction does not prove the claim `(SECP256K1_VERIFIER, resolved_target left-padded to 32 bytes, compute_sig_hash(tx))`, as [`HASCLAIM`](#hasclaim-instruction-0xb4) tests it, revert.
  - Call `APPROVE(allowed_scope)`.
- If `mode` is `PROOF`:
  - Revert. An account without code is not a verifier.
- If `mode` is `SENDER`, `resolved_target == tx.sender`, `len(frame.data) >= 4` and `frame.data[0:4] == SET_DELEGATE_SELECTOR`:
  - Perform the [set-delegate operation](#set-delegate-operation).
- Otherwise, if `mode` is `SENDER` or `DEFAULT`:
  - Return successfully as if calling empty code.

Apart from the set-delegate operation, the default code draws no execution gas of its own: the frame's only execution charge is the resolved target's access, taken at frame entry ([Behavior](#behavior)). Its `APPROVE` may charge state gas for sender-account creation, as specified in the [`APPROVE`](#approve-instruction-0xaa) instruction's behavior. A frame whose `limits.execution` cannot cover the entry access charge halts exceptionally before the default code is evaluated — which, for a `VERIFY` or `PROOF` frame, invalidates the transaction.

###### Set-delegate operation

The set-delegate operation gives `tx.sender` an ECDSA-disabled delegation, as defined in [EIP-7851](./eip-7851.md). `frame.data` is `SET_DELEGATE_SELECTOR || delegate`, where `delegate` is a 20-byte address. The operation is evaluated as follows:

1. If `len(frame.data) != SET_DELEGATE_DATA_LENGTH`, or `delegate` is the zero address, revert.
2. If the transaction does not prove the claim `(SECP256K1_VERIFIER, tx.sender left-padded to 32 bytes, compute_sig_hash(tx))`, as [`HASCLAIM`](#hasclaim-instruction-0xb4) tests it, revert.
3. If `tx.sender` does not exist under the existence rule of [EIP-8037](./eip-8037.md), charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` from `state_gas_left`. This is the case only if payment is approved in a later frame.
4. Charge `SETSELFDELEGATE_WRITE_GAS` from `gas_left` and `STATE_BYTES_PER_AUTH_BASE * CPSB` from `state_gas_left`.
5. Set the code of `tx.sender` to `0xef0101 || delegate`. The frame ends successfully, with no return data and no logs.

Steps 1 and 2 revert. A charge that its pool cannot cover halts the frame exceptionally, which consumes its execution gas. `delegate` is not accessed. `frame.value` is handled at frame entry as for any frame ([Behavior](#behavior)), before the operation is evaluated; the transfer from `tx.sender` to itself changes no balance. The operation does not execute the `SETSELFDELEGATE` instruction of EIP-7851, which halts on an account without code. It makes the write that the instruction causes for a delegated account.

The write is made when the frame ends, so the next frame already runs the code of `delegate`. Under [EIP-7928](./eip-7928.md), it is recorded as a code change of `tx.sender`. Where this specification refers to an [EIP-7702](./eip-7702.md) delegation or delegation indicator, an ECDSA-disabled delegation is included, except under [Transaction origination](#transaction-origination).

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
    - Note this is only valid when `resolved_target` equals `tx.sender`.
- `APPROVE_EXECUTION_AND_PAYMENT` (`0x3`): Approval of payment and execution.

`APPROVE_SCOPE_MASK` is defined as an alias for `APPROVE_EXECUTION_AND_PAYMENT`.

#### Behavior

The behavior of `APPROVE` is defined as follows:

- If the current transaction is not a frame transaction, an exceptional halt occurs.
- If `ADDRESS != resolved_target`, revert.
- Ensure that `scope` is one of the caller's allowed scopes in `frame.flags`, otherwise revert.
    - To check this, evaluate that `scope != 0` and `scope & ~(frame.flags & APPROVE_SCOPE_MASK) == 0`.
- Depending on the value of `scope`, perform the following:
    - For `APPROVE_EXECUTION`:
        - If `sender_approved == true`, revert the current call frame.
        - If `resolved_target != tx.sender`, revert the current call frame.
        - Set `sender_approved = true`.
    - For `APPROVE_PAYMENT`
        - If `payer` was already set, revert the current call frame.
        - If `resolved_target` has insufficient balance, revert the current call frame.
        - If `sender_approved == false`, revert the current call frame.
        - Immediately before incrementing the sender's nonce, if `tx.sender` does not exist under the existence rule of [EIP-8037](./eip-8037.md), charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` from the current frame's `state_gas_left`. If the pool cannot cover the charge, halt the current call frame exceptionally without applying any approval effects.
        - Increment the sender's nonce, set `payer = resolved_target`, and collect the transaction's `max_cost` from `payer`.
    - For `APPROVE_EXECUTION_AND_PAYMENT`:
        - If `sender_approved` or `payer` was already set, revert the current call frame.
        - If `resolved_target` != `tx.sender`, revert the current call frame.
        - If `resolved_target` has insufficient balance, revert the current call frame.
        - Immediately before incrementing the sender's nonce, if `tx.sender` does not exist under the existence rule of [EIP-8037](./eip-8037.md), charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` from the current frame's `state_gas_left`. If the pool cannot cover the charge, halt the current call frame exceptionally without applying any approval effects.
        - Set `sender_approved = true`, increment the sender's nonce, set `payer = resolved_target`, and collect the transaction's `max_cost` from `payer`.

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
| 0x08    | `TXPARAM_SIG_HASH`                 | `compute_sig_hash(tx)`                                                                                                       |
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
| 0x00    | `FRAMEPARAM_RESOLVED_TARGET`     | frameIndex   | `resolved_target`                                         |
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

This instruction tests whether the transaction proves a claim. The gas cost of this operation is `3`. It takes `verifier`, `key`, and `msg` from the stack and pushes `1` if, for some proof frame, `verifier` equals its `resolved_target` left-padded to 32 bytes and `key` and `msg` equal those returned by `resolve_claim(frame, compute_sig_hash(tx))`, and `0` otherwise. Written `HASCLAIM(verifier, key, msg)`, its operands are listed from the top of the stack.

| Stack     | Value      |
|-----------|------------|
| `top - 0` | `verifier` |
| `top - 1` | `key`      |
| `top - 2` | `msg`      |

Notes:

- `msg` is the message the verifier checked. A claim over the canonical signature hash matches `msg = TXPARAM(0x08)`; a zero `msg` operand is the digest zero, not a sentinel.
- Operands are compared as whole 32-byte words: a `verifier` with any of its upper 12 bytes set matches no claim.
- Within a transaction, the result depends only on the set of claims its proof frames prove, not on their order, on how many prove the same claim, or on their proofs. A threshold check must count each authorized signer at most once.
- A transaction is valid only if every claim holds, so `1` means that `verifier` accepted a proof for `key` and `msg`. A claim is only as sound as its verifier, so code must pass a `verifier` it trusts ([Verifier Trust](#verifier-trust)).
- The claims are fixed once the proof frames have run, before any other frame executes, so a client can build the set of resolved claims once per transaction and answer each `HASCLAIM` with a lookup, which the cost of `3` assumes.

### Mempool

The transaction mempool must carefully handle frame transactions, as a naive implementation could introduce denial-of-service vulnerabilities. The fundamental goal of the public mempool rules is to avoid allowing an arbitrary number of transactions to be invalidated by a single environmental change or state modification. Beyond this, the rules also aim to minimize the amount of work needed to complete the initial validation phase of a transaction before an acceptance decision can be made.

This policy is inspired by [ERC-7562](./eip-7562.md), but removes staking and reputation entirely. Any behavior that ERC-7562 would admit only for a staked or reputable third party is rejected here for the public mempool. Transactions outside these rules may be accepted into a local or private mempool, but must not be propagated through the public mempool.

#### Constants

| Name  | Value  | Description  |
|---|---|---|
| `MAX_VERIFY_GAS`   | `100_000`  | Maximum amount of gas a node should expend simulating the validation prefix, including its proof frames |
| `MAX_VERIFY_STATE_GAS`   | `500_000`  | Maximum amount of state gas that may be budgeted across the validation prefix |
| `MAX_PENDING_TXS_USING_NON_CANONICAL_PAYMASTER`   | `1`  | Maximum amount of pending transactions that can be using any given non-canonical paymaster |

#### Validation Prefix

The validation prefix and the execution body are defined under [Behavior](#validation-prefix-and-execution-body).

Public mempool rules apply only to the validation prefix. Once `payer` has been set, subsequent frames are outside public mempool validation and may be arbitrary. In particular, `user_op` and `post_op` occur after payment approval and are therefore not subject to the public mempool restrictions below.

Proof frames precede all other frames, so they always belong to the validation prefix, and their verification counts against `MAX_VERIFY_GAS` like the execution of any other frame in it.

#### Policy Summary

A frame transaction is eligible for public mempool propagation only if its validation prefix depends exclusively on:

1. transaction fields, including the canonical signature hash,
2. the block timestamp as read by an expiry verifier frame,
3. the sender's nonce, code, and storage,
4. if a deploy frame is present, the code of the factory targeted by that frame (subject to the deploy-frame trace rules below),
5. if a paymaster frame is present, either a canonical paymaster instance together with explicit paymaster balance reservation, or a non-canonical paymaster being used by less than `MAX_PENDING_TXS_USING_NON_CANONICAL_PAYMASTER` pending transactions,
6. the code of any other existing non-delegated contracts reached during validation as proof frame verifiers or via `CALL*` or `EXTCODE*`, provided the resulting trace does not access disallowed mutable state.

Any dependency on third-party mutable state outside these categories must result in rejection by the public mempool.

#### Mode Subclassifications

While the frames are designed to be generic, we refine some frame modes for the purpose of specifying public mempool handling clearly.

| Name | Mode | Flags | Description |
|---|---|---|---|
| `proof` | PROOF | `0x0` | Proves a claim with its verifier |
| `self_verify` | VERIFY | `0x3` | Validates the transaction and approves both sender and payer |
| `deploy` | DEFAULT | `0x0` | Deploys a new smart account, typically via a deterministic factory such as the [EIP-7997](./eip-7997.md) predeploy |
| `only_verify` | VERIFY | `0x2` | Validates the transaction and approves only the sender |
| `pay` | VERIFY | `0x1` | Validates the transaction and approves only the payer |
| `expiry_verify` | VERIFY | `0x0` | Calls the expiry verifier contract (target = `EXPIRY_VERIFIER`) |
| `user_op` | SENDER | any | Executes the intended user operation |
| `post_op` | DEFAULT | any | Executes an optional post-op action as needed by the paymaster |


#### Public Mempool-recognized Validation Prefixes

The public mempool recognizes four validation prefixes, each of which may be preceded by any number of `proof` frames. Structural rules are enforced only up to and including the frame that sets `payer`.

##### Self Relay

###### Basic Transaction

```
+-------------+
| self_verify |
+-------------+
```

###### Deploy New Account

```
+--------+-------------+
| deploy | self_verify |
+--------+-------------+
```

##### Canonical Paymaster

###### Basic Transaction

```
+-------------+-----+
| only_verify | pay |
+-------------+-----+
```

###### Deploy New Account

```
+--------+-------------+-----+
| deploy | only_verify | pay |
+--------+-------------+-----+
```

Frames after these prefixes are outside public mempool validation. For example, a transaction may continue with any number of `user_op`s and/or `post_op`s. There must not be any `VERIFY` frame after these prefixes, otherwise their revert would make entire transaction invalid.

#### Structural Rules

To be accepted into the public mempool, a frame transaction must satisfy the following:

1. Its validation prefix must match one of the four recognized prefixes above.
2. If present, `deploy` must be the first frame after the `proof` frames and any `expiry_verify` frame. This implies there can be at most one `deploy` frame in the validation prefix.
3. `self_verify` and `only_verify` must execute in `VERIFY` mode, target `tx.sender` (either explicitly or via a null target), must successfully call `APPROVE`, and `frame.flags` must match the scope of the `APPROVE` call.
    - `self_verify` must call `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)`.
    - `only_verify` must call `APPROVE(APPROVE_EXECUTION)`.
4. `pay` must execute in `VERIFY` mode, have flags set to `APPROVE_PAYMENT`, and must successfully call `APPROVE(APPROVE_PAYMENT)`
5. No frame in the validation prefix may have the `ATOMIC_BATCH_FLAG` set.
6. The sum of `limits.execution` values across the validation prefix, including its `proof` frames, must not exceed `MAX_VERIFY_GAS`. Additionally, the sum of `limits.state` values across the validation prefix must not exceed `MAX_VERIFY_STATE_GAS`. State gas does not measure node validation work — simulation work remains bounded by `MAX_VERIFY_GAS` alone — but the cap bounds the state growth admitted through the public mempool. A `deploy` frame may use state gas for account and code creation, and a `VERIFY` frame may use state gas only through `APPROVE` when incrementing the nonce creates the sender account.
7. Nodes should stop simulation immediately once `payer` has been set and the associated `VERIFY` frame completes successfully.
8. There must not be `VERIFY` frame after validation prefix.

#### Expiry Verifier Frame

Although `TIMESTAMP` is generally banned during validation-prefix execution, it is permitted when executing the canonical expiry verifier runtime code at `EXPIRY_VERIFIER`; clients may optimize the frame by performing the same deadline check without explicit EVM execution.

An `expiry_verify` frame MAY appear only as the first frame after the `proof` frames. For the purposes of matching the recognized validation-prefix shapes above, `proof` frames and the expiry verifier frame are skipped (e.g., `[proof, expiry_verify, self_verify]` is recognized as `[self_verify]`).

A node MUST drop a frame transaction from the public mempool if it contains an `expiry_verify` frame whose deadline is less than the node's view of the current block timestamp at any point.

#### Canonical Paymaster Exception

The generic validation trace and opcode rules below apply to all frames in the validation prefix except a `pay` frame whose target is a [canonical paymaster instance](#canonical-paymaster). The canonical paymaster implementation is explicitly designed to be safe for public mempool use and is therefore admitted by code match, successful `APPROVE(APPROVE_PAYMENT)`, and the paymaster accounting rules in this section, rather than by requiring it to satisfy each generic validation rule individually.

#### Direct Evaluation of Protocol-Defined Frames

Four frame species in the validation prefix have fully protocol-defined semantics, leaving no deployed code whose behavior a node would need to discover by execution: a `proof` frame whose verifier is a protocol verifier this EIP defines, a frame whose resolved target has the empty code hash and is not a protocol verifier (default code), an expiry verifier frame whose runtime code at `EXPIRY_VERIFIER` matches the canonical expiry verifier code, and a `pay` frame whose target is a canonical paymaster instance, per the previous section.

When every frame in the validation prefix is one of these, direct evaluation of the protocol-defined semantics is equivalent to simulation, and a node MAY use it to satisfy the validation requirements below. Direct evaluation MUST apply the same limits as simulation: the evaluated frames' work, including proof verification, counts against `MAX_VERIFY_GAS`, and the paymaster accounting rules in this section apply unchanged.

The complete state dependency set of such a validation prefix is: the sender's code hash, nonce, and balance (the balance participates in the sender-existence check that decides the `APPROVE` account-creation state-gas charge), the payer's code hash and balance (or, for a canonical paymaster instance, its tracked state and its pay helper's code hash), the runtime code at `EXPIRY_VERIFIER` together with the frame's deadline when an expiry verifier frame is present, and the current block timestamp. Nodes SHOULD index pending transactions by this set so that head-of-chain changes are revalidated without re-execution.

#### Validation Trace Rules

A public mempool node must simulate the validation prefix and reject the transaction if any of the following occurs before `payer` has been set:

- a frame in the validation prefix reverts
- a `self_verify`, `only_verify`, or `pay` frame exits without its required `APPROVE`
- total public-mempool validation work, including proof verification, exceeds `MAX_VERIFY_GAS`
- execution uses a banned opcode
- execution performs a state write, except inside the first `deploy` frame for (a) `CREATE`, `CREATE2`, or `SETDELEGATE` operations that install code at `tx.sender`, or (b) `SSTORE`s to `tx.sender`'s storage
- execution reads storage outside `tx.sender`
- execution performs `CALL*` or `EXTCODE*` to an address that is neither an existing contract nor a precompile, or to an address that uses an EIP-7702 delegation, except for `tx.sender` default-code behavior
- a `proof` frame's verifier is neither a protocol verifier nor an existing contract, uses an EIP-7702 delegation, or, when [EIP-8298](./eip-8298.md) is active, has code containing a `SETCODEFROM` instruction (excluding `PUSH` data and other immediates)
- if a `deploy` frame is present, its execution does not result in non-empty code being installed at `tx.sender` (either conventional contract code or an EIP-7702 delegation indicator)

##### Banned Opcodes

For `VERIFY` frames, the usual `STATICCALL` restrictions apply except for the protocol-defined effects of `APPROVE`. In addition, the following opcodes are banned during the validation prefix, with a few caveats:

- GASPRICE (0x3A)
- BLOCKHASH (0x40)
- COINBASE (0x41)
- TIMESTAMP (0x42)
    - Except in an expiry verifier frame executing the canonical runtime code at `EXPIRY_VERIFIER`.
- NUMBER (0x43)
- PREVRANDAO/DIFFICULTY (0x44)
- GASLIMIT (0x45)
- BASEFEE (0x48)
- BLOBBASEFEE (0x4A)
- SLOTNUM (0x4B, [EIP-7843](./eip-7843.md))
- GAS (0x5A)
    - Except when followed immediately by a `*CALL` instruction. This is the standard method of passing gas to a child call and does not create an additional public mempool dependency.
    - Except in a `proof` frame, whose gas depends only on the transaction.
- CREATE (0xF0)
    - Except inside the first `deploy` frame.
- CREATE2 (0xF5)
    - Except inside the first `deploy` frame.
- SETDELEGATE (0xF6, [EIP-7819](./eip-7819.md))
    - Except inside the first `deploy` frame.
- INVALID (0xFE)
- SELFDESTRUCT (0xFF)
- SETSELFDELEGATE ([EIP-7851](./eip-7851.md))
- BALANCE (0x31)
- SELFBALANCE (0x47)
- SSTORE (0x55)
    - Except `SSTORE`s to `tx.sender`'s storage inside the first `deploy` frame.

`SLOAD` can be used only to access `tx.sender` storage, including when reached transitively via `CALL*` or `DELEGATECALL`.

`CALL*` and `EXTCODE*` may target any existing contract or precompile, provided the resulting trace still satisfies the storage, opcode, and EIP-7702 restrictions above. This permits helper contracts and libraries during validation, including via `DELEGATECALL`, so long as they do not introduce additional mutable-state dependencies.

#### Paymasters

A paymaster can choose to sponsor a transaction's gas. Generally the relationship is one paymaster to many transaction senders, however, this is in direct conflict with the goal of not predicating the validity of many transactions on the value of one account or storage element.

We address this conflict in two ways:

1. If a paymaster sponsors gas for a large number of accounts simultaneously, it must be a safe, standardized paymaster contract. It is designed such that ether which enters it cannot leave except:
  a. in the form of payment for a transaction, or
  b. after a delay period.
2. If a paymaster sponsors gas for a small number of accounts simultaneously (no more than `MAX_PENDING_TXS_USING_NON_CANONICAL_PAYMASTER`), it may be any paymaster contract.

##### Canonical paymaster

The canonical paymaster is not a singleton deployment. Many instances may be deployed. For public mempool purposes, a paymaster instance is considered canonical if and only if the runtime code at the `pay` frame target exactly matches the canonical paymaster implementation, and the account at the pay helper address that code embeds holds the canonical pay helper's runtime code. The paymaster's own code does not fix its behavior: with no helper, or another one, at that address, its `pay` frame would not behave as the canonical implementation's does.

The canonical paymaster in this draft authorizes with a single secp256k1 signer: it approves payment only if the data of its `pay` frame is empty and `owner`, the signer address it stores, signed the canonical signature hash, i.e. `HASCLAIM(SECP256K1_VERIFIER, owner, TXPARAM(0x08))` is `1`. It does not support contract-signature schemes, and may change in later specifications, in which case a new canonical implementation version would be required. A reference implementation is in [`CanonicalPaymaster.sol`](../assets/eip-8141/CanonicalPaymaster.sol), which runs its pay path in [`CanonicalPaymasterPay.yul`](../assets/eip-8141/CanonicalPaymasterPay.yul) through `DELEGATECALL`, since Solidity cannot emit `TXPARAM`, `HASCLAIM`, or `APPROVE`.

Because the canonical paymaster implementation is explicitly standardized to be safe for public mempool use, nodes do not need to apply the generic validation trace and opcode rules to that `pay` frame. Instead, they identify it by the runtime code of the paymaster and of its pay helper, and apply the paymaster-specific accounting and revalidation rules in this section.

A transaction whose `pay` frame targets a canonical paymaster instance is eligible for public mempool propagation only if the node can reserve the maximum transaction cost against that paymaster. A `pay` frame that targets any other paymaster is governed by the [non-canonical paymaster](#non-canonical-paymaster) rules.

For public mempool purposes, each node maintains a local accounting value `reserved_pending_cost(paymaster)` and computes:

```python
available_paymaster_balance = state.balance(paymaster) - reserved_pending_cost(paymaster) - pending_withdrawal_amount(paymaster)
```

Where `pending_withdrawal_amount(paymaster)` is the currently pending delayed withdrawal amount of the canonical paymaster instance, or zero if no delayed withdrawal is pending.

A node must reject a paymaster transaction if `available_paymaster_balance` is less than the transaction's `max_fee`, the upper bound of `max_cost` at any base fees.

On admission, the node increments `reserved_pending_cost(paymaster)` by the transaction's `max_fee`. On eviction, replacement, inclusion, or reorg removal, the node decrements it accordingly.

##### Non-canonical paymaster

For non-canonical paymasters, `pending_withdrawal_amount` is not meaningful since they may not support timelocked withdrawals.  Instead, we keep the mempool safe by enforcing that each non-canonical paymaster can only be used with no more than `MAX_PENDING_TXS_USING_NON_CANONICAL_PAYMASTER` pending transactions.

Therefore we perform two checks:

- For balance, `available_paymaster_balance` must not be less than the transaction's `max_fee`, where:

```python
available_paymaster_balance = state.balance(paymaster) - reserved_pending_cost(paymaster)
```

- The number of pending transactions in the mempool that uses this paymaster must be less than `MAX_PENDING_TXS_USING_NON_CANONICAL_PAYMASTER`.

[See here for rationale](#non-canonical-paymasters-in-the-mempool) for enabling non-canonical paymasters in the mempool.

#### Acceptance Algorithm

1. A transaction is received over the wire and the node decides whether to accept or reject it.
2. The node checks the static constraints. If any check fails, reject.
3. The node analyzes the frame structure and determines the validation prefix. If the prefix is not one of the recognized prefixes, or the limits it declares exceed `MAX_VERIFY_GAS` or `MAX_VERIFY_STATE_GAS`, reject.
4. A node should keep at most one pending frame transaction per sender in the public mempool. If one is pending, the new transaction MAY replace it only if it uses the same nonce and satisfies the replacement rules below; otherwise, reject.
5. A `proof` frame whose verifier is a protocol verifier this EIP defines depends on no state, so the node verifies its claim before reading any state, in frame order, stopping at the first claim that does not hold. If any claim does not hold, reject.
6. The node simulates the validation prefix and enforces the structural and trace rules above, except that a `pay` frame whose target is a canonical paymaster instance is handled via the canonical paymaster exception and the paymaster-specific rules below.
7. The node records the sender storage slots read during validation. Calls into helper contracts do not create additional mutable-state dependencies unless they cause disallowed storage access under the trace rules above.
8. The node checks the payer's exposure under the [replacement and eviction](#replacement-and-eviction) rules: the reservation rule above for a canonical paymaster instance, the per-payer exposure bound for any other payer, and, for a non-canonical paymaster, the `MAX_PENDING_TXS_USING_NON_CANONICAL_PAYMASTER` cap. A replaced transaction's reservation and count are excluded only when it has the same payer; a different payer's reservation is released only once the replacement is accepted.
9. If all checks pass, the transaction may be accepted into the public mempool and propagated to peers.

#### Replacement and Eviction

The public mempool keys replacements by `(sender, nonce)`, not by transaction hash. Payment approval consumes the sender's nonce exactly once, so at most one variant with the same `(sender, nonce)` can be included on the same chain.

A replacement must be valid under all rules in this section and should only be accepted and propagated if it increases both `max_fee` and `max_priority_fee_per_gas` by at least a node-configured minimum increment (10% is the conventional default). A blob-carrying frame transaction may additionally be subject to the blob pool's larger minimum increment, applied to `max_fee`. A replacement may name a different payer than the transaction it replaces. The node should release the reservation or exposure held for the old payer and shift it to the new payer atomically with the replacement.

Reservation accounting applies to every payer, not only canonical paymasters. A node must not hold pending frame transactions whose summed `max_fee` values exceed the payer's balance, tracked per payer exactly as `reserved_pending_cost` is tracked for canonical paymaster instances. For canonical paymaster instances this is the reservation rule above. For any other payer it bounds aggregate exposure so that a single balance change cannot invalidate an unbounded set of pending transactions. The `MAX_PENDING_TXS_USING_NON_CANONICAL_PAYMASTER` cap continues to apply to `pay` frames whose target carries code but is not a canonical paymaster instance; a `pay` frame whose target has the empty code hash (a default-code sponsor) is not a paymaster and is governed by the per-payer exposure rule alone.

When local resource limits are reached, a node should evict in this order: first transactions already invalid against the current head, then transactions with the nearest expiry deadline, then transactions with the lowest effective priority fee. Evicted and replaced transactions must not be re-propagated. Re-admission requires receiving the transaction again. On any eviction or replacement the corresponding payer reservation or exposure is released.

A frame transaction is charged nothing until one of its frames approves payment, so a validation prefix that does not approve consumes its validation work with no fee every time a block producer offers it. A block producer SHOULD bound the unpaid validation work it spends on any one pending frame transaction: after a bounded number of consecutive block-building attempts in which the transaction's validation prefix fails to approve, the producer MAY evict it, treating it as invalid against the current head and releasing its payer reservation or exposure as for any other eviction. The bound is a local producer policy and is not consensus. A build-time failure to approve MAY be transient rather than permanent, for example a payer funded by an earlier transaction in the same block, a prefix reading state that a preceding transaction changes, or a referenced recent root not yet committed at the moment of the attempt, so the bound SHOULD permit more than one attempt before eviction. As with any eviction, re-admission requires receiving the transaction again, which lets the prefix become admissible once the state it reads has changed.

#### Revalidation

When a new canonical block is accepted, the node removes any included frame transactions from the public mempool, updates paymaster reservations accordingly, and identifies the remaining pending transactions whose tracked dependencies were touched by the block. This includes at least transactions for the same sender, transactions whose recorded sender storage slots changed, transactions that reference a canonical paymaster instance whose balance, code, pay helper code, or delayed-withdrawal state changed, and transactions whose payer's balance or code changed. The node then re-simulates the validation prefix of only those affected transactions against the new head and evicts any transaction that no longer satisfies the public mempool rules.

#### Transaction origination

Do not apply the restriction put in place by [EIP-3607](./eip-3607.md) to frame transactions.
Specifically, `SENDER` frames originate calls where `tx.sender` is a contract account.
Validation logic for other transaction types remains unchanged, i.e. the transaction is only valid if the sender account's code is either empty or an EIP-7702 delegation indicator `0xef0100 || address`. An ECDSA-disabled delegation `0xef0101 || address` does not qualify, as EIP-7851 specifies.

### Networking

Transaction announcements (`NewPooledTransactionHashes`) and requests (`GetPooledTransactions`) use the [transaction hash](#transaction-hash), computed from the transaction itself, not from a pooled wrapper or blob sidecar.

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

The canonical signature hash is provided in `TXPARAM` to simplify the development of smart accounts.

Computing the signature hash in EVM is complicated and expensive. While using the canonical signature hash is not mandatory, it is strongly recommended. Creating a bespoke signature requires precise commitment to the underlying transaction data. Without this, it's possible that some elements can be manipulated in-the-air while the transaction is pending and have unexpected effects. The canonical signature hash covers the full frame list, with the exception for proof bytes described below.

The proofs of proof frames are elided from the canonical signature hash, which commits to their claims and lengths instead. This is done for two reasons:

1. A signature over `compute_sig_hash(tx)` cannot commit to its own raw bytes.
1. In the future it may be desired to aggregate or otherwise externalize proofs for data and compute efficiency reasons.

Proofs for explicit 32-byte `msg` values do not induce this circularity, but are elided under the same rule ([Unsigned proof bytes](#unsigned-proof-bytes)).

### Transaction identity

Two transactions that differ only in their choice of same-length proof have the same signature hash. If peers used that hash as the transaction ID, they could not request one version rather than the other by hash.

Hashing the full transaction would distinguish the two, but a node could not recompute that hash after [aggregation](#aggregation) stripped the proof bytes. The [transaction hash](#transaction-hash) includes each proof's digest instead: replacing a proof changes the ID, while stripping it and retaining its authenticated digest preserves the ID the wallet received at submission.

### Committing to elided proof lengths

Elided bytes are still paid for by the payer through `frame_data_cost`. If neither their length nor their content were committed, any party relaying the transaction could pad the proof of a contract verifier, which has no protocol-defined length, without changing `compute_sig_hash(tx)`. Every verifier that only reads a fixed-length prefix of its proof would accept the padded transaction, the payer would be charged for the padding, and a builder would collect additional priority fees on it. A frame transaction has no signed transaction-level gas limit to bound this.

The canonical signature hash therefore commits to the length of elided bytes, and the intrinsic cost prices them by length alone. Committing to the length alone is insufficient: if a proof contains bytes its verifier ignores, those bytes can still be rewritten from zero to non-zero to raise `tokens_in`. With both rules, a wallet can compute the exact intrinsic gas before any proof exists. For an ECDSA proof frame the uniform pricing adds `12` gas per zero byte, which is typically zero to two bytes, and for a leanSPHINCS proof frame about 28 of its 5682 proof bytes.

Alternatives considered:

- Requiring custom verifiers to reject unused bytes. This leaves the payer's safety to every user-deployed verifier.
- Committing to a hash of the elided bytes. For a proof over the canonical signature hash, this reintroduces the circularity that eliding them avoids. For a proof of an explicit `msg`, the length already fixes the charge, and the bytes need no commitment ([Unsigned proof bytes](#unsigned-proof-bytes)).
- A signed transaction-level gas limit. This bounds the payer's exposure, but bytes can still be padded up to the limit, and a signer of the canonical signature hash would have to choose a loose limit to accommodate proofs added after it signs. Committing to lengths requires each length to be known up front instead, which fixed-length schemes satisfy trivially and variable-length schemes satisfy by padding.

### Unsigned proof bytes

A proof over an explicit `msg`, such as a signature that the transaction relies on during execution rather than for its validation, could be committed to, but the commitment would pin only which valid proof the transaction carries:

- The canonical signature hash covers the claim, so which `key` authorized which `msg` under which verifier cannot change.
- Only the verifier reads the proof, and it can only accept or reject it: it is pure, uses its own access sets, and its frame is charged its full limit ([Pure verification](#pure-verification)). Replacing a valid proof with another valid proof of the same claim and length therefore changes neither what other frames execute nor what the transaction costs.
- Other code that needs a signature's bytes cannot read them from a proof frame, committed or not; it takes them from the `data` of a non-proof frame, which the canonical signature hash covers.

Leaving proof bytes unsigned also keeps signing unordered: a sponsor can sign an explicit message after the sender signs the canonical signature hash. Replacing a proof changes the [transaction hash](#transaction-hash), which no signature in the transaction covers, and can change the precompiles its contract verifier calls, which the block access list records. A proof over the canonical signature hash, which cannot be committed to, can be replaced the same way ([Proof Malleability](#proof-malleability)).

This departs from transactions today, whose signing hash covers every signature they carry in calldata. Code should rely on the claims a transaction proves, never on which proof it carries.

### leanSPHINCS signatures

leanSPHINCS gives frame transactions a post-quantum scheme that the protocol validates itself. It is stateless: unlike a stateful hash-based scheme, its signer keeps no index whose reuse would break the key, so one key can sign from several devices and be restored from a backup. Its verification hashes only with Keccak-256, which every client already implements.

The key of a `LEANSPHINCS_VERIFIER` claim is the Keccak-256 hash of the public key. The public key is 36 bytes and does not fit the 32-byte `key`. The full hash binds the claim to the public key with 256 bits, where an address would reduce the binding to 160, and `HASCLAIM` takes it as one word, so an account can store it and test for it directly. The verifier needs the public key itself, so the proof carries it before the signature. The scheme signs messages of 36 bytes, so the verifier extends `msg` with four zero bytes.

Verification takes a constant 830 Keccak-f[1600] permutations, whatever the message and signature: 829 for the signature and one for the hash of the public key. The gas cost charges each 136-byte permutation 25.5 gas, the rate of 6 gas per 32-byte word at which `KECCAK256` (`0x20`) hashes, and rounds the resulting 21,165 gas up to 21,200.

### Proof frames instead of a signature list

A transaction could carry its signatures in a separate list of `[scheme, signer, msg, signature]` entries, validated before any frame executes. Proof frames provide the same inputs without a second list and also cover bespoke signature schemes and proof systems such as STARKs:

| Signature list                                 | Proof frames                                                 |
|------------------------------------------------|--------------------------------------------------------------|
| `scheme` byte                                  | verifier at `target`: a protocol verifier or any contract    |
| `signer`, defaulting to `tx.sender`            | `key`, a 32-byte word given explicitly                       |
| `msg`, empty for the canonical signature hash  | `msg`, zero for the canonical signature hash                 |
| `signature`, elided when `msg` is empty        | `proof`, always elided                                       |
| validated before any frame executes            | proof frames precede all other frames                        |
| `ARBITRARY` entries, verified by account code   | a contract verifier, run in the pure context                 |
| entry metadata read by entry index             | `HASCLAIM`, tested by verifier, key, and message             |
| default code checks the entry at index 0 or 1  | default code tests for its account's claim                   |

The verifier is named by its address rather than by a scheme number, so supporting a new signature scheme or proof system does not change the transaction format: it is a contract any account can target, or a protocol verifier that a network upgrade adds. Ordering, gas limits, receipts, and the `MAX_FRAMES` bound come from the frame machinery, and verification is metered like any other execution.

A verifier receives the claimed key and checks the proof against it, as a signature verification function receives a public key, and the protocol reads only whether the verifier succeeds. Having each verifier return the key its proof authenticates, for the protocol to compare, would only constrain a verifier already trusted with the rest of the check, and would cost a scheme without key recovery, like leanSPHINCS, a copy of its key in every proof.

Authorization that depends on state follows the same pattern: a proof frame verifies the signature, and `VERIFY` code tests for a claim whose verifier, key, and message match state, such as the keys an account accepts. A contract that signs for an account can do the same, testing its owners' claims with `HASCLAIM` when the account's `VERIFY` code calls it. `HASCLAIM` tests a whole claim rather than reading one by frame index, so every test names its verifier and the message the verifier checked: a test for a signature over the transaction passes `TXPARAM(0x08)`, and a zero operand, such as an unset variable, is not read as the canonical signature hash. Code cannot read a key by index. It tests the keys it stores, or takes a candidate key from the `VERIFY` frame's `data`, which the canonical signature hash covers, and checks that the key is authorized.

Proof frames precede all other frames so that every claim is settled before any code tests for it. A claim that does not hold invalidates the transaction, as a failing `VERIFY` frame does, and because the validation prefix always contains the proof frames, the mempool bounds their work together.

Proof frames could instead appear anywhere, each claim becoming testable once its frame executes. Since verification is pure, a proof's position would only matter if the proof could fail without invalidating the transaction, and such a proof is an ordinary call to a contract verifier, which a `SENDER` or `DEFAULT` frame can already make and which no aggregate can stand in for.

Beyond its verification, a proof frame costs `FRAME_TX_PER_FRAME_COST` plus the verifier's account access. For a protocol verifier the access is warm, for a total of 575 gas. For a contract verifier the access is cold, for a total of 3,475 gas when [EIP-8038](./eip-8038.md) is active. The secp256k1 protocol verifier charges what `ECRECOVER` charges, 200 gas more than the signature list did. A proof frame's encoding adds the 20-byte verifier address and a 64-byte claim, where a signature entry could leave the signer and message empty.

### Claim-only protocol verifiers

Protocol verifiers are claim-only addresses rather than precompiles that any contract can call:

1. A post-quantum signature that a contract verifies from its calldata cannot be aggregated. Claim-only, every leanSPHINCS verification goes through a proof frame, which an aggregate can stand in for.
2. Contracts cannot use them as a cheaper route to the computation of `ECRECOVER`, so the pricing of that precompile can change on its own.
3. A protocol verifier added later can add a dependency that the block's aggregate proof must cover. A call from EVM code adds no such dependency, so it could not be checked.

EVM code that needs a signature checked requires a proof frame and tests its claim with `HASCLAIM`.

### Pure verification

Executed as a `STATICCALL`, a verifier could read storage, balances, the block, and the transaction, so a claim could hold in one block and fail in the next, and a single state change could invalidate every pending transaction relying on one verifier. In the pure context, a verifier instead computes a function of its input, `key || msg || proof`, and its gas limit, using only its own code and the precompiles. Contract code cannot change once deployed ([EIP-6780](./eip-6780.md)), and a delegated account, whose code can, cannot be a verifier, so the function is fixed. When [EIP-8298](./eip-8298.md) is active, a contract whose code contains a `SETCODEFROM` instruction can adopt other code for later frames and transactions, so only a verifier whose code contains none computes a fixed function. A claim can then be checked wherever the verifier's code, the frame, and the proof are available, whether before execution, in a later block, or inside an aggregate proof, with no other context to reconstruct. Policy that does depend on state, such as which keys an account accepts or which root a proof must commit to, belongs to the frame that tests for the claim with `HASCLAIM`.

Among calls, only `STATICCALL` to a precompile remains. `CALL` and `DELEGATECALL` add nothing on a precompile, and `CALLCODE` may send value even in static execution ([EIP-214](./eip-214.md)), so whether it succeeds would reveal whether the verifier's balance covers that value.

The gas limit is the one input besides `key || msg || proof` that metered execution cannot avoid, and a verifier may observe it, through `GAS` or through a precompile call that runs short of gas. Its result is no less fixed for that, since the limit is part of the signed frame. Calls therefore keep their ordinary semantics, so a failed precompile call returns failure and consumes the gas passed to it whatever the cause, and clients need not agree on why it failed. An aggregate that proves a verifier's execution proves it under the frame's limit.

A proof could still affect the rest of the transaction through the gas its verifier consumes and the accounts it warms. Charging the full execution limit removes the first effect, and the frame's own access sets remove the second.

The cost of this isolation is that a verifier is a single contract that can call only precompiles. It cannot use libraries or other contract verifiers, and it must fit within the contract size limit; a scheme that does not fit belongs in a protocol verifier.

### Aggregation

Other frames can test which claims the transaction proves and read a proof frame's data length, but cannot read its proof. Its verifier is pure, uses its own access sets, and the frame is charged its full limit. A proof can therefore move out of the transaction without changing what was signed or how the transaction executes, as long as its claim is still proved and its length is retained.

This is the dependency that [EIP-8288](./eip-8288.md) aggregates: for a signature, its `(scheme, data_hash, verification_key_hash)` triple is a proof frame's `(verifier, msg, key)`, down to the zero `data_hash` that stands for the canonical signature hash. A later EIP can therefore let the protocol strip a proof if the block's aggregate proof covers the claim and the frame's limit covers its verifier's cost.

To reconstruct the [transaction hash](#transaction-hash), the digest of a stripped proof takes the same place in `witness_hash` as the digest computed from its bytes. The aggregate must bind that digest to a valid proof of the declared length for that frame. Proving only the claim would let a block producer substitute an arbitrary digest and change the transaction hash. This EIP does not define a stripped transaction encoding.

A contract verifier's proof cannot leave while validators execute the contract, which reads its proof as calldata. This holds even when the contract calls a precompile to verify the polynomial commitment openings of a STARK: the openings are still the contract's calldata. To omit that whole proof, an aggregate would have to prove its whole verification.

A protocol verifier can split the work instead. The EIP that defines it also defines the dependency its proof frames add, which need not be the claim itself. A verifier for polynomial commitment openings, for example, can run a contract in the pure context on the proof to derive the statement that the aggregate must cover. That part of the proof stays in the transaction, and the openings never enter it.

### Non-EVM verifiers

The pure context is defined by what a verifier computes rather than by the EVM, so a later EIP could let a verifier's code be a program for another instruction set, such as RISC-V, that is cheaper to prove with a STARK. Such code would need a new `0xEF`-prefixed format, which [EIP-3541](./eip-3541.md) keeps from being deployed today, and because a proof frame whose verifier code begins with `0xEF` cannot succeed under this EIP, adding one changes no valid transaction. If those proofs were always aggregated, validating a block would never run the program, and consensus clients would need no second virtual machine.

### `APPROVE` calling convention

Originally `APPROVE` was meant to extend the space of return statuses from 0 and 1 today to 0 to 4. However, this would mean smart accounts deployed today would not be able to modify their contract code to return with a different value at the top level. For this reason, we've chosen behavior above: `APPROVE` terminates the executing frame successfully like `RETURN`, but it actually updates the transaction scoped values `sender_approved` and `payer` during execution. It is still required that only the sender can toggle the `sender_approved` to `true`. Only the frame's resolved target can call `APPROVE` generally, because it can allow the transaction pool and other frames to better reason about `VERIFY` mode frames.

Because `DELEGATECALL` preserves `ADDRESS`, code executed via `DELEGATECALL` from the resolved target may also execute `APPROVE` successfully. Contracts that rely on `APPROVE` should therefore treat delegatecalled libraries as fully trusted.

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

### Per-frame cost

Each frame incurs a fixed CALL execution-context overhead (100) plus `G_log` (375) for the receipt sub-entry it produces, giving `FRAME_TX_PER_FRAME_COST = 475`. The execution-context component covers context setup, mode dispatch, and the two-pool gas accounting at the frame boundary, analogous to the fixed overhead of a CALL. The `G_log` component covers the `[status, gas_used, logs]` receipt sub-entry that each frame adds to the transaction receipt, which must be serialized, hashed into the receipt trie, and proven by ZK-EVM implementations. Cold/warm access costs for the frame's target account are charged within the frame's own `limits.execution` through the normal EVM warm/cold accounting, not through the per-frame cost.

### Frame entry access charge

The resolved target's warm/cold access is charged at frame entry, before the balance check and before dispatch, because resolving the target's code — the read the charge prices — is what dispatch is. Charging at entry makes the cost uniform across dispatch outcomes: a frame pays the same access whether its target carries contract code, an [EIP-7702](./eip-7702.md) delegation, or no code at all. This follows the same principle as the expiry verifier frame, which consumes gas according to normal EVM execution rules even when clients evaluate it directly: protocol-defined evaluation is an optimization, never a pricing change. It also keeps sponsorship neutral: a code-less payer approving through the default code and a contract payer approving through its own code price identically, and the payer needs no separate warming rule, since the payer is always the executing frame's resolved target. The intrinsic cost's payer-settlement component covers the settlement balance writes — the escrow and the refund — not the payer's first account touch, which is this charge.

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

The amount collected on approval, `max_cost`, is that worst case plus the largest tip the budget allows, rather than the full `max_fee`. A payer therefore never locks more ETH than the transaction can be charged in that block. Because `max_cost` depends on the base fees of the including block, mempool reservations use `max_fee`, its upper bound across blocks.

The tip remains `max_priority_fee_per_gas`, so it scales with the gas actually used. With no per-gas fee cap, the tip cannot be limited to `max_fee_per_gas - base_fee_per_gas` per gas as under EIP-1559. It is bounded instead by `max_priority_fee_per_gas * gas_used` and by what remains of the budget after base fees. A transaction that uses less than `max_gas` can therefore pay its full requested tip where an EIP-1559 transaction with equivalent limits would have its tip reduced by a rising base fee, since the unused gas headroom backs the tip. The tip per gas never exceeds what the user specified, and the total payment remains capped by `max_fee`.

### Floor over frames

The number of frames is chosen by the sender, and so are each frame's `target`, `limits` and `value`, so the floor must cover every byte of a frame, not only its `data`. A `SENDER` frame with empty `data`, `tx.sender` as explicit target and a 32-byte `value` encodes to 62 bytes. It owes no `TX_VALUE_COST`, and with a zero execution limit it halts at its entry access charge, so it costs `FRAME_TX_PER_FRAME_COST` alone, under 8 gas per byte. Non-zero `limits` add a few bytes more at no cost, since unused budgets are refunded. Pricing only `data` at the floor would let a transaction filled with such frames up to `MAX_FRAMES` reach about 12 gas per byte with `FRAME_TX_INTRINSIC_COST` and the proof and `VERIFY` frames that approve it included, roughly five times the bytes the [EIP-7976](./eip-7976.md) floor is meant to allow. Charging the encoded length of each frame at `FLOOR_GAS_PER_BYTE`, the rate [EIP-7981](./eip-7981.md) applies to access-list addresses and storage keys, keeps the bytes-per-block bound independent of how a transaction splits its bytes between `data` and the other frame fields. The bytes outside the frames, which are the outer fields and the list headers, stay below 150 for a transaction without blobs, fewer than the 187 that `FRAME_TX_INTRINSIC_COST` pays for at that rate. Blob versioned hashes are not counted, as for the blob transactions of [EIP-4844](./eip-4844.md). They add at most 199 bytes under the limit of 6 blobs per transaction of [EIP-7594](./eip-7594.md), and pricing them is left to [EIP-8131](./eip-8131.md), for all transaction types alike.

`FRAME_TX_PER_FRAME_COST` and `TX_VALUE_COST` are not part of the floor. They price work, not bytes, as the per-authorization charges that [EIP-2780](./eip-2780.md) keeps out of the floor's base do. With every frame byte at the floor rate, adding them would also make a simple transfer pay the floor every time.

### Cross-frame state-gas refills

EIP-8037's refill conditions are transaction-scoped and so a slot's *original value* is its value at transaction start. Only one refill can cross a frame boundary, an `SSTORE` clearing a slot that an earlier frame created. `SELFDESTRUCT` carries no refill under EIP-8037, even for contracts created earlier in the transaction ([EIP-6780](./eip-6780.md)), and account creation and code-deposit charges are only undone by rolling back the frame that made them.

Crediting a cross-frame refill to the executing frame would hand it budget it never declared. Dropping the refill would overcharge common patterns like approve-and-swap and cause `block_state_gas_used` to overstate real state growth, which the `CPSB` derivation depends on. Reducing the owning frame's `gas_used.state` avoids both. The payer is made whole at settlement, receipts sum to the transaction's net state gas, and no frame gains spendable budget. Since receipt mutations are journaled with the state changes that cause them, atomic-batch unrolls reverse them automatically.

### Intrinsic cost decomposition

`FRAME_TX_INTRINSIC_COST` is [EIP-2780](./eip-2780.md)'s `TX_BASE_COST`, which prices one ECDSA recovery, the sender's account access and write, and inclusion of the transaction's bytes in a block. Frame transactions price signature recovery in proof frames, so the recovery component instead covers payer settlement, which standard transactions do not price separately. Like EIP-2780 and [EIP-8038](./eip-8038.md), these values are provisional benchmark targets.

Value-bearing frames are charged `TX_VALUE_COST` for the recipient balance write and transfer log, as EIP-2780 charges top-level transfers. The charge is static because `value` and `target` are transaction fields. Frame targets do not pay EIP-2780's unconditional cold-rate recipient touch. Frames behave like internal calls, which stay on the [EIP-2929](./eip-2929.md) warm/cold model, and a transaction repeatedly targeting the same account would otherwise overpay.

EIP-2780's split between intrinsic and runtime gas carries over. Intrinsic gas is state-independent and decides validity. Every state-dependent charge, including frame-entry account creation and sender creation by `APPROVE`, is metered inside a frame's `limits.state`. Exhausting it halts the current call frame. After approval the transaction is still included and pays for the gas consumed, while a failed `VERIFY` frame invalidates the transaction as usual.

### Transaction execution gas cap

[EIP-7825](./eip-7825.md) caps the transaction's full execution budget: `frame_tx_intrinsic_gas` plus the sum of all `limits.execution` values must not exceed `TX_MAX_GAS_LIMIT`, and the calldata floor is checked against the same cap. State gas is excluded, bounded only by the encoding limit and block state-gas capacity, matching EIP-8037.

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

Under [EIP-7851](./eip-7851.md), an account turns ECDSA off by running `SETSELFDELEGATE` from delegated code: its key can then no longer send transactions of other types or sign [EIP-7702](./eip-7702.md) authorizations. Claims at `SECP256K1_VERIFIER` are not affected ([Accounts After Set-delegate](#accounts-after-set-delegate)). An account without code has no delegation to run it from, and a frame transaction carries no authorization list to set one. The set-delegate operation closes this gap: the default code writes the ECDSA-disabled delegation for the sender. It is specified here and not as a case of `SETSELFDELEGATE`, since an account without code executes no instruction. The ECDSA key authorizes it: the operation requires a secp256k1 claim of the sender over the transaction's signature hash, which covers all frames.

The operation tests this claim itself and does not infer it from the sender's approval. Under this specification the two coincide: an account without code can only have approved through the default code, which requires the same claim. They would no longer coincide if a later change let an account's code be removed within a transaction. An account could then approve through its own code, clear it, and reach the default code in a later frame although its ECDSA key never signed.

The operation makes one write that no contract code can make: the first delegation of an account without code. Nothing else about delegated accounts changes, and a later change of the delegate is up to the wallet, through `SETSELFDELEGATE`.

The operation does not require that the wallet is set up, as a `SETSELFDELEGATE` that a wallet executes does not. The sender should set `ATOMIC_BATCH_FLAG` on the frame and follow it with a call to the account. That call already runs the wallet, which can test a proof of its new key with `HASCLAIM` and store the key. If the call fails, the write is reverted with the batch and ECDSA stays on.

The operation accepts every non-zero `delegate`, as `SETSELFDELEGATE` and an EIP-7702 authorization do, so that an account without code can do what a delegated account can. A following call does not show that `delegate` holds code, since a call to an account without code succeeds. The software that builds the transaction has to check it.

The operation charges `SETSELFDELEGATE_WRITE_GAS`, which `SETSELFDELEGATE` charges for the same write, so that a repricing covers both. It does not charge that instruction's access cost, since the frame's entry charge already covers the access of `tx.sender`. The indicator is new state, so the operation also charges the state gas that an EIP-7702 authorization pays when it first sets one.

`frame.data` is not ABI-encoded, like the data of an [expiry verifier frame](#expiry-verifier-frame). `SET_DELEGATE_SELECTOR` is the first four bytes of `keccak256("setDelegate(address)")`. It keeps the operation apart from a call of the account to itself with other data, which succeeds as a call to empty code.

### Non-canonical paymasters in the mempool

The primary use case for non-canonical paymasters is to enable users to pay gas with a dedicated "gas account," so that their other accounts can transact without holding any ETH. For example, a user might have a single account that holds some ETH, while other accounts only hold stablecoins and NFTs, and they can transact freely with these other accounts while using the gas account as the paymaster.

Note that users can use any EOA as a paymaster thanks to the [default code](#default-code).

### Examples

#### Example 1: Simple Transaction

| Frame | Mode   | Caller      | Flags                         | Target             | Value | Data             |
| ----- | ------ | ----------- | ----------------------------- | ------------------ | ----- | ---------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_SCOPE_NONE            | SECP256K1_VERIFIER | 0     | Sender signature |
| 1     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Null (sender)      | 0     | Empty            |
| 2     | SENDER | Sender      | APPROVE_SCOPE_NONE            | Target             | 0     | Call data        |

Frame 0 proves the sender's signature over the canonical signature hash, with the sender's address as `key` and a zero `msg`. Frame 1 checks that claim and calls `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)` to approve both payment and execution. Frame 2 executes and exits normally via `RETURN`.

The mempool can process this transaction with the following static validation and call:

- Verify that frame 0 is a `PROOF` frame and frame 1 is a `VERIFY` frame.
- Verify that the calls of frames 0 and 1 succeed, and do not violate the mempool rules (similar to [ERC-7562](./eip-7562.md)).

#### Example 1a: Simple ETH transfer

| Frame | Mode   | Caller      | Flags                         | Target             | Value  | Data             |
| ----- | ------ | ----------- | ----------------------------- | ------------------ | ------ | ---------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_SCOPE_NONE            | SECP256K1_VERIFIER | 0      | Sender signature |
| 1     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Null (sender)      | 0      | Empty            |
| 2     | SENDER | Sender      | APPROVE_SCOPE_NONE            | Destination        | Amount | Empty            |

A simple transfer is performed by setting the `SENDER` frame target to the destination account and the frame `value` to the transfer amount. Validation and execution need separate frames for mempool compatibility, since the validation phase of the transaction has to be static.

#### Example 1b: Simple account deployment

| Frame | Mode    | Caller      | Flags                         | Target        | Value  | Data           |
| ----- | ------- | ----------- | ----------------------------- | ------------- | ------ | -------------- |
| 0     | PROOF   | ENTRY_POINT | APPROVE_SCOPE_NONE            | Verifier      | 0      | Sender proof   |
| 1     | DEFAULT | ENTRY_POINT | APPROVE_SCOPE_NONE            | Deployer      | 0      | Initcode, Salt |
| 2     | VERIFY  | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Null (sender) | 0      | Empty          |
| 3     | SENDER  | Sender      | APPROVE_SCOPE_NONE            | Destination   | Amount | Empty          |

This example illustrates the initial deployment flow for a smart account at the `sender` address. Since the address needs to have code in order to validate the transaction, the transaction must deploy the code before verification. The proof frame executes before the deployment, so its verifier is a protocol verifier or another existing contract, not the new account.

The deploy frame would call the [EIP-7997](./eip-7997.md) deterministic factory predeploy. The deployer determines the address in a deterministic way from the salt and initcode. However, since the transaction sender is not authenticated at this point, the user must choose an initcode which is safe to deploy by anyone.

#### Example 1c: Moving an account without code to a wallet

| Frame | Mode   | Caller      | Flags                         | Target               | Value | Data                            |
| ----- | ------ | ----------- | ----------------------------- | -------------------- | ----- | ------------------------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_SCOPE_NONE            | SECP256K1_VERIFIER   | 0     | Sender signature                |
| 1     | PROOF  | ENTRY_POINT | APPROVE_SCOPE_NONE            | LEANSPHINCS_VERIFIER | 0     | New key, public key, signature  |
| 2     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Null (sender)        | 0     | Empty                           |
| 3     | SENDER | Sender      | ATOMIC_BATCH_FLAG             | Null (sender)        | 0     | SET_DELEGATE_SELECTOR, delegate |
| 4     | SENDER | Sender      | APPROVE_SCOPE_NONE            | Null (sender)        | 0     | Call that sets up the wallet    |

An account without code moves to a wallet and turns ECDSA off with the [set-delegate operation](#set-delegate-operation). Frame 2 runs the default code, which approves on the claim of frame 0. Frame 3 delegates the account to the wallet at `delegate`. Frame 4 already runs the wallet: it tests the claim of frame 1 with `HASCLAIM` and stores the new key. Frames 3 and 4 form an atomic batch: if frame 4 fails, the delegation of frame 3 is undone. Later transactions carry only a proof of the new key.

#### Example 2: Atomic Approve + Swap

| Frame | Mode   | Caller      | Flags                         | Target             | Value | Data                 |
| ----- | ------ | ----------- | ----------------------------- | ------------------ | ----- | -------------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_SCOPE_NONE            | SECP256K1_VERIFIER | 0     | Sender signature     |
| 1     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Null (sender)      | 0     | Empty                |
| 2     | SENDER | Sender      | ATOMIC_BATCH_FLAG             | ERC-20             | 0     | approve(DEX, amount) |
| 3     | SENDER | Sender      | APPROVE_SCOPE_NONE            | DEX                | 0     | swap(...)            |

Frame 1 checks the claim of frame 0 and calls `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)`. Frames 2 and 3 form an atomic batch: if the swap in frame 3 reverts, the ERC-20 approval from frame 2 is also reverted, preventing the account from being left with a dangling approval.

#### Example 3: Sponsored Transaction (Fee Payment in ERC-20)

| Frame | Mode    | Caller      | Flags              | Target             | Value | Data                   |
| ----- | ------- | ----------- | ------------------ | ------------------ | ----- | ---------------------- |
| 0     | PROOF   | ENTRY_POINT | APPROVE_SCOPE_NONE | SECP256K1_VERIFIER | 0     | Sender signature       |
| 1     | VERIFY  | ENTRY_POINT | APPROVE_EXECUTION  | Null (sender)      | 0     | Empty                  |
| 2     | VERIFY  | ENTRY_POINT | APPROVE_PAYMENT    | Sponsor            | 0     | Sponsor data           |
| 3     | SENDER  | Sender      | APPROVE_SCOPE_NONE | ERC-20             | 0     | transfer(Sponsor,fees) |
| 4     | SENDER  | Sender      | APPROVE_SCOPE_NONE | Target addr        | 0     | Call data              |
| 5     | DEFAULT | ENTRY_POINT | APPROVE_SCOPE_NONE | Sponsor            | 0     | Post op call           |

- Frame 0: Proves the sender's signature over the canonical signature hash.
- Frame 1: Checks the claim of frame 0 and calls `APPROVE(APPROVE_EXECUTION)` to authorize execution from sender.
- Frame 2: Checks claims with `HASCLAIM` if needed, and checks that the next frame is an ERC-20 send of the right size to the sponsor. Calls `APPROVE(APPROVE_PAYMENT)` to authorize payment.
- Frame 3: Sends tokens to sponsor.
- Frame 4: User's intended call.
- Frame 5 (optional): Check unpaid gas, refund tokens, possibly convert tokens to ETH on an AMM.

Note: to be included in the public mempool under the current model, sponsors must accept some risk of frontrunning by the sponsee who can zero out their ERC-20 balance before the sponsored transaction lands on-chain.

#### Example 4: Post-Quantum Account with an Application Proof

| Frame | Mode   | Caller      | Flags                         | Target               | Value | Data                       |
| ----- | ------ | ----------- | ----------------------------- | -------------------- | ----- | -------------------------- |
| 0     | PROOF  | ENTRY_POINT | APPROVE_SCOPE_NONE            | LEANSPHINCS_VERIFIER | 0     | Key, public key, signature |
| 1     | PROOF  | ENTRY_POINT | APPROVE_SCOPE_NONE            | STARK verifier       | 0     | Program, input hash, STARK |
| 2     | VERIFY | ENTRY_POINT | APPROVE_EXECUTION_AND_PAYMENT | Null (sender)        | 0     | Empty                      |
| 3     | SENDER | Sender      | APPROVE_SCOPE_NONE            | Application          | 0     | Call data                  |

Frame 0 proves a leanSPHINCS signature over the canonical signature hash, with the hash of the account's public key as `key`. Frame 1 proves an application claim with a STARK: its `key` identifies the proven program and its `msg` commits to the public inputs. The signature of frame 0 covers this claim, though not the STARK itself. Frame 2 checks the claim of frame 0 against the key the account stores, then approves:

```text
require(HASCLAIM(LEANSPHINCS_VERIFIER, stored_key, TXPARAM(0x08)))   // canonical signature hash
APPROVE(APPROVE_EXECUTION_AND_PAYMENT)
```

Frame 3 calls the application, which checks the claim of frame 1 without ever seeing the STARK:

```text
require(HASCLAIM(TRUSTED_STARK_VERIFIER, PROGRAM, keccak256(public_inputs)))
```

A STARK verified by a contract typically needs more than `MAX_VERIFY_GAS`, so this transaction is valid but not eligible for the public mempool. Every validator executes that contract, so the STARK stays in the transaction; it could leave only if a protocol verifier whose claims an aggregate proof covers replaced the contract, as described in [Aggregation](#aggregation).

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
| Frames wrapper                    | 1     |
| Proof frame: mode                 | 1     |
| Proof frame: flags                | 1     |
| Proof frame: target               | 20    |
| Proof frame: execution gas        | 2     |
| Proof frame: state gas            | 1     |
| Proof frame: value                | 1     |
| Proof frame: data                 | 129   |
| Sender validation frame: mode     | 1     |
| Sender validation frame: flags    | 1     |
| Sender validation frame: target   | 1     |
| Sender validation frame: execution gas      | 2     |
| Sender validation frame: state gas | 1    |
| Sender validation frame: value    | 1     |
| Sender validation frame: data     | 0     |
| Execution frame: mode             | 1     |
| Execution frame: flags            | 1     |
| Execution frame: target           | 20    |
| Execution frame: execution gas              | 1     |
| Execution frame: state gas        | 3     |
| Execution frame: value            | 5     |
| Execution frame: data             | 0     |
| **Total**                         | 230   |

Notes: Nonce assumes < 65536 prior sends. Max priority fee assumes < 1099 gwei. Max fee assumes a total budget below `2**56` wei (about 0.072 ETH). Validation frame target is 1 byte because target is `tx.sender`. Validation gas assumes <= 65,536 gas. Validation frame value is zero. Execution frame target is encoded directly as the destination address. Execution frame value assumes a compact 5-byte encoding. The execution frame data is empty for a plain ETH transfer. The proof frame targets `SECP256K1_VERIFIER` with 3,100 execution gas, and its data is the sender's address left-padded to 32 bytes, a zero `msg`, and a 65-byte ECDSA signature. Blob fields assume no blobs (empty list). State gas limits are zero, assuming the destination exists; a transfer that creates a new account instead requires a `STATE_BYTES_PER_NEW_ACCOUNT × CPSB = 183,600` state gas budget on the execution frame (three additional bytes).

Compared with an EIP-1559 transaction, the extra overhead is mainly the need to specify the sender, the proof frame's verifier and claim, and the per-frame wrappers explicitly.

**First transaction from an account (add deployment frame):**

| Field                      | Bytes |
| -------------------------- | ----- |
| Deployment frame: mode     | 1     |
| Deployment frame: flags    | 1     |
| Deployment frame: target   | 20    |
| Deployment frame: execution gas      | 3     |
| Deployment frame: state gas | 3    |
| Deployment frame: value    | 1     |
| Deployment frame: data     | 100   |
| **Total additional**       | 129   |

Notes: Gas assumes cost < 2^24. State gas covers account creation plus a proxy-sized code deposit (< 2^24). Calldata assumes small proxy.

**Trustless pay-with-ERC-20 sponsor (add these frames):**

| Field                                | Bytes |
| ------------------------------------ | ----- |
| Sponsor validation frame: mode       | 1     |
| Sponsor validation frame: flags      | 1     |
| Sponsor validation frame: target     | 20    |
| Sponsor validation frame: execution gas        | 3     |
| Sponsor validation frame: state gas  | 1     |
| Sponsor validation frame: value      | 1     |
| Sponsor validation frame: calldata   | 0     |
| Send to sponsor frame: mode          | 1     |
| Send to sponsor frame: flags         | 1     |
| Send to sponsor frame: target        | 20    |
| Send to sponsor frame: execution gas           | 3     |
| Send to sponsor frame: state gas     | 1     |
| Send to sponsor frame: value         | 1     |
| Send to sponsor frame: calldata      | 68    |
| Sponsor post op frame: mode          | 2     |
| Sponsor post op frame: flags         | 1     |
| Sponsor post op frame: target        | 20    |
| Sponsor post op frame: execution gas           | 3     |
| Sponsor post op frame: state gas     | 1     |
| Sponsor post op frame: value         | 1     |
| Sponsor post op frame: calldata      | 0     |
| **Total additional**                 | 150   |

Notes: Sponsor can read info from other fields. ERC-20 transfer call is 68 bytes. State gas fields assume no new storage slots are created; an ERC-20 transfer into a fresh balance slot requires a 97,920 state gas budget (three additional bytes).

There is some inefficiency in the sponsor case, because the same sponsor address must appear in three places (sponsor validation, send to sponsor inside ERC-20 calldata, post op frame), and the ABI is inefficient (~12 + 24 bytes wasted on zeroes). This is difficult to mitigate in a "clean" way, because one of the duplicates is inside the ERC-20 call, "opaque" to the protocol. However, it is much less inefficient than [ERC-4337](./eip-4337.md), because not all of the data takes the hit of the 32-byte-per-field ABI overhead.


### Blob support

Blobs are optional for frame transactions because `FRAME_TX_TYPE` is a general-purpose transaction type, unlike [EIP-4844](./eip-4844.md) transactions which exist only to carry blobs. The networking wrapper is reused from [EIP-7594](./eip-7594.md) unchanged so that existing blob pool handling and future data availability sampling changes apply to frame transactions uniformly.

## Backwards Compatibility

The `ORIGIN` opcode behavior changes for frame transactions, returning the frame's caller rather than the traditional transaction origin. This is consistent with the precedent set by EIP-7702, which already modified `ORIGIN` semantics. Contracts that rely on `ORIGIN = CALLER` for security checks (a discouraged pattern) may behave differently under frame transactions.

The `GASPRICE` opcode returns a lower bound on the price per gas for frame transactions, as defined in [Fee budget](#fee-budget), since the tip per gas depends on `gas_used`. It is exact whenever `max_fee` covers the full tip. Contracts that reimburse `gas * GASPRICE` may refund slightly less than the gas paid.

Wallets and gas estimators must produce two-dimensional, per-frame gas estimates: each frame's `limits.execution` covers its execution gas and its `limits.state` covers its state gas, and neither budget can borrow from the other or from other frames. Under-provisioned state gas halts a frame exactly like out-of-gas. Over-provisioned budgets are refunded at settlement, except a proof frame's execution budget, which is charged in full, and every budget raises `required_max_fee`, and with it both the minimum valid `max_fee` and the up-front `max_cost` collected from the payer. When the calldata floor binds, `gas_used` is `calldata_floor_gas + tx_state_gas`, so fee estimation for data-heavy transactions must add the state dimension on top of the floor rather than assuming EIP-7976's transaction-total floor.

Wallets set one `max_fee` budget rather than per-gas caps: the expected cost `max_gas * base_fee_per_gas + blob_gas * blob_base_fee`, plus the intended tip, plus a single buffer for base-fee movement across all resources before inclusion.

## Test Cases

The [transaction hash vectors](../assets/eip-8141/transaction-hash-vectors.json) give the full typed transaction, its signature hash, the ordered proof digests, the witness hash, and the identifying hash. The mixed-proof vector also gives the signing preimage and the inputs for reconstructing the same identifying hash with one proof available only by its digest. These vectors test hashing, not proof validity.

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

If a transaction uses a `deploy` frame, that frame executes before the sender is authenticated. An observer can front-run the same deterministic deployment and cause the `deploy` frame to fail because code is already present at `tx.sender`. Accordingly, the deploy frame's calldata (and any initcode it carries) must be safe to submit by any party, and wallets should expect resubmission without the `deploy` frame once deployment has already occurred.

#### Explicit Sender State-Read Amplification

Because `tx.sender` is explicit in the transaction envelope, an attacker can submit many invalid frame transactions that name arbitrary sender addresses and force nodes to read sender state, including the nonce check required before execution. Public mempool implementations should therefore perform all available structural and stateless checks before sender-state access and should consider peer-level rate limiting or other DoS mitigations for repeated invalid transactions that vary `tx.sender`.

#### Cross-frame Data Visibility During Validation

`FRAMEPARAM`, `FRAMEDATALOAD`, and `FRAMEDATACOPY` allow validation code to inspect other frames, including later `SENDER` frames and their `value`s. Paymasters and other `VERIFY` frames can observe user operation parameters before approval and may condition their behavior on that information.

#### Proof Malleability

The canonical signature hash commits to the claim of a proof frame and the length of its proof, but not to the proof's bytes ([Unsigned proof bytes](#unsigned-proof-bytes)). Anyone relaying the transaction can replace a proof with another valid proof of the same claim and length without changing `TXPARAM(0x08)`, the intrinsic gas, or the charge for the proof frame. The [transaction hash](#transaction-hash) changes because it binds the replacement's digest; stripping the original proof while retaining its authenticated digest does not change it. The protocol verifiers accept one encoding per signature, and only the holder of the secret key can produce another valid signature. Contract verifiers should enforce canonical encodings and reject unused bytes. For proof systems such as STARKs, which admit many valid proofs of one claim, the transaction hash is malleable by design.

##### Mitigations

Node implementations should consider restricting which opcodes and storage slots validation frames can access, similar to ERC-7562. This isolates transactions from each other and limits mass invalidation vectors.

It's recommended that to *validate* the transaction, a specific frame structure is enforced and the amount of gas that is expended executing the validation phase must be limited. Once the validation prefix reaches payer approval via `APPROVE(APPROVE_PAYMENT)` or `APPROVE(APPROVE_EXECUTION_AND_PAYMENT)`, the transaction can be included in the mempool and propagated to peers safely.

For deployment of the sender account in the first frame, the mempool enforces deploy-frame determinism via the validation trace rules. Any contract may be used as `frame.target`, provided the frame's execution satisfies those rules — notably, it must not read mutable state outside `tx.sender` or maintain per-deploy factory storage (counters, reentrancy flags, etc.), so that the deployment result is independent of chain state. Factories deployed via the [EIP-7997](./eip-7997.md) deterministic factory predeploy are the canonical choice for acquiring a cross-chain-stable factory address.

In general, it can be assumed that handling of frame transactions imposes similar restrictions as EIP-7702 on mempool relay, i.e. only a single transaction can be pending for an account that uses frame transactions.

### State Gas Isolation Between Frames

Frame state-gas budgets are deliberately not shared. A shared, transaction-scoped state budget would allow one frame to exhaust the state gas a later frame depends on: for example, a user operation could drain the budget a paymaster's `post_op` frame needs to write its accounting slot, causing it to halt. Because each frame's `limits.state` is declared in the transaction and unavailable to other frames, validation code and paymasters can verify via `FRAMEPARAM`, before approving, that every frame they depend on carries the state budget it needs. The cross-frame refill rules preserve this isolation: clearing state paid for by an earlier frame reduces that earlier frame's `gas_used.state` and credits the payer at settlement, but never increases the executing frame's spendable budget.

### Execution Approval Authorizes All Subsequent Sender Frames

`sender_approved` is a single transaction-scoped flag. Once a frame grants `APPROVE_EXECUTION` (or `APPROVE_EXECUTION_AND_PAYMENT`), every subsequent `SENDER` frame executes with `caller` set to `tx.sender`, not only the frame the approving code inspected. The approval is not scoped to a particular frame or call target.

Validation code must therefore bind its approval to the entire set of frames it is willing to authorize. A proof with a zero `msg` commits to this, because it is verified over `compute_sig_hash(tx)`, which covers the full frame list; the default validation code relies on exactly such a proof. A validator that instead approves on the basis of a proof over an explicit `msg`, or any check that does not commit to the frames, authorizes an open-ended list. Because a frame transaction carries no outer signature over the whole envelope, an observer can then reuse that approval with a different set of `SENDER` frames, since those frames were never part of what the validator verified. This is the "unchecked fields" class of issue familiar from account-abstraction relaying, now expressed in-protocol.

Custom validation contracts that grant `APPROVE_EXECUTION` should verify against the canonical signature hash, or otherwise constrain every subsequent `SENDER` frame, before approving.

### Accounts After Set-delegate

A [set-delegate operation](#set-delegate-operation) cannot be undone. The ECDSA key can no longer send transactions of other types or sign [EIP-7702](./eip-7702.md) authorizations, and the default code no longer runs for the account. The account is controlled through its wallet alone. The protocol does not check `delegate`: if it is a precompile or is itself delegated, the account can never act again, and if it holds no code, not until code is deployed there. Whoever can deploy code at `delegate` then controls the account. This includes a `delegate` created in the same transaction, which [EIP-6780](./eip-6780.md) still lets `SELFDESTRUCT` remove. A wallet that cannot reach `SETSELFDELEGATE`, in its own code or in code it runs through `DELEGATECALL` or `CALLCODE`, keeps its delegate for good.

A delegation copies no storage, and the protocol does not check that the wallet is set up. The operation should be sent with `ATOMIC_BATCH_FLAG` and be followed by a `SENDER` frame that calls the wallet, so that a failed setup undoes the delegation. Without this, a failed or missing setup leaves the account ECDSA-disabled with a wallet that holds no key. A wallet that is meant to be delegated to should store the account's key in that call after testing a claim for it, should accept the call only from the account itself, and should fail every other call until the key is set. It should not rely on storage that an earlier delegation of the account left behind. It should also not require a secp256k1 signature of the account in that call, through `ecRecover` or through a claim: the account is ECDSA-disabled by then, and with [EIP-8151](./eip-8151.md) active `ecRecover` returns nothing for it unless the account vouches for that exact input.

The ECDSA key is not erased, but contracts may stop accepting it. With EIP-8151 active, `ecRecover` returns nothing for the account once the delegation is written, unless the account vouches for that exact input. A token's `permit`, and every other contract that checks the account's signature this way, rejects unvouched signatures. If the wallet cannot vouch, the owner should move assets accessible only through such signatures or arrange another authorization path before migration. Without EIP-8151, these signatures stay valid, also for anyone who breaks the key.

`HASCLAIM`, as specified here, does not look at the account's code. A contract that tests a secp256k1 claim for the account, such as a [canonical paymaster](#canonical-paymaster) instance it owns, keeps accepting the key. The owner should withdraw from such a paymaster before the operation.

### Nonce Introspection

If a later fork allows non-empty `nonce_keys` (see [Reserved nonce keys](#reserved-nonce-keys)), a transaction's `nonce` need not be the sender's account nonce, and transactions from the same sender with different key sets may all be included with the same `TXPARAM(0x01)` value. Code deployed under this EIP should not rely on `TXPARAM(0x01)` being the account nonce. An authorization bound to `nonce` but not to `nonce_keys` could be replayed under other keys; authenticating the canonical signature hash binds it to both.

### Payer Fee Exposure

A payer's charge is bounded by `tx.fees.max_fee`, readable before approval through `TXPARAM(0x04)`, regardless of the base fees at inclusion. The amount actually collected on approval, `max_cost`, depends on the including block's base fees and may be lower. Execution, state, and blob gas draw from the same budget with no per-resource cap, so a paymaster that prices sponsorship against a per-gas rate should instead bound its exposure against `max_fee`.

### Verifier Trust

A claim is only as sound as its verifier. Any contract can be a verifier and can accept any proof for any key, so a claim proves nothing until its verifier is known to be sound. A sound verifier checks the proof against both the key and the message it receives, and rejects a proof by reverting or halting exceptionally: the protocol reads only whether the call succeeds, so a verifier that signals failure through its return data, for example by returning `false`, accepts every proof. Code that relies on a claim must pass `HASCLAIM` a `verifier` it trusts, never one taken from untrusted input. When [EIP-8298](./eip-8298.md) is active, trusting a contract verifier by address trusts every code it can adopt, unless its code contains no `SETCODEFROM` instruction (excluding `PUSH` data and other immediates). Code that relies on a claim must not identify its verifier by `EXTCODEHASH` instead, because an earlier frame of the same transaction can change the verifier's code after its proof frame ran.

### leanSPHINCS Signature Limit

A leanSPHINCS key is specified for a limited number of signatures: 340,000 for a key of the standard profile and 32,610,000 for a key of the automated profile. The profile is fixed when the key is generated, and the verifier treats both alike. Each message digest selects one of the key's few-time Forest of Random Subsets (FORS) instances at random, so instances are reused across messages, and each further signature from an instance weakens it. Signing is deterministic, so signing the same message again reveals nothing new, but every distinct message counts toward the limit. The protocol does not count signatures: a high-volume signer, such as a paymaster that signs an explicit `msg` for every sponsored transaction, must count its own and move to a new key before reaching the limit.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
