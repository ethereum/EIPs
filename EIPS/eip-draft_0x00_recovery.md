---
eip: 8600
title: 0x00 Validator Balance Recovery
description: Recover locked 0x00 validator balances via an execution-layer Merkle and BLS signature contract
author: Kevaundray Wedderburn (@kevaundray)
discussions-to: TBD
status: Draft
type: Standards Track
category: Core
created: 2027-01-01
requires: 2537, 4895, 8530
---

## Abstract

This EIP enables recovery of balances belonging to validators that still hold `0x00` Boneh-Lynn-Shacham (BLS) withdrawal credentials after the Izar upgrade ([EIP-8530](./eip-8530.md)). Once all `0x00` validators exited at Izar have passed their withdrawable epoch and their balances are completely frozen, the unaggregated list of `(validator_index, withdrawal_credentials, balance)` entries is committed to a Merkle root. At a subsequent hard fork, the consensus layer (CL) assigns a reserved execution-layer (EL) system address as the `execution_address` of those locked `0x00` validators so standard [EIP-4895](./eip-4895.md) withdrawals sweep their funds into the contract, and the EL deploys the recovery contract with the Merkle root and an empty claimed map. Owners can recover funds indefinitely by submitting a Merkle inclusion proof, the uncompressed BLS public key preimage of their `0x00` withdrawal credentials, and a BLS signature over their chosen recipient address verified via [EIP-2537](./eip-2537.md) precompiles.

## Motivation

At the Izar fork ([EIP-8530](./eip-8530.md)), Ethereum replaces BLS consensus signatures with XMSS, disables `BLSToExecutionChange`, and exits all unregistered validators, including every validator with `0x00` withdrawal credentials (`0x00 || sha256(withdrawal_bls_pubkey)[1:]`). Because `0x00` validators have no execution withdrawal address and can no longer rotate to `0x01`, their funds remain locked on the consensus layer.

Keeping BLS withdrawal-change machinery on the consensus layer would force consensus clients to maintain BLS verification, gossip topics, operation pools, and legacy credential branches indefinitely. Moving recovery to a self-contained execution-layer contract that stores only a single Merkle root and a claimed map eliminates all BLS recovery complexity from the consensus layer while allowing legitimate owners to recover their funds indefinitely without irregular EL balance modifications.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Constants

| Name | Value | Purpose |
| --- | --- | --- |
| `RECOVERY_CONTRACT_ADDRESS` | TBD | Reserved system contract address for `0x00` recovery |
| `MERKLE_ROOT` | Network-specific (`bytes32`) | Root of the frozen `0x00` validator Merkle tree |
| `RECOVERY_MESSAGE_DOMAIN` | `"ETH_0X00_RECOVERY_V1"` (20 bytes) | Domain prefix for claim signing messages |
| `BLS_DST` | `"BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_"` (43 bytes) | RFC 9380 domain separation tag for BLS `hash_to_curve` |
| `WEI_PER_GWEI` | `1_000_000_000` | Conversion factor from Gwei to wei |
| `SHA256_PRECOMPILE` | `0x02` | SHA-256 precompile address |
| `MODEXP_PRECOMPILE` | `0x05` | Modular exponentiation precompile address |
| `BLS12_G2ADD` | `0x0d` | [EIP-2537](./eip-2537.md) G2 addition precompile |
| `BLS12_PAIRING_CHECK` | `0x0f` | [EIP-2537](./eip-2537.md) pairing check precompile |
| `BLS12_MAP_FP2_TO_G2` | `0x11` | [EIP-2537](./eip-2537.md) `Fp2`-to-G2 map precompile |
| `BLS12_FIELD_MODULUS` (`p`) | `0x1a0111ea397fe69a4b1ba7b6434bacd764774b84f38512bf6730d2a0f6b0f6241eabfffeb153ffffb9feffffffffaaab` | BLS12-381 base field modulus |
| `BLS12_HALF_FIELD_MODULUS` (`(p - 1) / 2`) | `0x0d0088f51cbff34d258dd3db21a5d66bb23ba5c279c2895fb39869507b587b120f55ffff58a9ffffdcff7fffffffd555` | Lexicographic threshold for compressed G1 `y` sign flag |
| `NEG_G1_X` | `0x17f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aeffb3af00adb22c6bb` | `x`-coordinate of negated G1 generator `-G1` |
| `NEG_G1_Y` | `0x114d1d6855d545a8aa7d76c8cf2e21f267816aef1db507c96655b9d5caac42364e6f38ba0ecb751bad54dcd6b939c2ca` | `y`-coordinate of negated G1 generator `-G1` (`p - G1.y`) |

### Snapshot and Merkle Tree Construction

The snapshot is defined from a finalized post-Izar epoch `SNAPSHOT_EPOCH` that is strictly greater than the `withdrawable_epoch` of every validator whose withdrawal credentials had the `0x00` prefix (`BLS_WITHDRAWAL_PREFIX`) at the Izar fork boundary, including any validator created from pending `0x00` deposits migrated at Izar under [EIP-8530](./eip-8530.md). At `SNAPSHOT_EPOCH`, all slashing penalties and postponed pending deposits for `0x00` validators have settled and their balances can no longer change.

Each qualifying validator with `balance > 0` (in Gwei) at `SNAPSHOT_EPOCH` produces one leaf. Balances MUST NOT be aggregated across validators that share the same `withdrawal_credentials`. Because [EIP-8530](./eip-8530.md) replaces `withdrawal_credentials` with `execution_address` at Izar, each entry pairs the validator's 32-byte `withdrawal_credentials` from the pre-Izar beacon state (or migrated pending deposit) with its frozen `balance` at `SNAPSHOT_EPOCH`.

Entries are ordered by strictly ascending `validator_index`. Each leaf is hashed with a `0x00` domain prefix, and internal nodes are hashed with a `0x01` domain prefix over lexicographically sorted child pairs:

```python
def compute_leaf(
    validator_index: int,
    withdrawal_credentials: bytes,  # 32 bytes, withdrawal_credentials[0] == 0x00
    balance_gwei: int,
) -> bytes:
    assert len(withdrawal_credentials) == 32
    assert withdrawal_credentials[0] == 0x00
    assert balance_gwei > 0
    return keccak256(
        b"\x00"
        + validator_index.to_bytes(8, "big")
        + withdrawal_credentials
        + balance_gwei.to_bytes(8, "big")
    )

def hash_pair(a: bytes, b: bytes) -> bytes:
    left, right = (a, b) if a <= b else (b, a)
    return keccak256(b"\x01" + left + right)

def build_merkle_root(entries: list[tuple[int, bytes, int]]) -> bytes:
    # `entries` is sorted by ascending `validator_index`
    if len(entries) == 0:
        return b"\x00" * 32

    depth = (len(entries) - 1).bit_length()
    size = 1 << depth
    layer = [compute_leaf(idx, creds, bal) for idx, creds, bal in entries]
    layer.extend([b"\x00" * 32] * (size - len(layer)))

    while len(layer) > 1:
        layer = [hash_pair(layer[i], layer[i + 1]) for i in range(0, len(layer), 2)]

    return layer[0]
```

Anyone with access to the pre-Izar beacon state and `SNAPSHOT_EPOCH` beacon state can deterministically reconstruct the full Merkle tree and generate the Merkle proof for any `validator_index`.

### Consensus Layer

At the activation epoch of the post-Izar fork implementing this EIP, the consensus-layer fork upgrade function MUST iterate over every validator that was locked without an execution withdrawal address at Izar (the `0x00` validator set) and assign:

```python
validator.execution_address = RECOVERY_CONTRACT_ADDRESS
```

No other consensus-layer state transition rules change. Because every locked `0x00` validator has already exited and passed its `withdrawable_epoch`, the unmodified [EIP-4895](./eip-4895.md) withdrawal sweep drains each validator's frozen balance to `RECOVERY_CONTRACT_ADDRESS` and sets its consensus-layer balance to zero over subsequent slots.

### Execution Layer

At the activation block of the post-Izar fork implementing this EIP, before executing block transactions:

1. Deploy the recovery contract bytecode (embedding the network's `MERKLE_ROOT`) at `RECOVERY_CONTRACT_ADDRESS`.
2. Preserve any existing ETH balance at `RECOVERY_CONTRACT_ADDRESS`.
3. Initialize the contract's storage to empty (all `validator_index` entries unclaimed).

No irregular ETH balance credit is performed on the execution layer. The contract receives ETH solely through standard [EIP-4895](./eip-4895.md) beacon-chain withdrawals routed to `RECOVERY_CONTRACT_ADDRESS`.

### Recovery Contract

The recovery contract has no sunset or expiry and remains open indefinitely.

#### Storage

The contract maintains a single public mapping tracking claimed validators, initially empty:

- `claimed[validator_index] -> bool` (initially `false` for all `validator_index`).

#### Interface

```solidity
interface IZeroZeroRecovery {
    function claim(
        uint64 validatorIndex,
        uint64 balanceGwei,
        address recipient,
        uint256[4] calldata pubkey,
        uint256[8] calldata signature,
        bytes32[] calldata proof
    ) external;

    function claimed(uint64 validatorIndex) external view returns (bool);
}
```

#### `claimed` Semantics

`claimed(validatorIndex)` returns `true` if `validatorIndex` has already been claimed and `false` otherwise.

#### `claim` Semantics

A call to `claim(validatorIndex, balanceGwei, recipient, pubkey, signature, proof)` MUST execute the following checks and state transitions, reverting the entire call if any condition fails:

1. **Zero call value and non-empty tree**:
   - `msg.value == 0`
   - `MERKLE_ROOT != bytes32(0)`
2. **Unclaimed and non-infinity checks**:
   - `claimed[validatorIndex] == false`
   - `pubkey` (encoded as an uncompressed [EIP-2537](./eip-2537.md) G1 point `x || y`, where `pubkey[0..1]` is 64-byte big-endian `x` and `pubkey[2..3]` is 64-byte big-endian `y`) is not the G1 point at infinity (`(pubkey[0] | pubkey[1] | pubkey[2] | pubkey[3]) != 0`)
3. **Derive `withdrawal_credentials` from `pubkey`**:
   - Construct the 48-byte canonical compressed BLS12-381 G1 public key from `(x, y)` (whose canonical `Fp` bounds `< BLS12_FIELD_MODULUS` and leading 16 zero bytes are enforced by `BLS12_PAIRING_CHECK` below):
     - Take the 48-byte big-endian encoding of `x` (`uint128(pubkey[0]) || pubkey[1]`).
     - Set bit 7 (`0x80`) of the leading byte (`c_flag = 1`, compressed format) and leave bit 6 (`0x40`) as `0` (`b_flag = 0`, not point at infinity).
     - If `y > BLS12_HALF_FIELD_MODULUS`, set bit 5 (`0x20`) of the leading byte (`a_flag = 1`, lexicographically larger `y`).
   - Compute `digest = SHA256(compressed)` using `SHA256_PRECOMPILE` (`0x02`).
   - Set `withdrawal_credentials = 0x00 || digest[1:32]`.
4. **Verify Merkle inclusion proof**:
   - Compute `node = keccak256(0x00 || uint64_be(validatorIndex) || withdrawal_credentials || uint64_be(balanceGwei))`.
   - For each `sibling` in `proof`:
     - If `node <= sibling`, set `node = keccak256(0x01 || node || sibling)`; otherwise set `node = keccak256(0x01 || sibling || node)`.
   - Require `node == MERKLE_ROOT`.
5. **Verify BLS12-381 signature**:
   - Compute the 32-byte domain-separated signing message:
     ```
     message = keccak256(
         RECOVERY_MESSAGE_DOMAIN ||
         uint256_be(block.chainid) ||
         bytes20(address(this)) ||
         bytes20(recipient)
     )
     ```
   - Map `message` to a G2 point `H_m` using RFC 9380 `hash_to_curve` for ciphersuite `BLS12381G2_XMD:SHA-256_SSWU_RO_` with `DST = BLS_DST`:
     - Expand `message` to 256 uniform bytes using `expand_message_xmd(message, BLS_DST, 256)` via `SHA256_PRECOMPILE` (`0x02`), yielding four 64-byte big-endian unsigned integers `(e0, e1, e2, e3)`.
     - Reduce each integer modulo `BLS12_FIELD_MODULUS` via `MODEXP_PRECOMPILE` (`0x05`) with exponent `1` to form two 128-byte `Fp2` elements `u0 = (e0 mod p) || (e1 mod p)` and `u1 = (e2 mod p) || (e3 mod p)`.
     - Compute `Q0 = BLS12_MAP_FP2_TO_G2(u0)` and `Q1 = BLS12_MAP_FP2_TO_G2(u1)` via precompile `0x11`.
     - Compute `H_m = BLS12_G2ADD(Q0, Q1)` via precompile `0x0d`.
   - Call `BLS12_PAIRING_CHECK` (`0x0f`) with the 768-byte input representing the two pairs `(pubkey, H_m)` and `(-G1, signature)`, where `signature` is encoded as an uncompressed [EIP-2537](./eip-2537.md) G2 point (`signature[0..7]`) and `-G1` is encoded as `0x00*16 || NEG_G1_X || 0x00*16 || NEG_G1_Y`.
   - Require the precompile call to succeed and return the 32-byte word equal to `1`. This verifies the pairing equation `e(pubkey, H_m) == e(G1, signature)`, canonical `Fp` coordinate bounds `< p`, and that `pubkey` and `signature` lie on the BLS12-381 curve in their respective prime-order subgroups `G1` and `G2`.
6. **Record claim and transfer ETH**:
   - Set `claimed[validatorIndex] = true` before transferring ETH.
   - Compute `amountWei = uint256(balanceGwei) * WEI_PER_GWEI`.
   - Transfer `amountWei` to `recipient` via `CALL` with empty calldata (`recipient.call{value: amountWei}("")`).
   - Require the `CALL` to succeed; otherwise revert (rolling back `claimed[validatorIndex]`).

### Chain Specifics

Each network sets its own `MERKLE_ROOT` constant from its finalized post-Izar `SNAPSHOT_EPOCH` state before fork activation. On testnets or devnets with zero qualifying `0x00` validators, `MERKLE_ROOT` is `bytes32(0)`, causing all `claim` calls to revert.

## Rationale

### Post-Izar Snapshot Timing

Taking the snapshot after Izar, once every `0x00` validator has passed its `withdrawable_epoch`, guarantees that the `0x00` validator set and balances are completely frozen. All slashing penalties for pre-fork offenses and all pending deposits targeting `0x00` validators migrated at Izar under [EIP-8530](./eip-8530.md) have settled before `MERKLE_ROOT` is computed.

### No Aggregation Across Validators

Keeping one leaf per validator rather than summing balances per `withdrawal_credentials` preserves an exact 1:1 correspondence with the consensus-layer validator registry, simplifies independent reconstruction and auditing of the Merkle tree, and allows the replay map to be keyed directly by `validator_index`. Including `validator_index` in each leaf prevents collisions between multiple validators sharing the same `0x00` withdrawal key.

Omitting `validator_index` from the signed message simplifies multi-validator recovery: an owner whose `0x00` withdrawal key controls multiple validators only needs to produce a single BLS signature to authorize claims to `recipient` across all of those validators.

### Funding via EIP-4895 Withdrawals

Assigning `execution_address = RECOVERY_CONTRACT_ADDRESS` to locked `0x00` validators in the post-Izar fork upgrade function reuses the existing [EIP-4895](./eip-4895.md) withdrawal sweep without modifying Izar ([EIP-8530](./eip-8530.md)), adding special-case logic to `get_expected_withdrawals`, or introducing an irregular EL balance mint.

Claims are enabled immediately upon fork activation without an artificial timestamp lock. For the first few hours after activation while the EIP-4895 sweep drains the `0x00` validators into `RECOVERY_CONTRACT_ADDRESS`, if total claims temporarily exceed the contract's current ETH balance, the ETH transfer fails and reverts cleanly without marking the validator claimed, allowing the user to retry once additional sweeps land.

### Uncompressed Points and Standard BLS Verification

Accepting fixed-size uncompressed G1 (`uint256[4]`) and G2 (`uint256[8]`) points matches the [EIP-2537](./eip-2537.md) precompile ABI, avoids on-chain modular square roots to decompress `pubkey`, and delegates canonical `Fp` range, curve, and subgroup checks to `BLS12_PAIRING_CHECK`. Compressing `(x, y)` on-chain to the 48-byte canonical Zcash/IETF format requires only a single comparison against `(p - 1) / 2` and setting flag bits. Using RFC 9380 `hash_to_curve` with Ethereum's standard `BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_` domain separation tag ensures existing BLS signing libraries and staking key tools can sign claim messages without custom cryptography.

### Indefinite Recovery Window

Leaving the contract open indefinitely ensures that slow or dormant `0x00` keyholders are not subject to an arbitrary confiscation deadline while imposing negligible ongoing protocol overhead (a single static contract with an append-only `claimed` map).

## Backwards Compatibility

This EIP requires a coordinated hard fork after Izar. It does not modify Izar ([EIP-8530](./eip-8530.md)) or re-enable `BLSToExecutionChange` on the consensus layer. Existing signed `BLSToExecutionChange` messages cannot be submitted to the recovery contract; claimants MUST produce a new BLS signature over the EIP's domain-separated EL claim message.

## Test Cases

Implementations and test suites SHOULD cover:

- Valid claim for a single `0x00` validator paying exact `balanceGwei * 10**9` wei to `recipient` and setting `claimed(validatorIndex) == true`.
- Two validators sharing identical `withdrawal_credentials` and `balanceGwei` claimed independently using the same BLS signature to the same `recipient`, or with distinct signatures to different recipients.
- Rejection of a duplicate claim for an already-claimed `validatorIndex`.
- Rejection of non-zero `msg.value`, `balanceGwei == 0`, and non-canonical `Fp` coordinates (`>= p` or non-zero top 16 bytes).
- Rejection of the G1 point at infinity (`uint256[4]` all zeros) as `pubkey`.
- Verification of both compressed `y` sign flag branches (`y <= (p - 1) / 2` with `a_flag = 0`, and `y > (p - 1) / 2` with `a_flag = 1`).
- Rejection of invalid Merkle proofs, mismatched `validatorIndex`, mismatched `balanceGwei`, mismatched `pubkey`, and internal-node-as-leaf attempts.
- Rejection of invalid BLS signatures, signatures over a different `recipient`, signatures from a different `block.chainid`, and signatures targeting a different contract address.
- Rejection when `address(this).balance < amountWei` (simulating early claims during the post-fork sweep window), verifying `claimed(validatorIndex)` remains `false` after revert.
- Clean revert without marking claimed when `recipient` is a contract that reverts on receiving ETH, and protection against reentrancy when `recipient` re-enters `claim` for the same `validatorIndex`.
- Boundary tree sizes: empty tree (`MERKLE_ROOT == bytes32(0)`, all claims revert) and single-leaf tree (empty `proof`).

## Reference Implementation

A Solidity reference implementation of the recovery contract is provided in [ZeroZeroRecovery.sol](../assets/eip-draft_0x00_recovery/ZeroZeroRecovery.sol). Production system bytecode MAY be implemented in Solidity, Vyper, or EVM assembly provided it adheres strictly to the specification above.

## Security Considerations

### Quantum Front-Running

Before a `0x00` validator's funds are claimed, its 48-byte BLS withdrawal public key is hidden behind `sha256` in `withdrawal_credentials` (unless disclosed off-chain). However, submitting a `claim` transaction reveals the uncompressed BLS public key in calldata. Once a cryptographically relevant quantum computer (CRQC) is capable of recovering a BLS12-381 private key within the mempool or block-production window, an adversary observing a pending `claim` transaction could derive the private key, sign a competing `claim` paying to their own `recipient`, and front-run the transaction.

This EIP intentionally accepts this trade-off in favor of a minimal, single-transaction recovery contract without commit-reveal state. Claimants who wish to reduce exposure to public mempool observation SHOULD submit claims through private transaction relays or directly to trusted block builders, and owners of `0x00` validators are strongly encouraged to migrate before BLS becomes vulnerable.

### Replay, Double-Claim, and Reentrancy

Each `validator_index` can be claimed at most once. The contract MUST verify `!claimed[validatorIndex]` before verification and MUST set `claimed[validatorIndex] = true` before invoking `recipient.call{value: amountWei}("")`. If the external call fails, the entire transaction reverts, leaving `claimed[validatorIndex]` as `false` so funds cannot be permanently lost due to a reverting recipient or insufficient balance during the initial post-fork sweep window.

Binding `block.chainid`, `address(this)`, and `recipient` in the signed message prevents cross-chain replay, cross-contract replay, and classical recipient-substitution front-running. Because `validator_index` is not included in the signed message, once a signature for `recipient` is submitted on-chain, anyone MAY reuse that signature to trigger claims for other unclaimed validators sharing the same `0x00` withdrawal key, sending their balances to that same owner-signed `recipient`.

### Elliptic Curve and Subgroup Checks

Accepting the point at infinity `(0, 0)` as `pubkey` would trivially satisfy `e(pubkey, H_m) == 1` for `signature = (0, 0)`, so the contract MUST reject the zero point explicitly. All remaining curve and prime-order subgroup checks on `pubkey` (in `G1`) and `signature` (in `G2`), as well as canonical field element bounds `< p`, are enforced by `BLS12_PAIRING_CHECK` ([EIP-2537](./eip-2537.md)).

### Merkle Tree Integrity

Prefixing leaves with `0x00` (49 bytes) and internal nodes with `0x01` (65 bytes) prevents second-preimage attacks and leaf-versus-internal-node confusion without requiring a fixed tree-depth check. Padding incomplete trees with `bytes32(0)` cannot introduce claimable phantom leaves because no valid leaf hash `keccak256(0x00 || ...)` collides with `bytes32(0)`.

### Post-Fork Sweep Window and Unsolicited ETH

For several hours following fork activation, the [EIP-4895](./eip-4895.md) withdrawal sweep progressively transfers the frozen `0x00` balances into `RECOVERY_CONTRACT_ADDRESS`. During this window, a claim whose `amountWei` exceeds the contract's current balance reverts cleanly without modifying state. Once the sweep completes, the contract's balance is guaranteed to be at least the sum of all unclaimed leaves. Any unsolicited ETH sent directly to `RECOVERY_CONTRACT_ADDRESS` (or any `0x01` validator pointed at it) increases the surplus without affecting legitimate claims.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
