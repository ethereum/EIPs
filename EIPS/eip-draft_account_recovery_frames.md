---
title: Account Recovery Frames
description: Lets owners recover eligible accounts at the same address using a seed proof.
author: Liyi Guo (@colinlyguo)
discussions-to: https://ethereum-magicians.org/t/eip-8425-secp256k1-retirement-and-account-recovery/29770
status: Draft
type: Standards Track
category: Core
created: 2027-01-01
requires: 7851, 7928, 8037, 8038, 8141, 8425
---

## Abstract

This EIP adds a `RECOVER` frame for eligible accounts after secp256k1 signature retirement. An owner proves knowledge of a seed that derives the account's key and authorizes an ECDSA-disabled delegation at the same address. The proof supports BIP-32 and Ethereum presale seed derivation.

## Motivation

Owners who miss migration before signature retirement may still hold their original wallet seed. A seed proof lets them restore control at the same address, preserving their balance and account state. The network can enable recovery with signature retirement or in a later fork.

## Specification

### Parameters

| Parameter | Value | Meaning |
| --- | --- | --- |
| `RECOVER` | `0x08` | Recovery frame mode |
| `SEED_PROOF_GAS` | 2000000 | Execution gas per proof verification attempt |

### Activation

A transaction containing a `RECOVER` frame is invalid unless this EIP is active and the [EIP-8425](./eip-8425.md) retirement rules apply to the block. Both can take effect in the same block.

### Seed recovery

For BIP-32, use the wallet's original 16- to 64-byte seed and the full derivation path it used for the target account. For a [BIP-39](https://github.com/bitcoin/bips/blob/0d99ffd39fdaf75209c43b1f8ec3fbbc23f10814/bip-0039.mediawiki) wallet, locally derive its 64-byte seed using PBKDF2-HMAC-SHA512 (2048 iterations). Use the mnemonic as the password and `"mnemonic" + passphrase` as the salt, normalizing each string to NFKD before encoding it in UTF-8. The default passphrase is empty.

For a 2014 Ethereum presale wallet, decrypt the wallet file locally and use the exact plaintext seed bytes. If the plaintext is a hex string, use its ASCII bytes as the seed. A backup of the original seed bytes grants the same recovery authority for either derivation.

For a delegated account, `RECOVER` requires an [EIP-7851](./eip-7851.md) `0xef0100` delegation and a key derived directly from the original seed under one of the [supported derivations](#proof-statement). Even with the original seed, owners cannot use the proof to recover an account whose key comes from a wallet signature or from applying a tweak to a seed-derived key. For example, [ERC-5564](./eip-5564.md) scheme 1 adds a per-payment offset to the recipient's spending key.

### Submission and execution

An [EIP-8141](./eip-8141.md) transaction may include `RECOVER` only as its last frame, outside any atomic batch, with an explicit 20-byte target, zero flags and zero value. Its data is exactly 222,728 bytes, comprising a 60-byte header with a big-endian uint64 nonce followed by the proof.

```text
be8(nonce) || source || tag || proof
```

The 20-byte `source` field names the proposed wallet delegate. The 32-byte `tag` is defined in the [proof statement](#proof-statement). Violating the frame constraints above invalidates the transaction. A sponsor may approve payment in an earlier frame and pays ordinary frame-data charges. The target needs neither a signature nor ETH.

Charge and warm the target at frame entry under EIP-8141. Record each charged target or source access in the [EIP-7928](./eip-7928.md) block-level access list even if the frame later reverts or halts. After charging target access, a `RECOVER` frame whose target is an EIP-8141 protocol verifier halts exceptionally. Otherwise dispatch directly, even for a delegated target. Use live account state after any earlier frame or batch rollback.

1. Require prior payment approval and the target's current nonce to equal `nonce`. Its own code must be empty or exactly `0xef0100` followed by a 20-byte address. An absent target has nonce zero and empty code. Reject precompiles, accounts the protocol calls from `SYSTEM_ADDRESS` (`0xfffffffffffffffffffffffffffffffffffffffe`) during block processing, and targets created by contract creation in this transaction.
2. Charge the [EIP-8038](./eip-8038.md) warm or cold account access cost for `source` plus `WARM_ACCESS` for reading its first code byte, then warm `source`. Reject the zero address, active precompiles, EIP-8141 protocol verifiers and contracts created in this transaction. Require the source's own runtime code to be nonempty and to start with a byte other than `0xef`.
3. Charge `SEED_PROOF_GAS` before decoding the proof or reconstructing the journal. Verify the [proof](#proof-system) against the [expected journal](#proof-statement).
4. Charge `SETSELFDELEGATE_WRITE_GAS` in execution gas. Using the [EIP-8037](./eip-8037.md#new-parameters) parameters, charge `STATE_BYTES_PER_AUTH_BASE * CPSB` in state gas for the first delegation of a target with empty code. If its nonce and balance are also zero, charge `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` as well. Replacing a `0xef0100` delegation costs zero state gas.
5. At successful frame exit, set the target's code to `0xef0101 || source`. Record the 23-byte indicator as a code change of the target, as in the EIP-8141 [set-delegate operation](./eip-8141.md#set-delegate-operation). The seed proof authorizes this write directly. Preserve the target's nonce, balance and storage. Return empty data and logs without executing wallet code.

A failed execution check reverts the frame. Insufficient gas causes an exceptional halt. EIP-8141 frame charging and rollback apply, including rollback of address warmth.

### Proof statement

For [BIP-32](https://github.com/bitcoin/bips/blob/0d99ffd39fdaf75209c43b1f8ec3fbbc23f10814/bip-0032.mediawiki), generate the master extended private key from the exact seed bytes. Starting at `m`, apply `CKDpriv` in order to each of the `depth` unsigned 32-bit child indices. A set high bit selects hardened derivation. Use compressed SEC1 public keys for non-hardened steps. Depth zero uses the master key itself. Reject an invalid master key or an invalid child at the supplied index. A wallet that skipped an invalid child supplies the index it actually used.

For the presale derivation, interpret `keccak256(seed)` as a big-endian secp256k1 private key. Reject zero and values at or above the curve order.

For the resulting secp256k1 public key `(x, y)`, derive `account = keccak256(be32(x) || be32(y))[12:]`.

`beN` encodes an unsigned integer in exactly `N` big-endian bytes. Addresses are 20 bytes, hashes are 32 bytes, and the domain string is ASCII. In a BIP-32 witness, `seed_len` is 16 through 64 and `depth` is 0 through 255, inclusive. The first byte of a presale witness is `0x00` and its `seed_len` is 1 through 1024, inclusive. Require exactly `seed_len` seed bytes and, for BIP-32, exactly `depth` child indices. Reject truncated input or trailing bytes.

```text
context           = be32(chain_id) || be8(nonce) || source
path              = concatenation of be4(child) for each child index from root to leaf
bip32_witness     = be1(seed_len) || be1(depth) || seed || path || context
presale_witness   = 0x00 || be2(seed_len) || seed || context
intent            = "EIP-8425/recover/v1" || be32(chain_id) || account || be8(nonce) || source
tag               = HMAC-SHA-256(key=seed, message=intent)
public_input_hash = keccak256(intent || tag)
journal           = account || tag || public_input_hash
```

The intent domain identifies the recovery statement first proposed in EIP-8425. Only the 84-byte journal is public output. The verifier reconstructs it using the current chain ID, the frame target as `account`, and the nonce, delegate address and tag from the frame header.

### Proof system

The frame carries a native RISC Zero zkVM 3.2.0 succinct STARK for the [recovery guest](../assets/eip-draft_account_recovery_frames/zk/guest/src/main.rs). The [verifier](../assets/eip-draft_account_recovery_frames/zk/host/src/lib.rs) with its [locked dependencies](../assets/eip-draft_account_recovery_frames/zk/host/Cargo.lock) defines transcript verification for these parameters.

| Parameter | Value |
| --- | --- |
| Guest image ID | `f1432b4cb3d1ced14e1e85f6c5cbeeb3721ce173a283d1b60ee7457e16027669` |
| Inner recursion control root | `361e9e5b78c94f38bce5bb51b4c8c0464ade2e6b1a57500bb857a33443d0d775` |
| Allowed outer control IDs | [Outer control ID list](../assets/eip-draft_account_recovery_frames/zk/allowed-control-ids.hex) |
| Proof system and recursion circuit | `RISC0_STARK:v1__` and `RECURSION:rev1v1` |
| Hash suite and base field | Poseidon2 over Baby Bear, `p = 15 * 2**27 + 1` |
| Trace length, FRI expansion and queries | `2**18`, 4 and 50 |

1. Decode exactly 55,667 little-endian uint32 words (222,668 bytes). Require every word to be below `p` and raw word 32 to equal 18 (zero-based).
2. Compute the receipt claim digest below for a successful halt with no unresolved assumptions. Convert words 0–31 from Montgomery form. Words 0–15 must match the inner root's eight little-endian uint32 words, each followed by zero. Words 16–31 must match the claim digest's sixteen little-endian uint16 limbs.
3. Verify the complete STARK transcript with the pinned recursion circuit and hash suite. Require its reconstructed code Merkle root to be an allowed outer control ID. Reject any failure or trailing data.

For `ReceiptClaim::ok(image_id, journal)`, let `H` be SHA-256 and `Z` be 32 zero bytes. To compute `T(label, children, words)`, hash the concatenation of `H(ASCII(label))`, the 32-byte child digests in order, the words as little-endian uint32s and the child count as a little-endian uint16. Use raw digest bytes throughout.

```text
post   = T("risc0.SystemState",  [Z],                         [0])
output = T("risc0.Output",       [H(journal), Z],             [])
claim  = T("risc0.ReceiptClaim", [Z, image_id, post, output], [0, 0])
```

The list contains one 32-byte outer control ID per line. Hex-decode the 27 lines and concatenate them in file order. The SHA-256 digest of these 864 bytes is `803fd9ac8257ccc709624a6d01b8b969668e88ca9889883df46ad8b62371c33b`.

## Rationale

Some wallets use key derivation schemes outside the scope of the seed proof, such as [ERC-5564](./eip-5564.md) scheme 1 for stealth addresses. If substantial funds remain locked after the protocol stops accepting secp256k1 signatures, the community could review how the affected wallets derived their account keys and how the original holders could prove ownership retrospectively. A later upgrade could then provide a set of STARK verifiers for those derivation schemes.

Starting from the seed supports all BIP-39 word lists and passphrases and leaves presale wallet decryption outside the guest. The presale derivation applies to any account whose key is `keccak256(seed)`. Its 1024-byte seed limit keeps the presale witness within the maximum BIP-32 witness size. The journal binds the request. Authorizing a new request under the same seed requires a fresh HMAC even after the first proof becomes public.

[BIP-44](https://github.com/bitcoin/bips/blob/0d99ffd39fdaf75209c43b1f8ec3fbbc23f10814/bip-0044.mediawiki) defines one layout for a BIP-32 key tree. Ethereum derives an address from the resulting public key, so wallets can use other BIP-32 paths (e.g., the legacy Ledger path `m/44'/60'/0'/i` used with MyEtherWallet and the three-level path `m/44'/60'/a'` accepted by Trezor firmware). Applying BIP-32 to the complete private path lets each owner prove the same relationship between seed and account.

BIP-32 child key derivation has no fixed depth limit, whereas serialized extended keys (`xprv`/`xpub`) store depth in one byte, from 0 (the master key) through 255. Encoding the witness `depth` as one byte matches that bound instead of picking an arbitrary smaller cap, and supports paths far deeper than typical wallets use. At four bytes per child index, the path occupies at most 1,020 bytes in the private witness, and the prover performs at most 255 child key derivations.

This draft uses RISC Zero so implementers can test the recovery proof in Rust and discuss its design ahead of a possible migration to native proof verification. Its hash-based STARK targets post-quantum soundness and supports zero knowledge without a trusted setup. The [proof parameters](#proof-system) describe the configuration used for the test vector and benchmarks.

As of November 2026, Ethereum has no active native verifier for this [recovery statement](#proof-statement). Draft [EIP-8288](./eip-8288.md) reserves `LEANSTARK_SCHEME`, and leanVM's RISC-V and zero-knowledge support is experimental. Once Ethereum supports native verification of post-quantum zero-knowledge proofs, implementers could adapt the guest I/O and recompile the Rust recovery logic for leanVM's RISC-V target. The port would keep the seed and path private and emit the same 84-byte journal. Under the proposed dependency model, `RECOVER` could require a verified leanSTARK dependency in the same transaction matching the recovery program's pinned verification key hash and a digest of the [expected journal](#proof-statement). A fork adopting this design would specify proof and frame encodings and size limits, publish new proof vectors and set gas charges from cross-client benchmarks.

The prover derives the key off-chain. For either derivation, the verifier checks one 222,668-byte proof for `SEED_PROOF_GAS` (2,000,000 gas). At the [EIP-7904](./eip-7904.md) benchmark target of 100 million gas per second, this charge corresponds to 20 ms per verification.

For BIP-32 test vector 1 at `m/0'/1`, the reference verifier (RISC Zero 3.2.0, Rust 1.96.0, release build) ran on an Apple M2 Max alongside other workloads. Each of six runs loaded the same request and proof into memory, performed 10 warm-up checks and timed 101 sequential verifications. Across the 606 timed checks, the median wall time was 11.11 ms, the 95th percentile was 11.61 ms and the maximum was 35.72 ms. Four checks exceeded 20 ms.

This estimate assumes serial verification. Clients can reconstruct each public request from the transaction and verify proofs from different transactions in parallel. Eligibility checks, gas charges and state updates still follow transaction order.

Under [EIP-8141](./eip-8141.md#gas-accounting), the transaction's calldata floor is 12,000 gas plus 64 gas per byte of every RLP-encoded frame. The 222,728 bytes of `RECOVER` frame data alone contribute 14,254,592 gas to the floor. Standard intrinsic gas charges 4 gas per zero byte of `RECOVER` data and 16 per nonzero byte, so its frame-data component can vary between proofs. Both the full floor and intrinsic gas plus declared execution limits must fit the 16,777,216 execution-gas cap. State gas is budgeted separately.

## Backwards Compatibility

The new frame mode requires a hard fork and support from wallets and sponsors. Existing transaction types remain subject to the signature retirement rules in EIP-8425.

## Test Cases

Use the 16-byte seed `000102030405060708090a0b0c0d0e0f` and path `m/0'/1` from BIP-32 test vector 1. Set the chain ID to 1, the target nonce to 0 and the delegate address to `0x1111111111111111111111111111111111111111`. The proof produced by the [test vector generator](../assets/eip-draft_account_recovery_frames/generate_vector.py) must verify against the following public values.

```text
account           = 0x29379f45f515c494483298225d1b347f73d1babf
tag               = 7a8d78fa6bacc0e746028e969e995c83b8f6f59a6765a97608e24bf80808a1f4
public_input_hash = 1ae6dba4f2a351f05a7145a3138abd1f3f1f307b49bd6ddf7cc8fc957a0e61c7
claim_digest      = 1554859e3a982cfa7e683ce518bcbc6b3caba0b6c92c97661df9a9d3ba78cdf6
```

With the same chain ID, nonce and delegate address, repeating the test vector's seed bytes 37 times makes a 592-byte presale seed that must derive account `0xcfdf961591ae453c8f58ee6489bbc6b5f9bb5d48`.

| Case | Expected result |
| --- | --- |
| Retirement is active and the recovery fork has yet to activate | A transaction containing `RECOVER` is invalid |
| This EIP is active and the retirement rules have yet to take effect | A transaction containing `RECOVER` is invalid |
| Both this EIP and the retirement rules take effect in the same block | An otherwise valid recovery transaction can execute in that block |
| An earlier frame switched the target to a `0xef0101` delegation | Recovery reverts before proof verification |
| The migration was rolled back, restoring empty code or a `0xef0100` delegation | The target's code is eligible again |
| The authorized delegate address has different eligible runtime code at frame entry | The same seed proof verifies |
| The frame names a different eligible delegate address from the one authorized by the proof | Proof verification fails after charging `SEED_PROOF_GAS` and the frame reverts |
| Recovery succeeds with delegate address `D` | The target's code is `0xef0101 \|\| D`. Its nonce, balance and storage are preserved. Replaying the proof reverts before verification |

The [guest tests](../assets/eip-draft_account_recovery_frames/zk/host/tests/derivation.rs) cover both derivations, including the BIP-32 master key, wallet-specific paths, index boundaries and a depth-255 path. The [state transition tests](../assets/eip-draft_account_recovery_frames/test_recovery.py) and [verifier tests](../assets/eip-draft_account_recovery_frames/zk/host/tests/receipt.rs) cover gas, malformed proofs and request binding.

## Reference Implementation

The [implementation guide](../assets/eip-draft_account_recovery_frames/README.md) shows how to build the guest, generate and verify a proof, and assemble the frame. Clients may integrate the [Rust verifier](../assets/eip-draft_account_recovery_frames/zk/host/src/lib.rs) or independently implement the [proof verification rules](#proof-system). Both must accept exactly the same request and proof pairs. The [Python model](../assets/eip-draft_account_recovery_frames/recovery.py) illustrates the recovery frame's state transition.

### Prover measurements

The reference implementation ran on an Apple M2 Max with a Rust 1.96.0 release build of the host and the default `r0vm` 3.2.0 executor settings. For the two-step path, `/usr/bin/time -l` measured elapsed time and peak resident set size (RSS) for one run of the [test vector generator](../assets/eip-draft_account_recovery_frames/generate_vector.py), including proof generation and verification.

| Private derivation path | Guest user cycles | Segments | Generate and verify | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| `m/0'/1` (BIP-32 test vector 1) | 6,969,057 | 8 | 15 min 25 s | 9.08 GiB |
| 255 non-hardened steps at index 0 (BIP-32 test vector 1 seed) | 876,566,250 | 882 | — | — |

RISC Zero recursively combines the segment proofs off-chain, so `RECOVER` performs the same verification work at every path depth, checking one 222,668-byte succinct STARK for 2,000,000 gas. The 255-step run measured guest execution only. Both guest execution measurements preceded the two-step proving run.

## Security Considerations

### Recovery authority

An eligible delegated account (excluding `0xef0101 || delegate`) can still be recovered after wallet key rotation if the original seed directly derives its key. For BIP-32, the wallet must also retain or discover the full path. Owners using custom paths should record them with their wallet backups. Owners with only a leaf private key or an extended private key, or whose wallet uses another derivation scheme, must migrate before retirement unless they already have a spending path that remains usable afterward. Installing regular code or switching to a `0xef0101` delegation ends seed recovery, including when a compromised signer migrates first.

The seed proof authorizes the delegate address with any runtime code that meets the source eligibility checks at frame entry. A successful `RECOVER` sets a `0xef0101` delegation, making the account ineligible for further seed recovery. Later calls execute the delegate's current code under EIP-7851. A previously delegated target retains its storage, including any initialization flags, owners, administrators, session keys and module permissions. Before granting authority based on any of these values, the delegate must authenticate that authority against a key or commitment established by the selected delegate.

Installation is the last frame and executes no wallet code. Any later initializer must authenticate the owner against the successor authority. Letting the first caller set the owner exposes the account to takeover.

For example, to recover an EOA `A` with empty storage, the owner generates an ML-DSA key pair and deploys a wallet delegate with the hash of the new public key `pk` embedded in its runtime code. The owner verifies the embedded key hash at that address, then authorizes the address with a seed proof. In a later transaction a sponsor submits `RECOVER` to set the delegation at `A`.

- Owner key fixed in code. From the first operation after recovery, the wallet checks `keccak256(pk)` against the embedded hash and verifies the signature under `pk` over the operation, chain ID, `A` and a replay nonce. This wallet needs no initializer.
- Owner key in storage. The wallet keeps spending disabled until a one-time `initialize(pk, sig)` call succeeds at `A` in a later transaction. Anyone can relay the call. The wallet checks `keccak256(pk)` against the embedded hash and verifies `sig` under `pk` over an initialization message binding the chain ID and `A`. It then stores `pk` as the initial owner key and enables spending.

A hardware wallet may lack an on-device prover. If it supports migration before retirement, the seed can stay on-device. Importing the seed into a separate prover, even offline, exposes every derived account to that host. Keep secrets out of logs, crash dumps and automatic backups. Give the sponsor only the public request and proof.

The proof leaves the sender and payer unbound so an owner can change sponsors. A copied recovery frame can set the same authorized delegate first. If the original transaction is also included, its recovery reverts before proof verification and its payer still pays at least the calldata floor. Private submission can reduce this exposure.

### Cryptographic assumptions

Any seed that derives the 160-bit address under a supported derivation satisfies the proof. Generic quantum preimage search costs about `2**80` evaluations in the idealized query model. Effective security also depends on the entropy of the seed or the mnemonic and passphrase used to generate it. The public tag permits testing a candidate seed without its path. [HMAC key processing](https://www.rfc-editor.org/rfc/rfc2104#section-2) first reduces seeds longer than 64 bytes to their SHA-256 digest. For a fixed intent, padding gives the same tag for seeds of at most 64 bytes that differ only by trailing zero bytes. The proof also binds the address derived from the exact seed bytes.

The backend's 50-query FRI profile has a conjectured 97-bit security target. A quantum knowledge-soundness bound for the full protocol remains open. The guest, recursion verifier, Fiat-Shamir and FRI assumptions and zero-knowledge implementation require independent review. The gas charge is provisional pending cross-client benchmarks.

### Availability of recovery software

Before enabling recovery on mainnet, multiple independent operators should each retain and publish a complete copy of the offline build archive and its SHA-256 manifest. Include the guest and verifier sources, their lockfiles and vendored dependencies, the base image, the pinned toolchains and build tools, offline build instructions, and the guest ELF. Verify that an independent offline rebuild from this archive reproduces both the published ELF SHA-256 digest and the specified guest image ID.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
