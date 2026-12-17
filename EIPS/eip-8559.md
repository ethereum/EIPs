---
eip: 8559
title: leanXMSS Signing Protection Interchange
description: A JSON interchange format for leanXMSS validators and builders to migrate signing protection data between clients.
author: Manu Nalepa (@nalepae)
discussions-to: https://ethereum-magicians.org/t/leanxmss-signing-protection-interchange/30778
status: Draft
type: Standards Track
category: Interface
created: 2026-12-14
requires: 3076, 8483, 8530
---

## Abstract

A standard format for transferring a leanXMSS key's signing history allows validators and builders to easily switch between clients without the risk of signing at a leaf the key already used, or of signing conflicting messages. [EIP-3076](./eip-3076.md) provides this for BLS keys, but leanXMSS keys are stateful: each signature consumes a leaf, which must never be used twice. The interchange format described here extends the one of [EIP-3076](./eip-3076.md) with the leaves used by each key.

## Motivation

[EIP-8530](./eip-8530.md) replaces BLS with leanXMSS for consensus signatures. A leanXMSS key is made of `2**32` one-time keys, called leaves, and every signature is made at one of them. Two signatures over different messages at the same leaf leak part of that leaf's secret, which may be enough for anyone to forge signatures at it. The protocol does not assign leaves to messages: the signer picks the leaf of each signature, and must never pick the same leaf twice.

For a validator or a builder following the protocol correctly, there is, in principle, no risk of reusing a leaf. However, changing clients (from client A to client B, say) creates this risk if client B is unaware of the leaves used by client A.

For example, say a validator signed with client A at leaves 0 to 812, and then switches to client B without giving B a record of these leaves. If B starts from leaf 0, the first 813 messages B signs are made at leaves already used by A, and anyone who saw the messages of both clients may be able to forge signatures for this validator. The same holds for a builder that moves its key to another machine or to another client: its bids are signed with leanXMSS too.

Slashing protection is still needed as well. Two different attestations for the same target epoch, signed at two different leaves, are slashable. A record of the leaves alone does not prevent the slashings that [EIP-3076](./eip-3076.md) protects against, including after time-skew bugs and re-orgs.

Finally, a leanXMSS key signs before any validator client sees it: the proof of possession of [EIP-8483](./eip-8483.md) is signed by the tool that registers the key. Without a record from that tool, the first client of a key does not know which leaves the tool used.

## Specification

### JSON Schema

A valid interchange file is one that adheres to the following JSON schema, and is interpreted according to the [Conditions](#conditions).

```json
{
  "title": "leanXMSS signing history",
  "description": "This schema provides a record of the leaves, blocks and attestations signed by a set of leanXMSS keys",
  "type": "object",
  "properties": {
    "metadata": {
      "type": "object",
      "properties": {
        "interchange_format_version": {
          "type": "string",
          "description": "The version of the interchange format that this document adheres to"
        },
        "genesis_validators_root": {
          "type": "string",
          "description": "Calculated at Genesis time; serves to uniquely identify the chain"
        }
      },
      "required": [
        "interchange_format_version",
        "genesis_validators_root"
      ]
    },
    "data": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "pubkey": {
            "type": "string",
            "description": "The leanXMSS public key of the validator or builder (encoded as a 0x-prefixed hex string)"
          },
          "used_leaf_ranges": {
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "first": {
                  "type": "string",
                  "description": "The first leaf of a range of leaves that may have been used to sign"
                },
                "last": {
                  "type": "string",
                  "description": "The last leaf of this range, included"
                }
              },
              "required": [
                "first",
                "last"
              ]
            }
          },
          "signed_blocks": {
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "slot": {
                  "type": "string",
                  "description": "The slot number of the block that was signed"
                },
                "signing_root": {
                  "type": "string",
                  "description": "The output of compute_signing_root(block, domain)"
                }
              },
              "required": [
                "slot"
              ]
            }
          },
          "signed_attestations": {
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "source_epoch": {
                  "type": "string",
                  "description": "The attestation.data.source.epoch of the signed attestation"
                },
                "target_epoch": {
                  "type": "string",
                  "description": "The attestation.data.target.epoch of the signed attestation"
                },
                "signing_root": {
                  "type": "string",
                  "description": "The output of compute_signing_root(attestation, domain)"
                }
              },
              "required": [
                "source_epoch",
                "target_epoch"
              ]
            }
          }
        },
        "required": [
          "pubkey",
          "used_leaf_ranges",
          "signed_blocks",
          "signed_attestations"
        ]
      }
    }
  },
  "required": [
    "metadata",
    "data"
  ]
}
```

### Example JSON Instance

```json
{
  "metadata": {
    "interchange_format_version": "6",
    "genesis_validators_root": "0x4b363db94e286120d76eb905340fdd4e54bfe9f06bf33ff6cf5ad27f511bfe95"
  },
  "data": [
    {
      "pubkey": "0x9023e9124c4c6a0af5f47af8c4d042dcb93c2341654d727c3d8ec48199d05b04",
      "used_leaf_ranges": [
        {
          "first": "0",
          "last": "0"
        },
        {
          "first": "32768",
          "last": "35776"
        },
        {
          "first": "1610645504",
          "last": "1611415504"
        }
      ],
      "signed_blocks": [
        {
          "slot": "96250",
          "signing_root": "0x4ff6f743a43f3b4f95350831aeaf0a122a1a392922c45d804280284a69eb850b"
        }
      ],
      "signed_attestations": [
        {
          "source_epoch": "3005",
          "target_epoch": "3006",
          "signing_root": "0x587d6a4f59a58fe24f406e0502413e77fe1babddee641fda30034ed37ecc884d"
        },
        {
          "source_epoch": "3007",
          "target_epoch": "3008"
        }
      ]
    },
    {
      "pubkey": "0x1d5a6e0b3c47f2e89a01b6d4c3e2f7a8b9c0d1e2f3a4b5c6d7e8f90a1b2c3d4e",
      "used_leaf_ranges": [
        {
          "first": "0",
          "last": "0"
        }
      ],
      "signed_blocks": [],
      "signed_attestations": []
    }
  ]
}
```

### Conditions

After importing an interchange file with data field `data`, a signer must respect the following conditions:

1. Conditions (1) to (5) of [EIP-3076](./eip-3076.md), for the blocks in `data.signed_blocks` and the attestations in `data.signed_attestations`.

2. Refuse to sign any message at a leaf that lies in any of the `used_leaf_ranges` of that signer's items (as seen in `data`). In pseudocode:

```python3
any(leaf_range.first <= leaf_index <= leaf_range.last
    for item in data
    if item.pubkey == signer_pubkey
    for leaf_range in item.used_leaf_ranges)
```

### Additional Information

- The `interchange_format_version` version is set to 6.

- A signer must refuse an interchange file whose `genesis_validators_root` is not the one of its chain.

- Each item of `used_leaf_ranges` is a range of leaves. Its `first` and `last` are decimal integers between `0` and `2**32 - 1`, and both are included in the range, so `first` is lower than or equal to `last`. Ranges may overlap and come in any order. A key that has not signed yet has no range.

- The ranges of a key must contain every leaf at which the key may have signed, including a leaf reserved for a signature that may have been made. Every leaf outside them is treated as unused.

- A range may contain leaves at which the key never signed: every leaf in a range is treated as used. For example, a client signs the attestation of target epoch `e` at leaf `32768 + e`. Its validator attested to target epochs 3,006 and 3,008, at leaves 35,774 and 35,776, but skipped target epoch 3,007. Leaf 35,775 is unused, yet the client exports a single range for all its attestations, from leaf 32,768 to leaf 35,776, as in the [example](#example-json-instance). An importer never signs at leaf 35,775.

- The `signing_root`s are calculated as in [EIP-3076](./eip-3076.md), with the domain of the fork at which the block or attestation was signed.

- Builder keys use the same format. Their `signed_blocks` and `signed_attestations` are empty.

- A signer may keep records of other messages, such as proposer preferences or execution payload envelopes. These records are not part of the format, and are not transferred.


## Rationale

### Versioning

This format follows version 5 of [EIP-3076](./eip-3076.md), whose keys are BLS keys, so its `interchange_format_version` is 6. A signer that only supports [EIP-3076](./eip-3076.md) refuses this version, instead of reading leanXMSS keys as BLS keys.


## Backwards Compatibility

This specification is not compatible with [EIP-3076](./eip-3076.md). A signer that supports both formats tells them apart by `interchange_format_version`.


## Security Considerations

### Advice for Key Generation Tools

For implementers of tools that generate leanXMSS keys, such as deposit tools, we make the following recommendations:

- A tool that signs with a key it generated, for example to build the proof of possession of [EIP-8483](./eip-8483.md), MUST output an interchange file for this key, whose ranges contain every leaf the tool used.
- A tool that generates a key without signing with it SHOULD output an interchange file for this key, with no range.

### General Recommendations

- To avoid exporting an outdated interchange file -- an action which creates a risk of leaf reuse -- your implementation MUST only allow the signing protection database to be exported when the validator client or signer is _stopped_ -- in other words, when the client or signer is no longer adding new messages to the database.
- Similarly, your implementation MUST only allow an interchange file to be imported when the validator client or signer is stopped.
- A client that exported the history of a key to move it to another client MUST NOT sign with this key again, unless it first imports the history of the key from that other client.
- An interchange file is not authenticated. Anyone who can modify it can remove or shrink a range, and make the importing client reuse leaves. Interchange files should be stored and moved with the same care as the keystores of their keys.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
