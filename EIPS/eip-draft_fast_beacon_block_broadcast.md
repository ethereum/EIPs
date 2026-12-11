---
title: Fast Beacon Block Broadcast
description: Disseminate the beacon block body as verifiable chunks over Waggle
author: Csaba Kiraly (@cskiraly)
discussions-to: https://ethereum-magicians.org/t/TODO
status: Draft
type: Standards Track
category: Networking
created: 2026-12-09
requires: 7732
---

## Abstract

The beacon block propagates as a single message on the `beacon_block` gossipsub topic. This EIP replaces that topic with a Waggle topic of the same name, on which the block body travels in chunks. Waggle is a libp2p publish-subscribe protocol for objects that peers reconstruct from pieces. Peers push the chunks to each other, announce and request them until each of them can rebuild the body.

The proposer commits to the chunks with a descriptor, a new field of the block body. A receiver verifies each chunk against the descriptor. It authenticates the descriptor with a small header: the signed beacon block header, the descriptor and the descriptor's inclusion proof against the body root. A node sends this header on a link ahead of the first chunk it sends there, unless the peer has shown that it holds the header. Once a node holds enough chunks, it rebuilds the body, checks it against the body root in the header and validates the block as if it had arrived whole.

This EIP defines two chunking schemes. The plain scheme splits the body into chunks, all of which a node needs. The coded scheme adds one Reed-Solomon parity chunk per data chunk, and any half of a correctly encoded set suffices to rebuild the body.

## Motivation

Under [EIP-7732](./eip-7732.md) beacon blocks are small, because the execution payload travels on its own. Post-quantum signatures make them large again. [EIP-8530](./eip-8530.md) replaces BLS with XMSS and puts a STARK proof of the block's attestations in each block. The blocks of a post-quantum devnet with such a proof were 184 to 206 KB. Without aggregation, a block carries each attester's XMSS signature of 1,894 bytes. In a design that caps the attesting set at 16,384 seats, one slot's attestations hold 512 signatures, which is 0.97 MB, and a block after a missed slot holds up to 1,024, which is 1.94 MB.

Attesters need the block before the attestation deadline. A block sent as one gossipsub message scales poorly with its size. Each hop transfers the whole block before it forwards any of it. A peer cannot cancel the duplicates already in flight to it. The proposer sends a whole copy to each of its mesh peers, and these copies share its uplink. A proposer on a home connection is the slowest case.

Sending the body in chunks lets each hop forward a chunk as soon as it has verified it, and a duplicate costs one chunk rather than the whole block. [EIP-8411](./eip-8411.md) gives the execution payload such a mechanism, with a commitment in the bid that makes each chunk verifiable on its own. The block needs a commitment of its own, and a way for that commitment to reach a node before the chunks.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Parameters

| Constant | Value |
| --- | --- |
| `MAX_BLOCK_CHUNK_SIZE` | `2**14` (16,384 bytes) |
| `MAX_BLOCK_CHUNKS` | `2**11` (2,048) |
| `BLOCK_CHUNK_INCLUSION_PROOF_DEPTH` | `ceillog2(MAX_BLOCK_CHUNKS)` (11) |
| `CHUNKING_SCHEME_PLAIN` | `ChunkingScheme(0)` |
| `PLAIN_CHUNK_SIZE` | `2**14` (16,384 bytes) |
| `CHUNKING_SCHEME_RS` | `ChunkingScheme(1)` |
| `RS_CHUNK_SIZE` | `2**14` (16,384 bytes) |
| `RS_MAX_GF8_DATA_CHUNKS` | `2**7` (128) |
| `BODY_CHUNKS_INCLUSION_PROOF_DEPTH` | `floorlog2(get_generalized_index(BeaconBlockBody, "body_chunks"))` |
| `MAX_BLOCK_BODY_SIZE` | Set by the fork that activates this EIP |
| `MAX_REQUESTS_PER_PEER` | `1` |

The first three constants bound the message format: up to 2,048 chunks of up to 16 KiB. Changing them requires new messages and a new topic. `MAX_BLOCK_BODY_SIZE` bounds the serialized body. The fork that activates this EIP sets it at or above the largest body its validity rules allow, and low enough that the serialized `SignedBeaconBlock` fits within `MAX_PAYLOAD_SIZE`. The format covers a body of `MAX_PAYLOAD_SIZE`, which takes 640 plain or 1,282 coded chunks.

### Custom types

| Name | SSZ equivalent | Description |
| --- | --- | --- |
| `ChunkIndex` | `uint16` | Index of a chunk within its set, `0` through `chunk_count - 1` |
| `Chunk` | `ByteList[MAX_BLOCK_CHUNK_SIZE]` | One piece of the chunked body. In the plain scheme, this is a contiguous slice of the serialized body. |
| `ChunkingScheme` | `uint8` | Identifies how the body is split into chunks and rebuilt |

### Commitment

The block body gains a descriptor of its chunks:

```python
class BlockChunksDescriptor(Container):
    scheme: ChunkingScheme
    chunk_count: uint64
    chunk_size: uint64
    chunks_root: Root


class BeaconBlockBody(ProgressiveContainer):
    ...
    body_chunks: BlockChunksDescriptor  # [New in this EIP]
```

`body_chunks` is a new active field of the progressive container, after the existing fields. Added to the Gloas body, which has 13 active fields, its generalized index under [EIP-7916](./eip-7916.md) is 360, so `BODY_CHUNKS_INCLUSION_PROOF_DEPTH` is 8 and the proof's subtree index is 104.

`chunk_size` is the length of every chunk but the last, which may be shorter unless the scheme requires it full. `chunks_root` is the `hash_tree_root` of a `Vector[Bytes32, MAX_BLOCK_CHUNKS]` whose first `chunk_count` entries are the SHA-256 hashes of the chunks in index order. Its other entries are zero unless the scheme assigns them.

Consensus fixes only the field and its type, and the state transition does not check its values. A block whose descriptor is invalid, or does not match its body, is valid if it is otherwise valid, and may then be obtainable only by request. A scheme identifier fixes the scheme's rules, so changing them requires a new identifier. This EIP assigns `CHUNKING_SCHEME_PLAIN` and `CHUNKING_SCHEME_RS`, and later EIPs may assign more. A descriptor is valid for a node if the node implements its scheme and `is_valid_block_chunks_descriptor` holds:

```python
def is_known_block_chunking_scheme(scheme: ChunkingScheme) -> bool:
    return scheme in (CHUNKING_SCHEME_PLAIN, CHUNKING_SCHEME_RS)


def compute_plain_chunk_count(length: uint64) -> uint64:
    return (length + PLAIN_CHUNK_SIZE - 1) // PLAIN_CHUNK_SIZE


def compute_rs_data_chunk_count(length: uint64) -> uint64:
    # The serialized body and its 8-byte length, in whole chunks
    return (8 + length + RS_CHUNK_SIZE - 1) // RS_CHUNK_SIZE


def is_valid_block_chunks_descriptor(descriptor: BlockChunksDescriptor) -> bool:
    if not is_known_block_chunking_scheme(descriptor.scheme):
        return False
    if not (
        0 < descriptor.chunk_count <= MAX_BLOCK_CHUNKS
        and 0 < descriptor.chunk_size <= MAX_BLOCK_CHUNK_SIZE
    ):
        return False
    if descriptor.scheme == CHUNKING_SCHEME_RS:
        return (
            descriptor.chunk_size == RS_CHUNK_SIZE
            and descriptor.chunk_count % 2 == 0
            and descriptor.chunk_count // 2 <= compute_rs_data_chunk_count(MAX_BLOCK_BODY_SIZE)
        )
    # CHUNKING_SCHEME_PLAIN
    return (
        descriptor.chunk_size == PLAIN_CHUNK_SIZE
        and descriptor.chunk_count <= compute_plain_chunk_count(MAX_BLOCK_BODY_SIZE)
    )
```

A proposer SHOULD use a scheme that its peers implement: a node ignores the header of a block whose scheme it does not implement, and obtains the block by request.

### Chunking

The proposer MUST derive the chunks and the descriptor as below. The chunks carry the serialized body with `body_chunks` set to `BlockChunksDescriptor()`, so the descriptor never commits to itself. `hash` is SHA-256. Plain chunks are `PLAIN_CHUNK_SIZE` bytes long, except the last, which may be shorter but is not empty, with no padding. Coded chunks hold the serialized body prefixed with its length as an 8-byte little-endian integer and padded with zeros to `K` whole chunks of `RS_CHUNK_SIZE`, followed by the `K` parity chunks that `rs_encode` returns.

```python
def get_chunked_body(body: BeaconBlockBody) -> BeaconBlockBody:
    chunked = body.copy()
    chunked.body_chunks = BlockChunksDescriptor()
    return chunked


def compute_block_chunks(
    body: BeaconBlockBody,
    scheme: ChunkingScheme,
) -> List[Chunk, MAX_BLOCK_CHUNKS]:
    assert is_known_block_chunking_scheme(scheme)
    data = serialize(get_chunked_body(body))
    assert len(data) <= MAX_BLOCK_BODY_SIZE
    if scheme == CHUNKING_SCHEME_RS:
        k = compute_rs_data_chunk_count(len(data))
        data = uint_to_bytes(uint64(len(data))) + data
        data += b"\x00" * (k * RS_CHUNK_SIZE - len(data))
        data_chunks = [
            Chunk(data[i * RS_CHUNK_SIZE:(i + 1) * RS_CHUNK_SIZE]) for i in range(k)
        ]
        return data_chunks + rs_encode(data_chunks)
    # CHUNKING_SCHEME_PLAIN
    chunks = []
    for i in range(compute_plain_chunk_count(len(data))):
        start = i * PLAIN_CHUNK_SIZE
        chunks.append(Chunk(data[start:start + PLAIN_CHUNK_SIZE]))
    return chunks


def compute_block_chunks_descriptor(
    body: BeaconBlockBody,
    scheme: ChunkingScheme,
) -> BlockChunksDescriptor:
    chunks = compute_block_chunks(body, scheme)
    leaves = [hash(chunk) for chunk in chunks]
    leaves += [Bytes32()] * (MAX_BLOCK_CHUNKS - len(leaves))
    return BlockChunksDescriptor(
        scheme=scheme,
        chunk_count=len(chunks),
        chunk_size=RS_CHUNK_SIZE if scheme == CHUNKING_SCHEME_RS else PLAIN_CHUNK_SIZE,
        chunks_root=hash_tree_root(Vector[Bytes32, MAX_BLOCK_CHUNKS](leaves)),
    )
```

The proposer sets `body.body_chunks` to `compute_block_chunks_descriptor(body, scheme)`, then computes the state root and signs the block as usual. Each chunk is disseminated in a `BlockChunk`, whose `chunk_inclusion_proof` is the Merkle branch of the leaf `hash(chunk)` at `index`:

```python
class BlockChunk():
    index: ChunkIndex
    chunk: Chunk
    chunk_inclusion_proof: Vector[Bytes32, BLOCK_CHUNK_INCLUSION_PROOF_DEPTH]
```

A receiver checks a chunk against the descriptor:

```python
def verify_block_chunk_inclusion_proof(
    block_chunk: BlockChunk,
    descriptor: BlockChunksDescriptor,
) -> bool:
    return is_valid_merkle_branch(
        leaf=hash(block_chunk.chunk),
        branch=block_chunk.chunk_inclusion_proof,
        depth=BLOCK_CHUNK_INCLUSION_PROOF_DEPTH,
        index=block_chunk.index,
        root=descriptor.chunks_root,
    )


def is_valid_block_chunk_length(
    descriptor: BlockChunksDescriptor,
    index: ChunkIndex,
    length: uint64,
) -> bool:
    if descriptor.scheme == CHUNKING_SCHEME_RS or index + 1 < descriptor.chunk_count:
        return length == descriptor.chunk_size
    return 0 < length <= descriptor.chunk_size
```

The descriptor reaches a node in a `BlockChunksHeader`, which the proposer fills from the signed block, its descriptor and the descriptor's Merkle branch in the body:

```python
class BlockChunksHeader():
    signed_block_header: SignedBeaconBlockHeader
    body_chunks: BlockChunksDescriptor
    body_chunks_inclusion_proof: Vector[Bytes32, BODY_CHUNKS_INCLUSION_PROOF_DEPTH]


def get_subtree_index(generalized_index: GeneralizedIndex) -> uint64:
    return uint64(generalized_index % 2**floorlog2(generalized_index))


def verify_body_chunks_inclusion_proof(header: BlockChunksHeader) -> bool:
    gindex = get_generalized_index(BeaconBlockBody, "body_chunks")
    return is_valid_merkle_branch(
        leaf=hash_tree_root(header.body_chunks),
        branch=header.body_chunks_inclusion_proof,
        depth=BODY_CHUNKS_INCLUSION_PROOF_DEPTH,
        index=get_subtree_index(gindex),
        root=header.signed_block_header.message.body_root,
    )
```

A node rebuilds the body from all `chunk_count` plain chunks, concatenated in order, or from any `K = chunk_count // 2` distinct coded chunks with `rs_decode`, where the first 8 bytes of the data chunks give the body length `L`. It MUST then check, in order:

1. Under the coded scheme, `0 < L <= MAX_BLOCK_BODY_SIZE` before any other use of `L`, and `compute_rs_data_chunk_count(L) == K`.
2. The bytes, under the coded scheme the `L` bytes after the length, deserialize as a `BeaconBlockBody`.
3. Its `body_chunks` is `BlockChunksDescriptor()`.
4. Under the coded scheme, `compute_block_chunks_descriptor(body, CHUNKING_SCHEME_RS)` equals the header's descriptor.
5. With `body.body_chunks` set to the header's descriptor, `hash_tree_root(body)` equals the header's `body_root`.
6. The block formed below serializes to at most `MAX_PAYLOAD_SIZE` bytes.

If a check fails, the chunk set is invalid. Check 4 regenerates the parity and the whole tree even from the data chunks alone, so nodes agree on a set's validity whichever chunks they hold. The block is the `SignedBeaconBlock` with the rebuilt body and the header's slot, proposer index, parent root, state root and signature.

#### The Reed-Solomon code

`rs_encode(data_chunks)` takes `K` data chunks of equal length, each a multiple of 64 bytes, and returns `K` parity chunks. `rs_decode(chunks, K)` takes any `K` distinct chunks of a correctly encoded set and returns the `K` data chunks. They form a systematic Reed-Solomon code with the layout of Leopard-RS, over GF(2^8) when `K <= RS_MAX_GF8_DATA_CHUNKS` and over GF(2^16) otherwise. The [reference implementation](../assets/eip-draft_fast_beacon_block_broadcast/rs_scheme.py) defines the code, which fixes the parity bytes. Implementations can use the fast transform of Lin, Al-Naffouri, Han and Chung, as the Leopard-RS libraries do.

### Networking

This EIP removes the `beacon_block` gossipsub topic: under the fork digests of the fork that activates it and of later forks, nodes MUST NOT subscribe to it or publish on it. Blocks travel instead over Waggle, the libp2p publish-subscribe protocol for objects that peers rebuild from pieces (`/waggle/1.0`), which nodes MUST implement. The topic ID is the UTF-8 encoding of `/eth2/{fork_digest}/beacon_block/ssz_snappy`, with `fork_digest` formatted as in gossipsub topic names, and a block goes on the topic of its epoch's fork digest. Nodes subscribe around fork transitions as they do to gossipsub topics. A Waggle message carries an `objectID` and, optionally, `piecesMetadata` and `pieces`. Waggle leaves their meaning, validation and forwarding to the application, as defined below. `BeaconBlocksByRange` and `BeaconBlocksByRoot` are unchanged.

#### Messages

Each Waggle message on the topic carries one message:

| Waggle field | Content |
| --- | --- |
| `objectID` | The block's root, the `hash_tree_root` of its `BeaconBlock` (32 bytes), or the byte `0x00` for a `Graft` or `Prune` |
| `piecesMetadata` | A one-byte kind, then the message of that kind, SSZ serialized; for a chunk, a header or a `Prune`, the kind byte alone |
| `pieces` | For a chunk, a single `BlockChunk`, and for a header, a `BlockChunksHeader`, SSZ serialized and compressed with Snappy block compression; empty or absent otherwise |

| Kind | Message |
| --- | --- |
| `0x02` | `Graft` |
| `0x03` | `Prune` |
| `0x04` | `Have` |
| `0x05` | `Want` |
| `0x09` | A chunk |
| `0x0A` | `BlockError` |
| `0x0E` | A header |

```python
class Graft():
    answer: boolean

class Have():
    block_root: Root
    flags: Bitvector[8]  # bit 0: offer, bit 1: claim_all, bit 2: complete
    bits: ByteList[MAX_BLOCK_CHUNKS // 8]

class Want():
    block_root: Root
    bits: ByteList[MAX_BLOCK_CHUNKS // 8]

class BlockError():
    block_root: Root
    code: uint8
```

A `Have` with `offer` clear is a holding: the sender holds and validated the chunks in `bits`. In a holding, `claim_all` says the sender can rebuild the body, and `complete` that it needs no more chunks. With `offer` set, the `Have` offers the chunks for request, and the other flags are ignored. A peer's first `Have` about a block, even an empty one, says it tracks the block. A `Want` requests the chunks in `bits`, and each chunk it names is one request. In `bits`, chunk `i` is bit `i % 8` of byte `i // 8`, least significant bit first, with no trailing zero bytes.

A `BlockError` says that the sender stopped disseminating the block after a shared failure (Block state), and why:

| `code` | Reason |
| --- | --- |
| `0` | Unspecified |
| `1` | Reconstruction failed: one of the checks 1 to 4, or 6, of the Chunking section |
| `2` | The rebuilt body does not match the header's `body_root`: check 5 of the Chunking section |
| `3` | The block is invalid |

A node MUST NOT send an unassigned code, and reads an unknown one as `0`. A node that receives a `BlockError` SHOULD, for the rest of the block's tracking window, send the sender no more chunks of the block or requests for them, including those already queued, and need not serve its requests for them. It SHOULD request from other peers at once the chunks of the block it still awaits from the sender, and does not count its outstanding requests for them as unanswered. A `BlockError` carries no proof, so a node MUST NOT stop tracking or rebuilding the block, or penalize the sender, because of one.

Unlisted kinds and the other bits of `flags` are reserved for later changes. A node MUST NOT send an unassigned kind, MUST send unknown bits as zero, and MUST ignore them on receipt. A mechanism that changes how a message is read applies only towards a peer that set its bit in a `Have`.

Each chunk is compressed with Snappy on its own, and the commitment covers the uncompressed chunks. With `max_chunk_length` the length of a `BlockChunk` whose chunk is `MAX_BLOCK_CHUNK_SIZE` bytes long, and `max_compressed_len` as defined for gossipsub, nodes MUST NOT send, and MUST treat as malformed, messages beyond these limits:

- The encoded Waggle message, with its framing, is at most `max_compressed_len(max_chunk_length) + 1024` bytes long, which is also Waggle's maximum message size for the topic.
- The Snappy header of `pieces` declares at most `max_chunk_length` bytes, checked before decompressing, and `pieces` is at most `max_compressed_len` of that length. A header's `pieces` declares exactly the fixed size of a `BlockChunksHeader`.
- `piecesMetadata` is at most 768 bytes long.

#### Block state

A node tracks a block from when its header passes the checks below until `MAXIMUM_GOSSIP_CLOCK_DISPARITY` after the end of the slot after the block's: the block's tracking window. The proposer tracks its block from publication, and records its slot and proposer index as for an accepted header. A node that validates the whole block within the window without tracking it, for example from `BeaconBlocksByRoot`, SHOULD track it with the header formed from the block if the descriptor is valid for it and no header with the block's slot and proposer index was accepted before, and then records them as for an accepted header. A node that still lacks the body of a tracked block when it needs the block MAY obtain it with `BeaconBlocksByRoot`.

For each tracked block, a node keeps the header, the valid chunks it holds, and the following per peer:

- the chunks the peer is known to hold: named in a holding, or sent either way between the node and the peer. A chunk sent behind the header before the peer's first `Have` counts only if that `Have` names it;
- the chunks it offered, and whether it set `complete`;
- whether it tracks the block, which it shows by a `Have`;
- whether it holds the header, which it shows by sending the header, a `Have` or a chunk, or by having been sent the header.

A node forgets these records about a peer, and the `Have`s it remembers from that peer, when the connection ends or either end's subscription to the topic ends, as it does a relation, and starts them anew when both are subscribed again. The duplicate check of the Validation section and the rule against sending a peer a chunk twice count from then.

A node checks a received header as follows, with `header = block_chunks_header.signed_block_header.message`. The `beacon_block` topic's checks named below are the [EIP-7732](./eip-7732.md) gossip checks that read only the slot, the proposer index, the parent root and the signature, applied to the header.

- _[REJECT]_ `hash_tree_root(header)` equals the message's `objectID`.
- _[IGNORE]_ No header with this slot and proposer index was accepted before. This replaces the topic's first-block check.
- _[IGNORE]_ The topic's slot checks pass, and the block's tracking window has not ended.
- _[IGNORE]_ The header arrived on the topic of its epoch's fork digest.
- _[IGNORE]_ The block's parent has been seen.
- _[REJECT]_ The block's parent passes validation, the block's slot is higher than its parent's, and the current finalized checkpoint is an ancestor of the block.
- _[REJECT]_ The proposer index is valid.
- _[REJECT]_ `verify_body_chunks_inclusion_proof(block_chunks_header)`.
- _[IGNORE]_ The node implements the scheme of `block_chunks_header.body_chunks`.
- _[REJECT]_ `is_valid_block_chunks_descriptor(block_chunks_header.body_chunks)`.
- _[REJECT]_ The proposer's signature is valid, as the topic checks it over the block, which has the same signing root.
- _[REJECT]_ The proposer index is the expected proposer for the slot.

A node that accepts a header records its slot and proposer index and tracks the block. It MAY keep a header that failed only an _[IGNORE]_ check on its slot or its parent, once the header passed the checks that need no parent, its signature included, and check it again later. It MUST bound the headers it checks or keeps, and the chunks held behind them, per peer and in total, and drops both at the end of their slot. Two `SignedBeaconBlockHeader`s with valid signatures, the same slot and proposer index and different roots are evidence for a proposer slashing.

Once the node holds all plain chunks or any `chunk_count // 2` coded ones, it rebuilds the block as the Chunking section describes. Under the coded scheme, the chunks it lacked then become valid, and it announces and serves them. It applies the `beacon_block` topic's gossip checks to the block, except those the header passed, and handles a block that passes as one received on that topic. Rules that refer to a block passing that validation refer to this one. A block that fails an _[IGNORE]_ check MAY be queued, as a whole block would be.

A failed reconstruction, a body that does not match the header, a block that fails a _[REJECT]_ check and a block found invalid at import are shared failures: they read only the block and its parent's post-state, so every node reaches them. After one, unless it has already stopped, the node stops disseminating the block: it makes no further attempt to rebuild it and penalizes no peer for it; for the rest of the tracking window it sends no `Have`, `Want` or chunk of the block, including those already queued, and serves none of its chunks, whatever the Dissemination section says; and it sends one `BlockError` with the failure's code to each peer known to track the block, now or later. It obtains the block with `BeaconBlocksByRoot` if it still needs it.

A node that holds the whole block MAY derive its chunks with `compute_block_chunks`. If they match the descriptor, it announces and serves them, without pushing them.

#### Validation

Waggle topics have no gossipsub validation. A node checks each message as follows: _[IGNORE]_ drops it, and _[REJECT]_ drops it and SHOULD penalize the sender. A dropped message is neither used nor forwarded, except the `Have`s and chunks kept as described below.

- _[REJECT]_ The message is within the size limits, and `piecesMetadata` is not empty.
- _[IGNORE]_ The kind is known. The node MUST NOT penalize the sender for the kind.
- _[REJECT]_ The message is well-formed. `piecesMetadata` is the kind byte alone for a chunk, a header or a `Prune`, and otherwise deserializes as its kind. `pieces` is present for a chunk or a header and empty or absent otherwise. `objectID` is `0x00` for a `Graft` or `Prune`, the `block_root` of a `Have`, `Want` or `BlockError`, and 32 bytes long for a chunk or a header. The checks below skip a `Graft` or `Prune`.
- _[REJECT]_ For a header, `pieces` declares the length of a `BlockChunksHeader`, checked before decompressing, and decompresses and deserializes. A header identical to a tracked block's, with the same `objectID` and on the same topic, is then dropped without penalty, and its sender holds the header. Any other header goes through the header checks of Block state instead of those below.
- _[IGNORE]_ The node tracks the block whose root is the `objectID`. Otherwise the Untracked blocks section applies, except to a chunk that arrived behind its block's header on the same link. The node holds such a chunk, within the bounds of Block state, while the header is checked or kept, and checks it as below once the header passes, before it announces the block. It drops the chunk without penalty if the header is ignored and not kept, and with the header if the header is rejected.
- _[IGNORE]_ The message arrived on the topic of the block's epoch's fork digest.
- _[REJECT]_ For a chunk, `pieces` declares at most `chunk_size + 358` bytes, `chunk_size` being the descriptor's and 358 bytes the other fields of a `BlockChunk`, checked before decompressing, and decompresses and deserializes.

For a `BlockChunk` `chunk` of a tracked block, with `descriptor` the `body_chunks` of the block's header:

- _[REJECT]_ `chunk.index < descriptor.chunk_count`, and `is_valid_block_chunk_length(descriptor, chunk.index, len(chunk.chunk))`.
- _[IGNORE]_ The node has not accepted a chunk with this index of this block from the sender before. A sender may resend once a chunk that the node's first `Have` did not name, so the node MAY penalize only further repeats. Chunks dropped with a header the node did not accept do not count.
- _[REJECT]_ `verify_block_chunk_inclusion_proof(chunk, descriptor)`. A node that holds the chunk at that index MAY compare the chunks instead.

A `Have` whose `bits` name a chunk at or beyond `descriptor.chunk_count` is rejected, and such bits in a `Want` are ignored. No check applies to the `flags` of a `Have` or the `code` of a `BlockError`: a node MUST NOT drop a message, or penalize its sender, for a bit or a code it does not know.

##### Untracked blocks

A node drops the messages about a block it does not track, and buffers none of their chunks, except as follows.

- **`Have`.** The node SHOULD remember a peer's `Have`s about the block, with their topic, for up to two slots, within bounds it MUST set, for example a few blocks per peer. From a remembered offer, it SHOULD request a chunk, which comes behind the header as the Header first rule says, and the node tracks the block once the header passes. A node that dropped that peer's header without keeping it SHOULD instead request the block by root, as below. If the block stays unknown, the node SHOULD request it with `BeaconBlocksByRoot` from the peers that sent `Have`s about it. It MUST deduplicate these requests, and MUST rate-limit them per peer and in all. Once it tracks the block, it checks the remembered `Have`s as above, takes those that pass as if they had just arrived, and drops the others without penalty.
- **A block the node holds whole, with an invalid descriptor or a scheme the node does not implement.** The node does not track the block's chunks, and drops `Have`s about it without penalty.
- **Chunks.** Peers send chunks only behind the block's header or to nodes that sent a `Have` about the block, so a chunk of an untracked block is unexpected. The node SHOULD NOT penalize the sender if it dropped the block's header from that peer or stopped tracking the block recently, and MAY slightly penalize it otherwise.

#### Dissemination

A node disseminates the chunks of the blocks it tracks to its peers on the topic. Whom it pushes to, when it pushes, announces and serves, and whom it asks for a chunk are scheduling choices. The Reference Implementation section recommends a schedule, and a node MAY choose differently. The rules below apply in every case.

Each node keeps a push relation on the topic: a set of peers that push chunks to each other. A node proposes the relation with a `Graft`, and keeps at most one unanswered `Graft` per peer. A node that receives a `Graft` forgets its own unanswered `Graft` to that peer, then accepts the `Graft` or refuses it with a `Prune`. It answers an accepted `Graft` with a `Graft` that has `answer` set, unless it had a `Graft` outstanding to that peer or the received `Graft` answers a relation already held. A relation lasts from its acceptance until either side sends a `Prune`, the connection ends or either side leaves the topic. A `Prune` also clears an unanswered `Graft`, as do the end of the connection and of either side's subscription. A node sends its `Graft`s and `Prune`s to a peer in order, dropping none.

- **Header first.** A node MUST send a block's header to a peer ahead of the first chunk of the block that it sends on that link, unless the peer is known to hold the header, and SHOULD NOT send the header otherwise. `Have`s and `Want`s need no header ahead of them.
- **Holdings.** A node MUST send a holding of the chunks it holds, even of none, to each peer when it starts tracking the block, to each peer that subscribes or joins the relation later, and to each peer whose first `Have` about the block arrives. It MUST send a holding of each new chunk, right away, to each relation peer it does not push the chunk to. A `Have` MUST NOT name a chunk the sender does not hold.
- **Requests.** A node SHOULD NOT keep more than `MAX_REQUESTS_PER_PEER` requests outstanding with a peer that has not said it serves more. A request is outstanding until that peer's chunk arrives or the node's timeout for it passes. A node that can rebuild the body, or holds the block, MUST NOT send further `Want`s for it.
- **Serve.** A node MUST send the requested chunks it holds to the requester, unless the requester is known to hold them or has set `complete`, and SHOULD send them right away. The requester need not track the block. A node MAY ignore a peer's further requests while the chunks of `MAX_REQUESTS_PER_PEER` of its requests are queued or being sent to it. A chunk queued or sent to a peer answers that peer's request for it.

A node MUST NOT send a peer a chunk unless the peer is known to hold the block's header or the header goes ahead of the chunk. It MUST NOT send a peer the same chunk twice, except to resend once a chunk that it sent behind the header and that the peer's first `Have` did not name.

### Open questions and future considerations

- The recommended schedule's values come from the simulations cited in the Rationale and were not tuned for the block. There, relays with 500 Mbps or more pushed each chunk to 6 peers, and the proposer pushed each coded chunk once. The coded scheme has not yet shown a gain over the plain one at the simulated sizes.
- A block could reference the attestations that nodes already hold instead of carrying them.
- The header's kind `0x0E` is free in the proposals for the execution payload's topic, and has to stay free there.
- The chunks, the schemes and the messages restate those that an update of EIP-8411 proposes for the execution payload, with five differences in their formats: the largest chunk size (256 KiB there), the body limit, the header and its kind, the error codes, and the fields that take a single value for the block. If both EIPs are adopted, the shared definitions could be stated once.

## Rationale

**Why the whole body, for any fork.** The EIP chunks the serialized body, whatever it holds, so one mechanism serves every fork whose blocks grow. Two post-quantum designs show the range. EIP-8530 keeps aggregation: each block carries one STARK proof of its attestations, and the blocks of a post-quantum devnet were 184 to 206 KB, most of it that proof. The proof is one byte list, so slices of it under the block root could carry it without a new commitment (see the alternatives below). A design without aggregation instead carries each attester's XMSS signature of 1,894 bytes, spread over the block's attestations: 0.97 MB for one slot's 512 signatures, and 1.94 MB for the 1,024 a block can hold after a missed slot. Its bulk sits in several lists whose number and lengths vary from block to block, and it needs the chunks more: in the simulations below, a block sent whole reached no node within 3 seconds at 0.62 MB, and none within the slot at 1.23 MB. Chunking the body rather than named fields serves both designs, and later ones, without a change to this EIP.

**Why the body carries the descriptor.** A receiver can verify a chunk on its own only against a commitment that the proposer signed. The proposer signs only the block root. A descriptor in the body is under that root, and an inclusion proof against the body root lets a receiver check it with the signed block header alone. This follows the blob sidecars of Deneb, which carry the signed block header and an inclusion proof of their commitment, and [EIP-8101](./eip-8101.md), which commits to the chunks of the execution payload in the body in the same way. Only the body changes, and the body changes at every fork anyway. The chunks carry the body with the descriptor set to zero, so the descriptor never commits to itself.

_The descriptor's root in `BeaconBlock` and `BeaconBlockHeader`._ A sixth field of type `Root` would let the header be the signed block header and the descriptor, without an inclusion proof. This saves 224 bytes on each copy of the header, the proof less the root, about 10 percent of it under XMSS. A zero root equals the padding leaf it replaces, so the roots of earlier blocks, and of the latest block header that the state holds, would not change at the fork. But the block header is shared across forks by proposer slashings, light-client headers, the sidecars of earlier forks, the state and the Beacon API, and each of them would need a type per fork.

_A second signature over the descriptor._ The proposer could sign the descriptor in a message of its own. This adds a signature to each proposal and, under XMSS, a one-time leaf per slot that the validator must protect against reuse. It also shows only that the proposer signed the descriptor, not that the descriptor describes the signed block.

_Slices of the body's tree under the block root._ Each chunk could carry a Merkle branch from a slice of a large field to the block root, with no new field. This needs no consensus change, and it fits a block whose bulk is one byte list, such as a single STARK proof. It is tied to the layout of that field. A block whose bulk sits in several lists, such as the signatures of several attestations, needs a branch per list. Parity chunks have no branch, so there is no erasure coding and no reconstruction of missing chunks in the network.

_A blinded header with the descriptor of the large fields._ The descriptor could commit to the chunks of the body's large fields only, and the header could be the signed block with those fields replaced by their roots, as a blinded block holds a payload header. All gossip checks of the block could then run on the header, before any chunk. The header would be larger, and the EIP would have to name the large fields of each fork's body. Chunking the whole body works for any body.

**Why a Merkle commitment.** A Merkle tree over the chunks is cheap enough to build when the proposer signs the block, and one root makes each chunk verifiable on its own. Its SHA-256 hashes need no trusted setup and no pairing. Alternatives such as KZG would put proof generation on the proposer's critical path, and their proofs lack post-quantum security.

**Why consensus does not check the descriptor.** Checking the descriptor in the state transition would make chunking part of consensus. Every scheme would need a fork. The body root already authenticates the body, however a node obtained it. A proposer whose descriptor does not match its body makes nodes carry chunks that rebuild no valid block, as the Security Considerations describe. A valid block whose chunks do not rebuild it then reaches nodes only by request.

**Why a scheme identifier.** One byte per block identifies how to derive the chunks, how to rebuild the body and which descriptor values are valid. A proposer can choose the scheme per block. Since consensus checks the body against the body root and never the scheme, a scheme that fits the descriptor and the messages can be deployed in client releases. A node that does not implement a block's scheme ignores its header and fetches the block by root, so the block arrives late at that node. Proposers have an incentive to wait for nodes to upgrade.

**Why this EIP restates the formats of the payload's chunks.** An update of EIP-8411 proposes the same descriptor, chunk message, schemes, code and message encoding for the execution payload. This EIP restates them under the block's names, with the same layouts and the same values except the largest chunk size, the body limit, the header and its message kind, the error codes, and the message fields that take a single value for the block. The two topics can then share one implementation of the chunks, the schemes and the code, and the block's rules do not change when the payload's do.

_Requiring EIP-8411._ This EIP could reference EIP-8411's definitions rather than restate them. The definitions it would reference are part of a proposed update of EIP-8411, not of the EIP as it stands, and the block's rules would change with every later change to the payload's.

_A plain format of the block's own._ The block could use a simpler format: plain chunks only, with no code. A node missing its last chunks could then get them only from the peers holding those particular chunks, and no node could rebuild a missing chunk.

**Why the header travels ahead of a peer's first chunk.** A node must hold the header to verify any chunk, and to know that the block is worth tracking. Sending the header on a link ahead of the first chunk guarantees that a peer receives the header before any chunk, so no message asks for a header. A peer that has sent a `Have` about the block holds the header, so a node stops sending it the header once the peer has announced the block. The author simulated the header's forms in a network of 100 nodes, each with 50 peers, with a block of 206 KB. With the header ahead of the first chunk on a link, a node received about 7 copies of it in a data centre and 10 to 11 at home. Four other forms were considered:

- _The header ahead of any message about the block._ A node announces a block to every peer when it starts to track it, so the header would cross nearly every link, once towards the end that tracks the block later. A node with 100 peers would then receive about 50 copies, about 115 KB under XMSS.
- _A gossipsub topic of its own for the header._ Flooding the header there as well took the same time as sending it only ahead of the first chunk on a link, and each node received about 6 more copies of it.
- _The header in every chunk._ Each chunk then carries the signed block header, the descriptor and its proof, about 2.3 KB under XMSS, which is 14 percent of a 16 KiB chunk.
- _The header as one of the chunks._ It would save the header's bytes but not its delay, since a node can verify no other chunk before it.

The header is a `SignedBeaconBlockHeader` with the descriptor and its proof. Two headers of one slot and proposer are therefore the evidence of a proposer slashing as they are.

**Why chunks can follow the header before the peer tracks the block.** Under EIP-8411 a node pushes a chunk only to peers that announced they track the payload, because the beacon block reaches them first. No chunk reaches a node before the block's header. If a node waited for each peer's `Have` before pushing, each hop would add a round trip and the header's checks. Pushing right behind the header lets the receiver check the header and then the chunks in the order they arrive. The receiver holds the chunks only while it checks the header, or within the bounds of the headers it keeps.

**Why the block's checks wait for the body.** The header checks cover what the header holds: the proposer, its signature and the block's place in the chain. Checks on the body, such as the operation limits and the bid, run on the rebuilt block. A proposer can therefore make the network carry a body that fails them. Each node tracks only the first header of a slot and proposer, so this is one body per slot, and a second, different header would be slashable.

**Why the payload waits for the rebuilt block.** EIP-8411 has nodes verify the payload's chunks against the bid in the block. The bid is in the body, so a node tracks the payload once the block is rebuilt and passes its checks, as it would track it after receiving the whole block. A blinded header, as above, would let the payload start before the block's last chunk.

**Why a fixed chunk size of 16 KiB.** A block's size is set by its fork's design rather than by its proposer. It is about 200 KB when the block carries one proof of its attestations, and 0.97 to 1.94 MB when it carries each attester's signature. Within a fork it varies by about a factor of two with participation and missed slots, apart from rare large operations such as slashings, whereas an execution payload can be nearly empty or fill the gas limit. A chunk size chosen per block, or a fixed number of chunks, would adapt to a variation that the block does not have.

The author simulated segmented broadcast of the execution payload over gossipsub. Latency depended on chunk size more than on count. At 1 MiB it reached its floor at about 16 KiB per chunk, at every size tested 16 KiB chunks gave lower latency than 32 KiB chunks, and a fixed chunk size performed better than a fixed count. In the block's simulations below, 16 KiB chunks served both ends of the range: 186 KB in 12 chunks reached 99 percent of the nodes within 0.62 seconds in each of three networks, and blocks of 1.23 and 2.46 MB went in 76 and 151 chunks. The index, SSZ offset, inclusion proof and object ID total 393 bytes per message before the kind, framing and compression, about 2.4 percent of a 16 KiB chunk.

**Why chunks of at most 16 KiB.** The format admits no larger chunk than the schemes use. A node must accept a message on the topic before it can check a chunk against the block's header, so the largest chunk sets the largest message a node accepts: about 20 KiB, where chunks of up to 256 KiB would need about 300 KiB. A scheme with larger chunks would change the chunk message, and every node would have to accept the new message before any proposer used the scheme.

_Room for larger chunks._ The update of EIP-8411 that proposes this format for the execution payload admits chunks of up to 256 KiB. The room lets a later scheme cut a fixed number of chunks even from an envelope at the size limit, which suits an object whose size varies as much as a payload's. The block has no such range, and the room would cost it a message limit about 15 times larger. If the execution payload, and the block-level access lists of [EIP-7928](./eip-7928.md) should they travel on their own, are chunked with that format, the block might use the same limit, so that one format serves every topic.

**Why a body limit per fork.** Bounded only by the networking limit, a proposer's header could make every node carry 10 MiB of plain chunks, or about 20 MiB coded, that rebuild no valid block. A fork's validity rules bound the size of its body. With `MAX_BLOCK_BODY_SIZE` at or just above that bound, such chunks cost nodes about what the largest valid body does. A lower value would keep some valid blocks off the topic, so the bound is the largest valid body, not a typical one. Each fork that changes the body sets the value again. The format's limits stay at the networking limit, so a fork that raises the value needs no new format.

**Why 2,048 chunk indices.** The index limit follows `MAX_PAYLOAD_SIZE`, the networking limit that a block sent whole cannot exceed either. At that limit the coded scheme needs 1,282 chunks, and 2,048 is the next power of two, which fixes a chunk's inclusion proof at 11 hashes. A limit of 512 would cover the 238 coded chunks of a 1.94 MB block and save 64 bytes per chunk, 0.4 percent of it. But `MAX_BLOCK_BODY_SIZE` differs per fork and can be far larger than a typical block, and indices sized for the networking limit cover the body of every fork without a change of format.

**Why a coded scheme.** A receiver missing the last few plain chunks can get them only from peers holding those particular chunks. With coding, every new index helps until the node holds `K` distinct chunks, so more peers can supply the last chunk a node needs. The proposer generates `K` extra parity chunks and the network carries them. A receiver decodes if it lacks data chunks, then regenerates the parity and hashes the set to check the commitment. Any half of a correctly encoded set suffices; a lower rate would cost the proposer more upload and a higher one would tolerate fewer missing chunks. The length prefix and the zero padding give every coded chunk the same length, a multiple of the 64-byte blocks of GF(2^16), so a receiver checks one length for every chunk.

**Why the Leopard-RS layout.** Every node needs the whole body and can check the recovered data by regenerating the parity and comparing the root, so a binary field suffices without an algebraic commitment. Maintained C++ and Go libraries implement both fields, and their encoders and decoders take time proportional to `n log n` for `n` chunks. GF(2^16) handles sets above 256 chunks, and GF(2^8) is faster for smaller sets. Defining the code by its values lets implementers check their results independently of the library they use.

**Why Waggle and these messages.** Waggle makes the block the unit of dissemination: peers exchange bitmaps of the chunks they hold, push new chunks to peers that lack them, and request missing chunks directly. All chunks of a block share one object ID, so each chunk carries only its index and inclusion proof. Each Waggle topic uses its own streams, so block chunks do not queue behind messages on gossipsub topics, nor delay them. Waggle leaves peer scoring to the application, so penalties follow the validity rules of this EIP. A holding and an offer are distinct messages: a node tells the peers that push to it what it holds, so that they stop pushing it, without inviting them to request what they may be pushing to it.

**Why the messages leave out some fields.** The messages that the update of EIP-8411 proposes carry fields for objects that nodes take only in part, such as data columns. These are the object type and index in each object's identifier, a `Join` that declares a node's interest, custody and duty, and the colour, family and direction of each push relation. A `Want` also carries flags for standing requests and for verifying a peer's claim, and a hop count for forwarded requests. On the block's topic each of these fields takes a single value, since every node rebuilds the whole block as soon as it can. Leaving them out shortens the messages and leaves nothing in them to check.

_Keeping every field._ One decoder would then read the block's and the payload's messages. The fields would carry nothing on this topic, and each would need a check of its one value.

**Why a push relation and a push budget.** A node pushes within a small set of peers that push to it in turn, as gossipsub does within its mesh. The set is kept per topic rather than per block, so it is in place before a block starts. A node pushes a chunk only until `PUSH_BUDGET` of its relation peers hold it, counting the peer that sent it. Early in a block's dissemination few peers hold a chunk and it is pushed, and later most do, so pushing stops without a timer. A node does not push the chunks that became valid through reconstruction, because many of its peers are then close to reconstruction too, and many such pushes would arrive as duplicates. Its peers request the chunks they need, the rarest first.

**Why these push budgets.** The author simulated a network of 1,000 nodes, each with 100 peers, from data centres to home connections of 50 Mbps down and 25 Mbps up, with a home node proposing. The background traffic of the slot shared the links. Relays pushed each chunk to 4 peers, or to 6 if their uplink was 500 Mbps or more, and the proposer to 2, with 16 KiB plain chunks and the header sent ahead of the first chunk on each link. The simulated header was the block less its signatures, 6,534 bytes, and the chunks carried the signatures alone, so the sizes below are those of the signatures. The simulations used an earlier XMSS signature of 2,404 bytes, so their 1.23 MB block held one slot's signatures and their 2.46 MB block those of a block after a missed slot; at 1,894 bytes these are 0.97 and 1.94 MB, and a block of 1.94 MB was simulated as well. In each of three networks, a block of 0.62 MB reached 99 percent of the nodes within 1.0 second. A block of 1.23 MB reached 99 percent within 1.2 to 2.0 seconds and every node within 3.0 seconds, the last at 2.4 to 3.0 seconds, although in four runs of one network the last node took up to 3.1 seconds. A block of 1.94 MB reached 95 to 99 percent of the nodes within 3 seconds, and 99 percent within 2.9 to 3.9 seconds. A block of 2.46 MB reached 93 to 94 percent of the nodes within 3 seconds, and 99 percent within 3.7 to 4.0 seconds. Sent as one gossipsub message with its header, the 0.62 MB block reached no node within 3 seconds, and the 1.23 MB and 2.46 MB blocks reached no node within the 12-second slot, in each of the three networks. The proposer's uplink carried whole copies to its mesh peers and to the peers that requested the block after an announcement, all at once, so every copy finished late.

The proposer pushes each chunk to fewer peers than a relay. A home proposer's uplink is the narrowest link of the block's path, and every chunk must cross it at least once. In the same simulations, a proposer that pushed each chunk once, coded or not, reached fewer nodes within 3 seconds at 2.46 MB in each of the three networks. At 1.23 MB it left 1 to 5 nodes past 3 seconds in five of its six runs.

The slowest nodes were those on home connections, whose downlinks also carried the payload and the data columns. In one of the three networks, with the coded scheme and a proposer that pushed each chunk once, a 2.46 MB block reached 91 percent of the nodes within 3 seconds. Without the payload and the data columns on the links, it reached every node within 2.6 seconds. Doubling the home downlinks brought 95 percent within 3 seconds. Relays that pushed each chunk to 2 peers rather than 4, or that pushed the chunks they rebuilt, changed that share by less than 1 percent. In these simulations the payload travelled as 64 gossipsub messages of 16 KiB. Where it travelled as one message of 1 MiB instead, as EIP-7732 sends it, the same 2.46 MB block, in plain chunks with a proposer that pushed each twice, reached every node within 3.0 seconds in each of three networks, with 99 percent by 2.5 to 2.8 seconds and the last node at 2.9 to 3.0 seconds. With the coded scheme and a proposer that pushed each chunk once, 99.7 to 99.9 percent of the nodes had it within 3 seconds. Where the payload travelled instead as chunks with the same rules and scheme as the block's, 99 percent of the nodes had the block within 3 seconds in each of the three networks in plain chunks, and in two of them with the coded scheme; 1 to 8 home nodes still lacked it at 3 seconds. The slot's other traffic, more than the block's dissemination, set this tail. A block of 1.94 MB, in plain chunks with a proposer that pushed each twice, reached every node within 3 seconds in each of the three networks, whether the payload travelled as one message, with 99 percent by 2.0 to 2.3 seconds, or as chunks, with 99 percent by 2.3 to 2.5 seconds.

**Why serving is limited per peer.** A node that had to serve every request right away could be made to queue a whole block for each peer that requests all of its chunks at once. Honest nodes keep at most `MAX_REQUESTS_PER_PEER` requests outstanding with a peer that has not said it serves more, so a node can ignore the requests beyond that without slowing them down, which bounds what it has queued for a peer. What a node has to serve is a floor: a node may serve more, and once a flag says so, its peers can ask it for several chunks at once.

**Why scheduling is left to nodes.** Whom a node pushes a chunk to, when it announces and whom it asks change neither what is valid nor what its peers must accept. Leaving them to nodes lets clients adopt better scheduling one release at a time, without a fork and without waiting for their peers. A mechanism that changes what receivers accept needs receivers to support it first. A flag in the peer's `Have` about an earlier block can then say which peers do, and a mechanism that needs a message of its own can use another kind, which nodes that do not know it ignore. Neither needs a new version of the topic.

**Why a node says that it stopped.** A node that stops disseminating a block after a shared failure falls silent. Its peers would keep pushing it chunks, and wait out `REQUEST_TIMEOUT` for the chunks they asked it for. A `BlockError` lets them move on at once. It carries no proof, so it only lets the sender withdraw itself, which it could do by falling silent, and no node drops a block because of it.

**Why the gossipsub topic is removed.** The topic would carry each block a second time, whole, competing with the chunks for the same links. Every block can be chunked, since the plain scheme accepts a body of any size up to the limit. Nodes that miss the chunks fetch the block by root.

**Why blocks are tracked for the slot after their own.** A node that misses a block in its slot needs it in the next slot at the latest, to follow the chain. Tracking it for that slot lets the node still get the chunks from its peers rather than request the whole block.

## Backwards Compatibility

The block body gains a field, the `beacon_block` gossipsub topic is removed, and nodes must support the block's Waggle topic, so this change is not backwards compatible and requires a fork.

## Reference Implementation

### Recommended schedule

The following schedule works within the rules of the Dissemination section, and the Open questions say how the simulations cited in the Rationale differed from it. Its parameters are not part of consensus, and nodes MAY use different values.

| Name | Recommended value | Description |
| --- | --- | --- |
| `D` | `8` | Number of relation peers a node aims for |
| `D_LO` | `6` | Number of relation peers below which a node proposes new relations |
| `D_HI` | `12` | Number of relation peers at which a node accepts no new relation and prunes back to `D` |
| `PRUNE_BACKOFF` | `60` seconds | Time after a `Prune` between the node and a peer during which the node neither proposes the relation to that peer nor accepts it |
| `HEARTBEAT` | `700` milliseconds | Interval of relation upkeep and of announcements to peers outside the relation |
| `PUSH_BUDGET` | `4` | Number of relation peers a node brings each chunk to, counting those that hold it already |
| `PROPOSER_PUSH_BUDGET` | `2` | Number of copies of each chunk the proposer pushes |
| `GOSSIP_PEERS` | `6` | Number of peers outside the relation a node announces to at each heartbeat, at least |
| `GOSSIP_FACTOR` | `0.25` | Share of the peers outside the relation a node announces to at each heartbeat, if more than `GOSSIP_PEERS` |
| `ASK_WINDOW` | `200` milliseconds | Time after which a requested chunk can also be requested from another peer |
| `REQUEST_TIMEOUT` | `500` milliseconds | Time after which a requested chunk can be requested again, not counting the time to send it |
| `REQUEST_TIMEOUT_PER_BYTE` | `16` microseconds | Time added to `REQUEST_TIMEOUT` for every byte of the chunk |
| `MAX_UNANSWERED_REQUESTS` | `1` | Number of requests a peer can leave unanswered before it is not sent requests anymore |

A node keeps about `D` relation peers, and disseminates the chunks of the blocks it tracks as follows:

- **Relation.** A node accepts a `Graft` if it already holds the relation with that peer or holds fewer than `D_HI` relations, and otherwise answers with a `Prune`. After sending or receiving a `Prune`, a node does not propose the relation to that peer within `PRUNE_BACKOFF`, and answers that peer's `Graft` within it with a `Prune`. The backoff outlasts the connection. At each `HEARTBEAT`, a node with fewer than `D_LO` relation peers proposes the relation to random other peers that it has no unanswered `Graft` to and no backoff for, as many as it lacks to `D`, and a node with `D_HI` or more prunes random relation peers until it holds `D`.
- **Push.** When a chunk becomes valid at the node, the node SHOULD send it right away to relation peers that are not known to hold the chunk, were not sent it and did not set `complete`, as many as `PUSH_BUDGET` minus the number of relation peers known to hold it, whether or not they are known to track the block. It prefers the peers that hold or were sent the fewest chunks of the block, with ties broken at random. The node SHOULD NOT push the chunks that became valid through reconstruction under the coded scheme, or that it derived from a whole block it received: it only announces them and serves them on request.
- **The proposer.** When the proposer publishes the block, it pushes `PROPOSER_PUSH_BUDGET` copies of each chunk to distinct relation peers, each copy to the peer sent the fewest chunks, and every chunk's first copy before any chunk's second. It does not wait for its peers' `Have`s. If it has fewer relation peers, it pushes to its other peers on the topic. It sends its offers about the block to a peer behind the chunks of the block it queued to that peer, so that the peer does not request them.
- **Announce.** To a peer that subscribes, joins the relation or sends its first `Have`, the node SHOULD also offer the chunks it holds, in addition to the holding that the Dissemination section requires. It SHOULD also offer each new chunk to the relation peers it does not push the chunk to. At each `HEARTBEAT`, it SHOULD also offer the chunks that each block gained in the last three heartbeats to random peers outside the relation, `GOSSIP_PEERS` of them or `GOSSIP_FACTOR` of them if that is more, and to every peer outside the relation at the third heartbeat after the block last gained a chunk, spreading these offers evenly over the time to the next heartbeat rather than sending them at once. An offer leaves out the chunks the peer is known to hold or was sent, and is not sent if none are left, nor to a peer that set `complete`. Once the node holds enough chunks to rebuild the body, it SHOULD send its relation peers a holding with `claim_all` and `complete` set, right away, and set both in its later holdings about the block.
- **Request.** The node SHOULD request the chunks it lacks from peers that offered them, with `Want`s, the chunks that the fewest peers are known to hold or offered first, and each chunk from one peer at first. A chunk not received within `ASK_WINDOW` MAY also be requested from another peer that offered it. A chunk not received within `REQUEST_TIMEOUT`, plus `REQUEST_TIMEOUT_PER_BYTE` for every byte of the chunk, SHOULD be requested again, possibly from another peer, and the first request is then no longer outstanding. The node SHOULD prefer peers that answered its requests, and MAY stop requesting from a peer that left `MAX_UNANSWERED_REQUESTS` requests unanswered, until the peer sends it chunks it lacked.
- **Send order.** The node sends its other messages to a peer ahead of the chunks queued to it, except as the proposer rule says. It drops a queued chunk that the peer has named in a `Have` since, and the chunks and offers of a block queued to a peer that has set `complete`.

### The coded scheme

A [reference implementation](../assets/eip-draft_fast_beacon_block_broadcast/rs_scheme.py) of the coded scheme defines the Reed-Solomon code and computes it from that definition by Lagrange interpolation. It reproduces test vectors for the code and for the scheme, computed with a Leopard-RS library.

## Security Considerations

Chunks carry no signatures. Their authenticity derives from the descriptor, which the inclusion proof binds to the body root of a header with a valid proposer signature. A node checks each chunk against the header of a block it tracks and forwards only valid chunks, so unsigned chunk spam is filtered at the first hop.

A header costs its receiver a signature check. A header with an invalid signature or proof is rejected and its sender penalized. A valid header is accepted only once per slot and proposer, so a proposer can make a node track at most one block per slot. A second valid header is slashable.

A peer can push chunks behind a header before the receiver tracks the block. The receiver holds them only while it checks that header, or within the bounds of the headers it keeps, and drops them with their slot. A peer whose header is rejected is penalized, and its chunks are dropped.

A peer can send `Have`s about made-up blocks, which a node remembers and whose blocks it requests. The bound on what a node remembers and for how long limits this, together with the deduplication and rate limit on these requests. A remembered `Have` holds at most `MAX_BLOCK_CHUNKS` bits. A `Have` is a claim of the peer about itself. Its holdings decide which chunks the node pushes to that peer and, since a node pushes each chunk to a few peers only, to which of its other peers. Its offers decide which chunks the node requests from it. A false `Have`, `claim_all` or `complete` can delay a block, but never makes an invalid chunk pass. For example, under the recommended schedule, `PUSH_BUDGET` relation peers whose holdings name every chunk of a block use up the push budget of every chunk, so the node pushes none of them. The node still offers its chunks to its other relation peers and serves their requests, so the block still spreads from it, by request rather than by push.

Per-index equivocation is not possible: two distinct chunks that both verify at the same index against the same `chunks_root` would imply a collision in the Merkle tree, so at most one chunk per index can propagate for a given block. The `chunk.index` bound against `chunk_count` matters because `is_valid_merkle_branch` reads only the low `BLOCK_CHUNK_INCLUSION_PROOF_DEPTH` bits of the index. Without the bound, the same chunk could propagate again at a larger index with the same low bits.

A node checks the descriptor against the format's limits and the scheme's rules before tracking the block, and the length of each chunk against the descriptor. A header can therefore make the node carry at most `chunk_count` chunks of at most `chunk_size` bytes each: up to `MAX_BLOCK_BODY_SIZE` bytes rounded up to whole chunks under the plain scheme, and up to `2 * compute_rs_data_chunk_count(MAX_BLOCK_BODY_SIZE)` chunks of `RS_CHUNK_SIZE` bytes under the coded scheme.

A node ignores a header for a scheme it does not implement. The node cannot tell whether the identifier denotes a new scheme or no scheme at all, and rejecting the header would penalize peers that upgraded first. The proposer of such a block delays only its own block at that node.

A proposer can commit to chunks that do not rebuild its body, or to parity that does not match its data. Each node may then carry the whole chunk set and spend a reconstruction attempt before it finds the mismatch. Under the coded scheme, a node attempts reconstruction at most once per chunk set, and choosing different chunks from that set gives the same verdict, as the inclusion proofs bind every chunk to the commitment. The node stops disseminating the chunks, does not penalize its peers and fetches the block by root. The same holds for a body that fails the block's checks after it is rebuilt. Either way, a proposer can make every node carry such a chunk set, up to the bound above, without a penalty for any peer, as no node can tell it from a valid set before rebuilding it. The `beacon_block` gossipsub topic checks the block's operation limits before forwarding it, so this cost is new, though the bound above limits it. Each node tracks one block per slot and proposer, so a proposer can do this once per slot, and a second, different header would be slashable. A valid block whose chunks do not rebuild it then reaches nodes only by request.

Waggle does not interpret requests, so it cannot bound them. As a node sends a peer each chunk at most once, apart from one resend, until its records about the peer reset, a peer can make it upload about one copy of each block's chunk set each time.

Nodes check message size limits before parsing. A node decompresses a chunk only for a block it tracks, or one whose header it is checking, after checking the declared length. These checks bound both the encoded and the decompressed message size.

A node can send a `BlockError` about a valid block. Its peers that follow the recommendation then stop exchanging that block's chunks with it and request from other peers the chunks they had requested from it. This removes only the sender from the block's dissemination, and no node stops tracking or rebuilding the block because of it.

Peers can propose relations to fill a node's push relation, up to `D_HI` under the recommended schedule, and then push nothing, or offer chunks they do not serve. The node proposes relations to random peers and requests chunks from any peer that offered them, so such peers delay the block, possibly past its deadline, rather than withhold it, as long as the node reaches a peer that serves it. A node MAY penalize a peer that proposes and ends relations too often. A node MAY also keep part of its relation for peers it proposed the relation to, as gossipsub keeps peers on outbound connections in its mesh, so that peers that propose relations cannot fill all of it. A peer that sends `Graft`s and does not read the answers makes them queue at the node, which drops none of them, so a node MAY close the connection to a peer whose queued `Graft`s and `Prune`s exceed a bound.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
