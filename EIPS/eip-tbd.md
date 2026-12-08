---
title: Common Signature Representations
description: Provides general guidelines for the representation of signatures and public keys for newly introduced signing algorithms
author: James Kempton (@SirSpudlington)
discussions-to: https://ethereum-magicians.org/t/30689
status: Draft
type: Informational
created: 2026-12-06
---

## Abstract

This EIP provides recommendations for the representation of newly introduced public key and signature types. It also recommends that each new algorithm provides a unique algorithm identifier.

## Motivation

This EIP is an offshoot of [EIP-7932](./eip-7932.md) that was created to make general [EIP-7932](./eip-7932.md) compatibility possible without
having to directly depend on the EIP or provide additional functionality. It provides a smaller subset of requirements
and recommendations that are easily satisfiable by most EIPs. 

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

It is RECOMMENDED that when introducing new signature schemes, EIPs provide:

- A unique ID per introduced algorithm that is less than 127 (0x7F)
- Representations of signatures and public keys that follow the [Defined objects](#defined-objects) section of this EIP.
- A method for handling any malleability concerns.
- Exactly one canonical representation of public keys and signatures

The algorithm ID 127 (0x7F) is reserved as invalid / missing and MUST NOT be used.

### Defined objects

This EIP defines three new objects for the representation of abstract signatures. All objects
have the same serialization of a one byte algorithm ID with a fixed-sized payload per algorithm
type. (`algorithm_id || data`)

#### Autonomous Signatures

An autonomous signature is a fully contained signature that MUST support recovery into its
corresponding public key. Signing algorithms that do not support signature recovery MAY bundle
key data into the signature to support recovery.

#### Detached Signatures

A detached signature is similar to an autonomous signature although the requirement for
public key recovery has been relaxed. Detached signatures SHOULD be in their smallest
representation.

#### Public Key

An abstracted public key type that a detached signature can verify against.

### Public Key fingerprints

When calculating the fingerprint of a public key, implementations SHOULD take the hash of serialized `PublicKey`
object, including it's algorithm type prefix. e.g. `keccak256(public_key)`

## Rationale

### Autonomous / Detached signatures

Abstracting a signature to a generic signature type often introduces problems since applications often expect recoverable signatures.
This either requires enforcing recoverability or creating two separate generic signature types; Previous versions of [EIP-7932](./eip-7932.md)
attempted this to limited success.

### Algorithm IDs < 127

For implementation simplicity, the algorithm ID is described here as a single byte, however, it should be expected
that Ethereum may use more than 126 algorithms throughout its lifetime. Therefore, the most significant bit of the
ID is reserved for future compatibility with a potential migration to ULEB128.

### Fingerprints over address

Addresses are also heavily related to on-chain state. As fingerprints do not necessarily relate to an account, the full 32 byte
hash is used to make fingerprints clearly different from addresses. It also provides a higher preimage and birthday attack
resistance from the 80 bits of security to 128 bits with a quantum advisary.

## Security Considerations

<!-- TODO: Fingerprint collisions -->
<!-- TODO: Fingerprint domain separation -->
Needs discussion.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).

