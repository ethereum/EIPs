---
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
| `TREE_DEPTH` | Network-specific (`uint256`) | Fixed depth of the binary Merkle tree |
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

def build_merkle_tree(entries: list[tuple[int, bytes, int]]) -> tuple[bytes, int]:
    # `entries` is sorted by ascending `validator_index`
    if len(entries) == 0:
        return b"\x00" * 32, 0

    depth = (len(entries) - 1).bit_length()
    size = 1 << depth
    layer = [compute_leaf(idx, creds, bal) for idx, creds, bal in entries]
    layer.extend([b"\x00" * 32] * (size - len(layer)))

    while len(layer) > 1:
        layer = [hash_pair(layer[i], layer[i + 1]) for i in range(0, len(layer), 2)]

    return layer[0], depth
```

Anyone with access to the pre-Izar beacon state and `SNAPSHOT_EPOCH` beacon state can deterministically reconstruct the full Merkle tree and generate the `TREE_DEPTH`-element Merkle proof for any `validator_index`.

### Consensus Layer

At the activation epoch of the post-Izar fork implementing this EIP, the consensus-layer fork upgrade function MUST iterate over every validator that was locked without an execution withdrawal address at Izar (the `0x00` validator set) and assign:

```python
validator.execution_address = RECOVERY_CONTRACT_ADDRESS
```

No other consensus-layer state transition rules change. Because every locked `0x00` validator has already exited and passed its `withdrawable_epoch`, the unmodified [EIP-4895](./eip-4895.md) withdrawal sweep drains each validator's frozen balance to `RECOVERY_CONTRACT_ADDRESS` and sets its consensus-layer balance to zero over subsequent slots.

### Execution Layer

At the activation block of the post-Izar fork implementing this EIP, before executing block transactions:

1. Deploy the recovery contract bytecode (embedding the network's `MERKLE_ROOT` and `TREE_DEPTH`) at `RECOVERY_CONTRACT_ADDRESS`.
2. Preserve any existing ETH balance at `RECOVERY_CONTRACT_ADDRESS`.
3. Initialize the contract's storage to empty (all `validator_index` entries unclaimed).

No irregular ETH balance credit is performed on the execution layer. The contract receives ETH solely through standard [EIP-4895](./eip-4895.md) beacon-chain withdrawals routed to `RECOVERY_CONTRACT_ADDRESS`.

### Recovery Contract

The recovery contract has no sunset or expiry and remains open indefinitely.

#### Storage

The contract maintains a single mapping tracking claimed validators, initially empty:

- `claimed[validator_index] -> bool` (initially `false` for all `validator_index`).

#### Interface

```solidity
interface IZeroZeroRecovery {
    function claim(
        uint64 validatorIndex,
        uint64 balanceGwei,
        address recipient,
        bytes calldata pubkey,
        bytes calldata signature,
        bytes32[] calldata proof
    ) external;

    function isClaimed(uint64 validatorIndex) external view returns (bool);
}
```

#### `isClaimed` Semantics

`isClaimed(validatorIndex)` returns `true` if `validatorIndex` has already been claimed and `false` otherwise.

#### `claim` Semantics

A call to `claim(validatorIndex, balanceGwei, recipient, pubkey, signature, proof)` MUST execute the following checks and state transitions, reverting the entire call if any condition fails:

1. **Zero call value and non-empty tree**:
   - `msg.value == 0`
   - `MERKLE_ROOT != bytes32(0)`
2. **Unclaimed check**:
   - `claimed[validatorIndex] == false`
3. **Input validation**:
   - `balanceGwei > 0`
   - `pubkey.length == 128` (uncompressed [EIP-2537](./eip-2537.md) G1 point `x || y`, two 64-byte big-endian `Fp` elements)
   - `signature.length == 256` (uncompressed [EIP-2537](./eip-2537.md) G2 point `x_c0 || x_c1 || y_c0 || y_c1`, four 64-byte big-endian `Fp` elements)
   - `proof.length == TREE_DEPTH`
   - `pubkey` is not the G1 point at infinity (`x != 0 || y != 0`)
   - Both coordinates of `pubkey` are canonical `Fp` encodings (`pubkey[0:16] == 0`, `pubkey[64:80] == 0`, `x < BLS12_FIELD_MODULUS`, `y < BLS12_FIELD_MODULUS`)
4. **Derive `withdrawal_credentials` from `pubkey`**:
   - Construct the 48-byte canonical compressed BLS12-381 G1 public key:
     - Let `compressed = pubkey[16:64]` (the 48-byte big-endian encoding of `x`).
     - Set bit 7 (`0x80`) of `compressed[0]` (`c_flag = 1`, compressed format).
     - Leave bit 6 (`0x40`) of `compressed[0]` as `0` (`b_flag = 0`, not point at infinity).
     - If `y > BLS12_HALF_FIELD_MODULUS`, set bit 5 (`0x20`) of `compressed[0]` (`a_flag = 1`, lexicographically larger `y`).
   - Compute `digest = SHA256(compressed)` using `SHA256_PRECOMPILE` (`0x02`).
   - Set `withdrawal_credentials = 0x00 || digest[1:32]`.
5. **Verify Merkle inclusion proof**:
   - Compute `node = keccak256(0x00 || uint64_be(validatorIndex) || withdrawal_credentials || uint64_be(balanceGwei))`.
   - For `i` from `0` to `TREE_DEPTH - 1`:
     - Let `sibling = proof[i]`.
     - If `node <= sibling`, set `node = keccak256(0x01 || node || sibling)`; otherwise set `node = keccak256(0x01 || sibling || node)`.
   - Require `node == MERKLE_ROOT`.
6. **Verify BLS12-381 signature**:
   - Compute the 32-byte domain-separated signing message:
     ```
     message = keccak256(
         RECOVERY_MESSAGE_DOMAIN ||
         uint256_be(block.chainid) ||
         bytes20(address(this)) ||
         uint64_be(validatorIndex) ||
         bytes20(recipient)
     )
     ```
   - Map `message` to a G2 point `H_m` using RFC 9380 `hash_to_curve` for ciphersuite `BLS12381G2_XMD:SHA-256_SSWU_RO_` with `DST = BLS_DST`:
     - Expand `message` to 256 uniform bytes using `expand_message_xmd(message, BLS_DST, 256)` via `SHA256_PRECOMPILE` (`0x02`), yielding four 64-byte big-endian unsigned integers `(e0, e1, e2, e3)`.
     - Reduce each integer modulo `BLS12_FIELD_MODULUS` via `MODEXP_PRECOMPILE` (`0x05`) with exponent `1` to form two 128-byte `Fp2` elements `u0 = (e0 mod p) || (e1 mod p)` and `u1 = (e2 mod p) || (e3 mod p)`.
     - Compute `Q0 = BLS12_MAP_FP2_TO_G2(u0)` and `Q1 = BLS12_MAP_FP2_TO_G2(u1)` via precompile `0x11`.
     - Compute `H_m = BLS12_G2ADD(Q0, Q1)` via precompile `0x0d`.
   - Call `BLS12_PAIRING_CHECK` (`0x0f`) with the 768-byte input representing the two pairs `(pubkey, H_m)` and `(-G1, signature)`, where `-G1` is encoded as `0x00*16 || NEG_G1_X || 0x00*16 || NEG_G1_Y`.
   - Require the precompile call to succeed and return the 32-byte word equal to `1`. This verifies both the pairing equation `e(pubkey, H_m) == e(G1, signature)` and that `pubkey` and `signature` lie on the BLS12-381 curve in their respective prime-order subgroups `G1` and `G2`.
7. **Record claim and transfer ETH**:
   - Set `claimed[validatorIndex] = true` before transferring ETH.
   - Compute `amountWei = uint256(balanceGwei) * WEI_PER_GWEI`.
   - Transfer `amountWei` to `recipient` via `CALL` with empty calldata (`recipient.call{value: amountWei}("")`).
   - Require the `CALL` to succeed; otherwise revert (rolling back `claimed[validatorIndex]`).

### Chain Specifics

Each network sets its own `MERKLE_ROOT` and `TREE_DEPTH` constants from its finalized post-Izar `SNAPSHOT_EPOCH` state before fork activation. On testnets or devnets with zero qualifying `0x00` validators, `MERKLE_ROOT` is `bytes32(0)` and `TREE_DEPTH` is `0`, causing all `claim` calls to revert.

## Rationale

### Post-Izar Snapshot Timing

Taking the snapshot after Izar, once every `0x00` validator has passed its `withdrawable_epoch`, guarantees that the `0x00` validator set and balances are completely frozen. All slashing penalties for pre-fork offenses and all pending deposits targeting `0x00` validators migrated at Izar under [EIP-8530](./eip-8530.md) have settled before `MERKLE_ROOT` is computed.

### No Aggregation Across Validators

Keeping one leaf per validator rather than summing balances per `withdrawal_credentials` preserves an exact 1:1 correspondence with the consensus-layer validator registry, simplifies independent reconstruction and auditing of the Merkle tree, and allows the replay map to be keyed directly by `validator_index`. Including `validator_index` in both the leaf and the signed message prevents collisions between multiple validators sharing the same `0x00` withdrawal key and prevents a signature for one validator from being replayed on another.

### Funding via EIP-4895 Withdrawals

Assigning `execution_address = RECOVERY_CONTRACT_ADDRESS` to locked `0x00` validators in the post-Izar fork upgrade function reuses the existing [EIP-4895](./eip-4895.md) withdrawal sweep without modifying Izar ([EIP-8530](./eip-8530.md)), adding special-case logic to `get_expected_withdrawals`, or introducing an irregular EL balance mint.

Claims are enabled immediately upon fork activation without an artificial timestamp lock. For the first few hours after activation while the EIP-4895 sweep drains the `0x00` validators into `RECOVERY_CONTRACT_ADDRESS`, if total claims temporarily exceed the contract's current ETH balance, the ETH transfer fails and reverts cleanly without marking the validator claimed, allowing the user to retry once additional sweeps land.

### Uncompressed Points and Standard BLS Verification

Accepting uncompressed G1 and G2 points matches the [EIP-2537](./eip-2537.md) precompile ABI and avoids computing modular square roots on-chain to decompress `pubkey`. Compressing `(x, y)` on-chain to the 48-byte canonical Zcash/IETF format requires only a single comparison against `(p - 1) / 2` and setting flag bits, while `BLS12_PAIRING_CHECK` guarantees curve and subgroup validity. Using RFC 9380 `hash_to_curve` with Ethereum's standard `BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_` domain separation tag ensures existing BLS signing libraries and staking key tools can sign claim messages without custom cryptography.

### Indefinite Recovery Window

Leaving the contract open indefinitely ensures that slow or dormant `0x00` keyholders are not subject to an arbitrary confiscation deadline while imposing negligible ongoing protocol overhead (a single static contract with an append-only `claimed` map).

## Backwards Compatibility

This EIP requires a coordinated hard fork after Izar. It does not modify Izar ([EIP-8530](./eip-8530.md)) or re-enable `BLSToExecutionChange` on the consensus layer. Existing signed `BLSToExecutionChange` messages cannot be submitted to the recovery contract; claimants MUST produce a new BLS signature over the EIP's domain-separated EL claim message.

## Test Cases

Implementations and test suites SHOULD cover:

- Valid claim for a single `0x00` validator paying exact `balanceGwei * 10**9` wei to `recipient` and setting `isClaimed(validatorIndex) == true`.
- Two validators sharing identical `withdrawal_credentials` and `balanceGwei` claimed independently to the same or different recipients, and rejection of replaying validator A's signature for validator B.
- Rejection of a duplicate claim for an already-claimed `validatorIndex`.
- Rejection of non-zero `msg.value`, `balanceGwei == 0`, malformed `pubkey` or `signature` lengths, `proof.length != TREE_DEPTH`, and non-canonical `Fp` coordinates (`>= p` or non-zero top 16 bytes).
- Rejection of the G1 point at infinity (`128` zero bytes) as `pubkey`.
- Verification of both compressed `y` sign flag branches (`y <= (p - 1) / 2` with `a_flag = 0`, and `y > (p - 1) / 2` with `a_flag = 1`).
- Rejection of invalid Merkle proofs, mismatched `validatorIndex`, mismatched `balanceGwei`, mismatched `pubkey`, and internal-node-as-leaf attempts.
- Rejection of invalid BLS signatures, signatures over a different `recipient`, signatures from a different `block.chainid`, and signatures targeting a different contract address.
- Rejection when `address(this).balance < amountWei` (simulating early claims during the post-fork sweep window), verifying `isClaimed(validatorIndex)` remains `false` after revert.
- Clean revert without marking claimed when `recipient` is a contract that reverts on receiving ETH, and protection against reentrancy when `recipient` re-enters `claim` for the same `validatorIndex`.
- Boundary tree sizes: empty tree (`MERKLE_ROOT == bytes32(0)`, `TREE_DEPTH == 0`, all claims revert) and single-leaf tree (`TREE_DEPTH == 0`, empty `proof`).

## Reference Implementation

The following Solidity pseudocode illustrates the recovery contract logic. Production system bytecode MAY be implemented in Solidity, Vyper, or EVM assembly provided it adheres strictly to the specification above.

```solidity
// SPDX-License-Identifier: CC0-1.0
pragma solidity ^0.8.24;

contract ZeroZeroRecovery {
    bytes32 public constant MERKLE_ROOT = 0x0000000000000000000000000000000000000000000000000000000000000000; // Network-specific
    uint256 public constant TREE_DEPTH = 0; // Network-specific

    bytes20 internal constant MESSAGE_DOMAIN = "ETH_0X00_RECOVERY_V1";
    bytes internal constant BLS_DST_PRIME = "BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_\x2b";
    uint256 internal constant WEI_PER_GWEI = 1_000_000_000;

    // BLS12-381 base field modulus p (48 bytes, left-padded to 64 bytes for precompiles)
    bytes internal constant FIELD_MODULUS =
        hex"000000000000000000000000000000001a0111ea397fe69a4b1ba7b6434bacd764774b84f38512bf6730d2a0f6b0f6241eabfffeb153ffffb9feffffffffaaab";
    // (p - 1) / 2 (64 bytes)
    bytes internal constant HALF_FIELD_MODULUS =
        hex"000000000000000000000000000000000d0088f51cbff34d258dd3db21a5d66bb23ba5c279c2895fb39869507b587b120f55ffff58a9ffffdcff7fffffffd555";
    // Negated G1 generator -G1 (128 bytes: x || (p - y))
    bytes internal constant NEG_G1 =
        hex"0000000000000000000000000000000017f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aeffb3af00adb22c6bb"
        hex"00000000000000000000000000000000114d1d6855d545a8aa7d76c8cf2e21f267816aef1db507c96655b9d5caac42364e6f38ba0ecb751bad54dcd6b939c2ca";

    mapping(uint64 => bool) private _claimed;

    function isClaimed(uint64 validatorIndex) external view returns (bool) {
        return _claimed[validatorIndex];
    }

    function claim(
        uint64 validatorIndex,
        uint64 balanceGwei,
        address recipient,
        bytes calldata pubkey,
        bytes calldata signature,
        bytes32[] calldata proof
    ) external {
        require(MERKLE_ROOT != bytes32(0), "empty tree");
        require(!_claimed[validatorIndex], "already claimed");
        require(balanceGwei > 0, "zero balance");
        require(pubkey.length == 128, "invalid pubkey length");
        require(signature.length == 256, "invalid signature length");
        require(proof.length == TREE_DEPTH, "invalid proof length");

        bytes32 withdrawalCredentials = _pubkeyToCredentials(pubkey);
        _verifyMerkleProof(validatorIndex, withdrawalCredentials, balanceGwei, proof);

        bytes32 message = keccak256(
            abi.encodePacked(MESSAGE_DOMAIN, block.chainid, address(this), validatorIndex, recipient)
        );
        bytes memory hm = _hashToG2(message);
        require(_verifyPairing(pubkey, hm, signature), "invalid signature");

        _claimed[validatorIndex] = true;

        uint256 amountWei = uint256(balanceGwei) * WEI_PER_GWEI;
        (bool ok, ) = recipient.call{value: amountWei}("");
        require(ok, "transfer failed");
    }

    function _pubkeyToCredentials(bytes calldata pubkey) internal view returns (bytes32) {
        bytes calldata x = pubkey[0:64];
        bytes calldata y = pubkey[64:128];

        require(_ltBytes64(x, FIELD_MODULUS) && _ltBytes64(y, FIELD_MODULUS), "non-canonical Fp");
        require(!(_isZero64(x) && _isZero64(y)), "point at infinity");

        bytes memory compressed = new bytes(48);
        for (uint256 i = 0; i < 48; i++) {
            compressed[i] = x[16 + i];
        }
        uint8 flags = 0x80; // c_flag = 1, b_flag = 0
        if (_gtBytes64(y, HALF_FIELD_MODULUS)) {
            flags |= 0x20; // a_flag = 1
        }
        compressed[0] = bytes1(uint8(compressed[0]) | flags);

        bytes32 digest = sha256(compressed);
        return bytes32(uint256(digest) & ((uint256(1) << 248) - 1));
    }

    function _verifyMerkleProof(
        uint64 validatorIndex,
        bytes32 withdrawalCredentials,
        uint64 balanceGwei,
        bytes32[] calldata proof
    ) internal pure {
        bytes32 node = keccak256(abi.encodePacked(bytes1(0x00), validatorIndex, withdrawalCredentials, balanceGwei));
        for (uint256 i = 0; i < proof.length; i++) {
            bytes32 sibling = proof[i];
            if (node <= sibling) {
                node = keccak256(abi.encodePacked(bytes1(0x01), node, sibling));
            } else {
                node = keccak256(abi.encodePacked(bytes1(0x01), sibling, node));
            }
        }
        require(node == MERKLE_ROOT, "invalid proof");
    }

    function _hashToG2(bytes32 message) internal view returns (bytes memory) {
        // RFC 9380 expand_message_xmd(message, BLS_DST, 256)
        bytes32 b0 = sha256(
            abi.encodePacked(bytes32(0), bytes32(0), message, bytes2(0x0100), bytes1(0x00), BLS_DST_PRIME)
        );
        bytes32[8] memory blocks;
        blocks[0] = sha256(abi.encodePacked(b0, bytes1(0x01), BLS_DST_PRIME));
        for (uint256 i = 1; i < 8; i++) {
            blocks[i] = sha256(abi.encodePacked(b0 ^ blocks[i - 1], bytes1(uint8(i + 1)), BLS_DST_PRIME));
        }

        bytes memory u0 = abi.encodePacked(
            _modP(abi.encodePacked(blocks[0], blocks[1])),
            _modP(abi.encodePacked(blocks[2], blocks[3]))
        );
        bytes memory u1 = abi.encodePacked(
            _modP(abi.encodePacked(blocks[4], blocks[5])),
            _modP(abi.encodePacked(blocks[6], blocks[7]))
        );

        bytes memory q0 = _staticcall(address(0x11), u0, 256);
        bytes memory q1 = _staticcall(address(0x11), u1, 256);
        return _staticcall(address(0x0d), abi.encodePacked(q0, q1), 256);
    }

    function _modP(bytes memory x64) internal view returns (bytes memory) {
        bytes memory input = abi.encodePacked(
            uint256(64),
            uint256(1),
            uint256(64),
            x64,
            bytes1(0x01),
            FIELD_MODULUS
        );
        return _staticcall(address(0x05), input, 64);
    }

    function _verifyPairing(
        bytes calldata pubkey,
        bytes memory hm,
        bytes calldata signature
    ) internal view returns (bool) {
        bytes memory input = abi.encodePacked(pubkey, hm, NEG_G1, signature);
        bytes memory out = _staticcall(address(0x0f), input, 32);
        return abi.decode(out, (uint256)) == 1;
    }

    function _staticcall(address target, bytes memory input, uint256 expectedLen) internal view returns (bytes memory) {
        (bool ok, bytes memory out) = target.staticcall(input);
        require(ok && out.length == expectedLen, "precompile failed");
        return out;
    }

    function _ltBytes64(bytes calldata a, bytes memory b) internal pure returns (bool) {
        for (uint256 i = 0; i < 64; i++) {
            if (a[i] != b[i]) return uint8(a[i]) < uint8(b[i]);
        }
        return false;
    }

    function _gtBytes64(bytes calldata a, bytes memory b) internal pure returns (bool) {
        for (uint256 i = 0; i < 64; i++) {
            if (a[i] != b[i]) return uint8(a[i]) > uint8(b[i]);
        }
        return false;
    }

    function _isZero64(bytes calldata a) internal pure returns (bool) {
        for (uint256 i = 0; i < 64; i++) {
            if (a[i] != 0) return false;
        }
        return true;
    }
}
```

## Security Considerations

### Quantum Front-Running

Before a `0x00` validator's funds are claimed, its 48-byte BLS withdrawal public key is hidden behind `sha256` in `withdrawal_credentials` (unless disclosed off-chain). However, submitting a `claim` transaction reveals the uncompressed BLS public key in calldata. Once a cryptographically relevant quantum computer (CRQC) is capable of recovering a BLS12-381 private key within the mempool or block-production window, an adversary observing a pending `claim` transaction could derive the private key, sign a competing `claim` paying to their own `recipient`, and front-run the transaction.

This EIP intentionally accepts this trade-off in favor of a minimal, single-transaction recovery contract without commit-reveal state. Claimants who wish to reduce exposure to public mempool observation SHOULD submit claims through private transaction relays or directly to trusted block builders, and owners of `0x00` validators are strongly encouraged to migrate before BLS becomes vulnerable.

### Replay, Double-Claim, and Reentrancy

Each `validator_index` can be claimed at most once. The contract MUST verify `!claimed[validatorIndex]` before verification and MUST set `claimed[validatorIndex] = true` before invoking `recipient.call{value: amountWei}("")`. If the external call fails, the entire transaction reverts, leaving `claimed[validatorIndex]` as `false` so funds cannot be permanently lost due to a reverting recipient or insufficient balance during the initial post-fork sweep window. Binding `block.chainid`, `address(this)`, `validatorIndex`, and `recipient` in the signed message prevents cross-chain replay, cross-contract replay, cross-validator replay, and classical recipient-substitution front-running.

### Elliptic Curve and Subgroup Checks

Accepting the point at infinity `(0, 0)` as `pubkey` would trivially satisfy `e(pubkey, H_m) == 1` for `signature = (0, 0)`, so the contract MUST reject the zero point explicitly. All remaining curve and prime-order subgroup checks on `pubkey` (in `G1`) and `signature` (in `G2`), as well as canonical field element bounds `< p`, are enforced by `BLS12_PAIRING_CHECK` ([EIP-2537](./eip-2537.md)).

### Merkle Tree Integrity

Prefixing leaves with `0x00` (49 bytes) and internal nodes with `0x01` (65 bytes) while enforcing `proof.length == TREE_DEPTH` prevents second-preimage attacks and leaf-versus-internal-node confusion. Padding incomplete trees with `bytes32(0)` cannot introduce claimable phantom leaves because no valid leaf hash `keccak256(0x00 || ...)` collides with `bytes32(0)`.

### Post-Fork Sweep Window and Unsolicited ETH

For several hours following fork activation, the [EIP-4895](./eip-4895.md) withdrawal sweep progressively transfers the frozen `0x00` balances into `RECOVERY_CONTRACT_ADDRESS`. During this window, a claim whose `amountWei` exceeds the contract's current balance reverts cleanly without modifying state. Once the sweep completes, the contract's balance is guaranteed to be at least the sum of all unclaimed leaves. Any unsolicited ETH sent directly to `RECOVERY_CONTRACT_ADDRESS` (or any `0x01` validator pointed at it) increases the surplus without affecting legitimate claims.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
