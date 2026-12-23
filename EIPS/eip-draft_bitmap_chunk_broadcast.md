---
title: Bitmap-Based Chunk Broadcast
description: Exchange the beacon block's chunks with bitmaps of held chunks, pushes and requests
author: Csaba Kiraly (@cskiraly)
discussions-to: https://ethereum-magicians.org/t/bitmap-based-chunk-broadcast/30909
status: Draft
type: Standards Track
category: Networking
created: 2026-12-23
requires: 7732, 8554
---

## Abstract

[EIP-8554](./eip-8554.md) splits the beacon block into chunks that a node can verify one by one, and sends them over gossipsub. This EIP keeps those chunks and replaces the way in which nodes exchange them. Nodes tell each other which chunks they hold with bitmaps. A node pushes or offers its chunks to a small set of peers, and requests the chunks it still lacks.

The messages and rules need only a few properties of the transport below them. This EIP defines their use over Waggle, a libp2p publish-subscribe protocol for objects that peers rebuild from pieces. It changes no consensus object.

## Motivation

EIP-8554, Fast Beacon Block Broadcast, sends the beacon block as chunks over gossipsub. In the simulations described in the Rationale, that carries the attestation signatures of a normal slot of [EIP-8558](./eip-8558.md), 0.58 MB, and those of two slots, 1.16 MB, to 99 percent of the nodes within 3 seconds, from each of the three proposers simulated. These sizes are for signatures of 2,264 bytes, the size in the consensus specifications' Izar upgrade. EIP-8558 itself gives 1,894. A block can hold up to four slots' signatures after missed slots, which is 2.32 MB. When a proposer on a home connection sent blocks with 1.74 or 2.32 MB of signatures that way, some of them reached no node in 3 seconds.

Those are the blocks that follow missed slots. If such a block is late as well, its slot can be missed too, and the next block is no smaller. With the rules of this EIP, blocks with 2.32 MB of signatures reached 99 percent of the nodes within 2.7 seconds in every simulated slot, from a home proposer too.

The gain is in reliability for large blocks sent from slow links. It is not in bandwidth: the median home node received 1.3 to 3.4 copies of the block with EIP-8554's recommended forwarding, and 1.8 to 4.0 with these rules.

The rules need messages that gossipsub does not have, so they are a separate step. Waggle is the preferred transport for them. The rules do not depend on it, so that another could carry them if the fork chooses one.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Constants

| Constant | Value |
| --- | --- |
| `MAX_REQUESTS_PER_PEER` | `1` |
| `PRUNE_BACKOFF` | `60` seconds |

`MAX_BLOCK_CHUNKS`, `BlockChunksHeader`, `BlockChunk`, and the terms _accepted_ header or chunk, _chunk period_ and _failed_ block are those of EIP-8554. `max_compressed_len` is that of the consensus networking specification.

### What changes in EIP-8554

| EIP-8554 | Under this EIP |
| --- | --- |
| Constants, Types, Block body, Splitting the body, Checking a header and a chunk | Unchanged |
| Gossipsub topic | Replaced by Topic and Transport |
| Proposing a block | Unchanged, except that Publishing a block below replaces the publishing on the topic |
| Receiving a header, Receiving a chunk (with Headers and chunks that arrive early) | The checks are unchanged, except the one named in Receiving a chunk below. The sections below replace the rules on forwarding, and on holding and dropping chunks. The rules on queuing a header stay. The paragraphs on dropped messages and on `IDONTWANT` fall away. |
| Rebuilding the block | Unchanged, except that Failed blocks below replaces the rules on which chunks a node stops sending and which it serves. The definition of a failed block stays, and so do the rules not to penalize peers for chunks that passed the checks and not to treat the block as invalid only because it could not be rebuilt. A node that obtained the block whole MUST NOT request its chunks, as Sending below says. |
| Recommended forwarding | Removed |
| Optional Reed-Solomon scheme | Unchanged |

### Topic

This EIP removes the gossipsub topic `beacon_block`. From the fork that activates this EIP, nodes MUST NOT subscribe to it or publish on it. Nodes MUST instead subscribe to the `beacon_block` topic of the transport described below.

### Messages

A node sends each message to one peer. Every message has a kind:

| Kind | Message | Content |
| --- | --- | --- |
| `0x02` | `Graft` | Proposes or accepts a push relation |
| `0x03` | `Prune` | Refuses or ends a push relation; no fields |
| `0x04` | `Have` | Names chunks the sender holds |
| `0x05` | `Want` | Requests chunks |
| `0x09` | `BlockChunk` | One chunk |
| `0x0A` | `BlockError` | Says that the sender stopped exchanging the block |
| `0x0E` | `BlockChunksHeader` | The block's header |

```python
class Graft(Container):
    answer: boolean


class Have(Container):
    block_root: Root
    flags: Bitvector[8]
    bits: ByteList[MAX_BLOCK_CHUNKS // 8]


class Want(Container):
    block_root: Root
    bits: ByteList[MAX_BLOCK_CHUNKS // 8]


class BlockError(Container):
    block_root: Root
    code: uint8
```

**`flags` of a `Have`:**

| Bit | Name | Meaning |
| --- | --- | --- |
| 0 | `offer` | If clear, the `Have` is a _holding_: the sender holds the chunks in `bits`. If set, it is an _offer_: the sender will also send them on request. |
| 1 | Reserved | Sent as zero, ignored on receipt |
| 2 | `complete` | In a holding: the sender needs no more chunks of the block. Such a node, the proposer included, SHOULD set it in every holding of the block. |

**`bits`.** Chunk `i` is bit `i % 8` of byte `i // 8`, least significant bit first. `bits` MUST NOT end with a zero byte. An empty `bits` names no chunk. A holding can be empty. A node MUST ignore an empty offer. An empty `Want` requests the block's header.

**`code` of a `BlockError`:**

| Code | Meaning |
| --- | --- |
| `0` | Unspecified |
| `1` | The chunks do not rebuild a block |
| `2` | The rebuilt body does not match the header |
| `3` | The block is invalid |

A node MUST NOT send a kind or a code that is not listed, and MUST send the other bits of `flags` as zero. On receipt, it MUST ignore a message of an unknown kind and unknown bits of `flags`, MUST read an unknown code as `0`, and MUST NOT penalize the sender for any of them.

A message that is malformed or exceeds a size limit is rejected. As in EIP-8554, a line marked _[IGNORE]_ or _[REJECT]_ states a condition that has to hold. If it does not, the node drops the message, unless a rule lets it keep it, and for _[REJECT]_ it SHOULD also penalize the sender.

### State

A node keeps the following. It forgets what it keeps about a peer when the connection ends or when either of them leaves the topic, except which chunks it sent the peer, and how many times, whether it answered an empty `Want` of the peer, in which steps of Asking for a header it asked the peer, and the backoff described below. It keeps these by peer ID: the backoff until it runs out, the steps for as long as it keeps a `Have` about the block, and the others until the block's chunk period ends.

For the topic:

- its _relation peers_, the peers with which it has a push relation, as described in the next section, and which of these relations it proposed itself. If two proposals crossed, both peers proposed the relation;
- the peers whose answer to a `Graft` it awaits.

For each block whose header it has accepted, until the block's chunk period ends:

- the header and the chunks it has accepted;
- for each peer:
  - the chunks the peer _holds_: those that the peer named in a `Have` or sent, and those that the node sent it;
  - the chunks the peer has offered;
  - whether the peer set `complete`;
  - whether the peer _follows_ the block: it has sent a `Have` about it;
  - whether the peer _has the header_: it has sent the header, a chunk or a `Have` about the block, or the node has sent it the header;
  - the chunks it requested from the peer that are _outstanding_. A request ends when the chunk arrives from any peer, when the node gives up waiting for it, or when the peer sends a `BlockError`.

What a peer holds only grows, with two exceptions, for chunks that the node sent the peer only once and that can have been lost. The node no longer counts such a chunk as held by the peer, until a later `Have` names it or the node sends it again:

- **Lost on the way.** The node sent the chunk before their current connection, or before either of them last joined the topic, and the peer's first holding about the block since then does not name it. That holding names every chunk the peer holds, except those that a proposer leaves out.
- **Dropped by the peer.** The peer requests the chunk with a `Want`, and no `Have` of the peer has named it. The node sends it again only on request.

Neither applies to a chunk that the peer itself sent.

### Push relations

A push relation is symmetric: each of the two peers pushes or offers chunks to the other. A node _pushes_ a chunk when it sends it without a request for it.

- **To propose** a relation, a node sends a `Graft` with `answer` clear, and awaits the peer's answer. It MUST NOT do so while it awaits an answer from that peer or already has a relation with it.
- **To end** a relation, or a proposal, a node sends a `Prune`. The relation is over, and the node no longer awaits an answer. It can do this at any time, and SHOULD end a proposal that the peer has not answered within a bounded time.

| On receiving | While awaiting the peer's answer | In a relation with the peer | Otherwise |
| --- | --- | --- | --- |
| `Graft`, `answer` clear | The relation starts. No answer is sent. | Send a `Graft` with `answer` set. | Accept: the relation starts, and the node sends a `Graft` with `answer` set. Or refuse: send a `Prune`. |
| `Graft`, `answer` set | The relation starts. | Ignore it. | Send a `Prune`. |
| `Prune` | Stop awaiting. | The relation ends. | Ignore it. |

A node MUST send its `Graft`s and `Prune`s to a peer in order, and MUST NOT drop any. It MAY close the connection to a peer whose queued `Graft`s and `Prune`s exceed a bound.

**Backoff.** For `PRUNE_BACKOFF` after a node sends a peer a `Prune` or receives one from it, the node MUST NOT propose a relation to that peer. It remembers this by peer ID, also when the connection ends or either of them leaves the topic. Whether it accepts a proposal from the peer in that time is its choice.

**Reserved places.** A node MUST reserve at least one place among its relation peers for peers to which it proposed the relation itself. It MUST respect this when it accepts proposals and when it ends relations because it has too many. While the relations it proposed itself, together with its proposals that await an answer, are fewer than the reserved places, the node MUST propose more, if there are peers it can propose to, even if it has enough relation peers otherwise. It cannot propose to a peer during the backoff. A relation that the node proposed, or a proposal of its own that awaits an answer, fills one reserved place. A node that limits the number of its relation peers MUST count against the limit, when it accepts a proposal, its relation peers, all its proposals that await an answer, and the reserved places that are not filled.

### Publishing a block

The proposer follows EIP-8554's steps for proposing a block, except that it does not publish on the gossipsub topic. It holds the header and all chunks, and sends them by the rules of the next sections. It MAY leave out of its `Have`s the chunks that it has not begun to send.

### Receiving a header

On a `BlockChunksHeader`, a node MUST run EIP-8554's checks for a received header. It drops a header identical to one it accepted before without a penalty, and records that the sender has the header. When it accepts a header, it MUST:

1. check the chunks of the block that it held, and the `Have`s about the block that it kept;
2. send every peer on the topic a holding of the chunks it holds, even if there are none. The proposer of the block sends it only to its relation peers.

### Receiving a chunk

On a `BlockChunk`, a node MUST run EIP-8554's checks for a received chunk, with one change. Instead of ignoring a chunk that it accepted before, it ignores one that the same sender has sent it before and that passed the checks then.

If the checks pass, the node records that the sender holds the chunk, and SHOULD at once send the sender a holding that names it. This confirms that the chunk arrived. Then:

- If the node had accepted the chunk before, from another peer, it drops this copy without a penalty.
- Otherwise it accepts the chunk, and MUST at once apply **Push or offer** below. If it had requested the chunk from another peer, which has not sent it, it SHOULD also send that peer a holding that names the chunk, before any further `Want`. That peer then drops the request.

When the node has enough chunks, it rebuilds the block as EIP-8554 says, and SHOULD send its relation peers a holding with `complete` set.

### Receiving a `Have`

On a `Have`, a node checks the following condition, and then records what the `Have` names.

- _[REJECT]_ `bits` names no chunk at or beyond the block's `chunk_count`. A `Have` that the node kept from before it accepted the header is dropped without a penalty instead.
- If it is the peer's first about the block, the node MUST send the peer a holding of the chunks it holds, unless it already sent the peer one.

### Receiving a `Want`

On a `Want`, a node first applies the exception **Dropped by the peer** in State. It then MUST send the peer each chunk that `bits` names, except to a peer that set `complete`, and except the chunks:

- that the node does not hold;
- that the peer holds;
- that are already queued to the peer;
- that the node has sent the peer twice.

It SHOULD send them at once.

**Limit.** Each chunk that a `Want` names and that the node has to send is one request. A chunk whose push is already queued is one too: the push becomes a request, even at the limit below. Naming a chunk again while its request waits adds no request. A request _waits_ until the node begins to send the chunk or no longer has to send it, because:

- the peer names the chunk in a `Have` or sends it, sets `complete` or sends a `BlockError` about the block;
- the block fails, or its chunk period ends;
- the node forgets what it keeps about the peer.

While `MAX_REQUESTS_PER_PEER` requests of the peer wait, over all blocks, the node MAY ignore further ones, including those in the same `Want`, but not those for chunks already queued.

**Empty `Want`.** An empty `Want` does not count as a request for a chunk. A node MUST answer a peer's first empty `Want` about a block with the header, even if it sent the peer the header before, and MUST ignore later ones.

### Messages before the header is accepted

- **`BlockChunk`.** If the chunk came after the block's header from the same peer, and the node is still checking or has queued that header, the node MUST hold the chunk until the header is accepted or dropped. Otherwise it drops the chunk. Within its bounds, a node SHOULD remember which chunks it dropped and which peer sent them, and request them from that peer once it has accepted the header.
- **`Have`.** A node that already has the block, or for which the block's chunk period has ended, drops the `Have`. Otherwise it SHOULD keep it for up to two slots. If the node has no header of the block that it is checking or has queued, it SHOULD ask for one as described below.
- **`BlockError`.** If the node has requested a chunk from the peer, it forgets the peer's offers of the block's chunks and that request. Otherwise it drops the message.
- **Other messages** are dropped.

A node MUST bound the headers, chunks and `Have`s it keeps this way, per peer and in total. These bounds take precedence over the rules above.

#### Asking for a header

A node asks one peer at a time, and waits a bounded time for each answer before it asks the next peer or takes the next step. It asks each peer at most once in each step, and later messages do not start the steps again for a peer it has asked. It pauses while it checks a header or has one queued, and goes on if it drops that header. If it ignores a header of the block for a reason that will not change, such as an unknown scheme, it goes to step 3. It stops when it accepts a header, has the block, or keeps no `Have` about the block:

1. If a peer that has not sent it the header offered a chunk, it requests one such chunk. The peer then sends the header first.
2. When no such peer is left, it sends an empty `Want` to a peer that sent a `Have` about the block.
3. It then requests the block with `BeaconBlocksByRoot` from the peers that sent `Have`s about it.

A node that dropped a header because it could not check it yet SHOULD NOT ask for it again before it can. For each block, it MUST have only one of these requests outstanding at a time. It MUST limit their rate per peer and in total.

### Sending

Within these rules, a node chooses which chunks it pushes, to whom, and when it offers and requests chunks. The rules apply when a message leaves the node's queues, not only when it enters them.

- **Header first.** A node MUST send a peer the header before the first chunk of the block, unless the peer has the header. Otherwise it SHOULD NOT send the header, except in answer to an empty `Want`.
- **Once.** A node MUST NOT send a peer a chunk that the peer holds, and MUST NOT send it the same chunk more than twice, over all their connections. It can send a chunk a second time only under the exceptions in State.
- **Push or offer.** When a node accepts a chunk during the block's chunk period, it MUST at once queue a push of the chunk to, or send an offer of it to, each relation peer that does not hold it. When a peer becomes a relation peer later, the node MUST at once do the same for the chunks it accepted before. It MUST also do so for a chunk that it no longer counts as held by a relation peer because the chunk was lost on the way. Which of the two is its choice. A holding alone is not enough. If the node drops a queued push to a peer that does not hold the chunk, it MUST offer the chunk to that peer. None of this applies to a peer that set `complete`.
- **The proposer.** The same holds for the proposer and its own chunks, except that it MAY delay the offers of a chunk while a push of that chunk is queued. If it has no relation peers, it MUST offer the chunks to all its peers on the topic.
- **True holdings.** A node MUST NOT name a chunk in a `Have` that it does not hold.
- **New peers.** When a peer subscribes to the topic or becomes a relation peer, a node MUST send it a holding for each block whose header it has accepted, whose chunk period has not ended and that has not failed. The first holding about a block that a node sends on a connection, or after either of them joined the topic, MUST name all chunks it holds, except those that a proposer leaves out as described above.
- **Requests.** A node SHOULD NOT have more than `MAX_REQUESTS_PER_PEER` requests outstanding with a peer, over all blocks. It MUST NOT send a `Want` for a block that it can rebuild or already has.

A node that obtained or rebuilt a block MAY also announce and serve the chunks that it did not receive, under the conditions of EIP-8554 for blocks obtained in other ways.

### Failed blocks

When a block has failed, a node MUST stop sending chunks, `Have`s and `Want`s of the block, including those already queued. This takes precedence over every rule that requires it to send one. It SHOULD send one `BlockError` with the matching code to each peer that follows the block, that it offered a chunk of the block, or that requests one from it, before or after the failure.

On a `BlockError`, a node SHOULD stop sending the peer chunks, `Have`s and `Want`s of the block, and need not serve its `Want`s, whatever the other rules say. It SHOULD at once request from others the chunks that it had requested from that peer. It MUST NOT stop rebuilding the block or penalize the sender because of the `BlockError`.

### Transport

The transport of the `beacon_block` topic MUST:

1. deliver each message from a node to the connected peer it chose, whole, and not forward it to others;
2. deliver the messages from one node to one peer in the order in which they were sent, until the connection ends;
3. tell a node which of its peers are subscribed to the topic, and when that changes, in order with the messages of that peer;
4. carry messages of the sizes below.

The fork that activates this EIP names the transport, and all nodes MUST use it. This EIP defines the use of one, Waggle.

#### Waggle

The Waggle protocol ID is `/waggle/1.0`, and the topic ID is the UTF-8 encoding of `/eth2/{fork_digest}/beacon_block/ssz_snappy`, with `fork_digest` formatted as in gossipsub topic names. A block goes on the topic of its epoch's fork digest. Nodes subscribe around fork transitions as they do to gossipsub topics.

Waggle's own specification defines the fields. This EIP defines their content:

| Waggle field | Content |
| --- | --- |
| `objectID` | The block's root, or the byte `0x00` for a `Graft` or `Prune` |
| `piecesMetadata` | The kind, as one byte. For a `Graft`, `Have`, `Want` or `BlockError`, its SSZ serialization follows. |
| `pieces` | For a `BlockChunk` or `BlockChunksHeader`, its SSZ serialization, compressed with Snappy block compression. Otherwise empty or absent. |

- _[REJECT]_ `objectID` is `0x00` for a `Graft` or `Prune`, and 32 bytes long for every other kind listed above. It equals the `block_root` of a `Have`, `Want`, `BlockError` or `BlockChunk`, and `hash_tree_root(signed_block_header.message)` of a `BlockChunksHeader`.
- _[REJECT]_ `piecesMetadata` is at most 768 bytes long.
- _[REJECT]_ For a `BlockChunk` or `BlockChunksHeader`, the uncompressed length that `pieces` declares is at most the largest size of the type. A node MUST check this before it decompresses `pieces`.
- _[REJECT]_ The encoded Waggle message is at most `max_compressed_len(n) + 1024` bytes long, with `n` the largest size of a `BlockChunk`.
- _[IGNORE]_ A message about a block arrived on the topic with the fork digest of the block's epoch. A node checks this once it has the header, also for the `Have`s it kept.

## Rationale

**Why the rules do not depend on the transport.** The rules decide how fast a block spreads and how many copies nodes receive. The transport decides how messages are framed, queued and encrypted, and the rules need little of it. Keeping the two apart lets reviewers judge the rules on their own, and lets a fork choose the transport that clients are ready for. Waggle is the preferred one.

_Requiring Waggle._ The text would be a little shorter. But the rules would then wait for Waggle, and an objection to one would hold up both.

_Letting nodes choose the transport._ Nodes on different transports would form two networks, with only the nodes that run both between them. The fork therefore names one.

_Rules for any chunked object._ The execution payload, data columns and attestations could use rules of the same form. Written for all of them, the rules would name no concrete message, and each object would need a description of its own beside them. The proposed update of [EIP-8411](./eip-8411.md) for the execution payload contains rules of the same form, with a longer object identifier, a message that declares a node's interest, a flag for a node that can rebuild the object, and more fields in `Graft`, `Prune` and `Want`. The two could share one definition if those messages were aligned.

**Why bitmaps.** Gossipsub names each message on its own, so a node announces and requests chunks one by one. A bitmap states everything a peer holds in up to 256 bytes. A node then knows which chunks each of its peers lacks, and the schedule uses this to choose whom to push to, which chunk to send first and which queued chunks to drop. Gossipsub could carry such bitmaps with an extension, which could then serve as the transport.

**Why a push relation, and a push budget in the example schedule.** A node pushes within a small set of peers that push to it in turn, as gossipsub does within its mesh. The set is kept per topic rather than per block, so it is in place before a block starts. In the example schedule, a node pushes a chunk only until `PUSH_BUDGET` of its relation peers hold it, counting the peer that sent it. Early in a block's spread few peers hold a chunk and it is pushed, and later most do, so pushing stops without a timer. The schedule does not push the chunks that became valid through reconstruction, because many of its peers are then close to reconstruction too, and many such pushes would arrive as duplicates. Its peers request the chunks they need, the rarest first.

**What the rules add.** The author simulated these rules with the example schedule, and EIP-8554's recommended forwarding in the same slots. There were three networks of 1,000 nodes, from data centres to home connections of 25 Mbps up, over three consecutive slots each. The [simulations](../assets/eip-draft_bitmap_chunk_broadcast/simulations.md) page gives the setup and all results. The table gives the largest size at which the block reached 99 percent of the nodes within 3 seconds in all nine slots, and the copies of the block that the median home node received. Sizes are those of the attestation signatures. The largest one tested was 2.32 MB.

| | Home proposer | 500 Mbps proposer | 10 Gbps proposer | Copies at home |
| --- | --- | --- | --- | --- |
| EIP-8554's forwarding | 1.16 MB | 1.74 MB | 1.74 MB | 1.3 to 3.4 |
| The rules of this EIP | 2.32 MB | 2.32 MB | 2.32 MB | 1.8 to 4.0 |

The gain is largest from the home proposer. From the two faster ones, EIP-8554's forwarding came close at 2.32 MB, with at least 982 of the 999 nodes within 3 seconds. At two slots' signatures or fewer, it carried the block in every simulated slot, so the need for this EIP depends on how many signatures a block may hold.

The simulated nodes differed from this EIP in several ways, which the page lists. Among them, they ran over gossipsub's connections rather than Waggle, did not limit the requests per peer to `MAX_REQUESTS_PER_PEER`, and chunked the signatures alone. The slots included an execution payload of 1 MiB, an example well below the 10 MiB networking limit, and a larger one can lower the size of block that arrives in time.

**Why the example schedule has the proposer push each chunk to fewer peers than a relay.** A home proposer's uplink is the narrowest link of the block's path, and every chunk must cross it at least once. A proposer with a fast uplink can afford more copies, but the peers that receive a chunk twice pay for them too, and more than 2 were not simulated. In earlier simulations, with another slot design, a home proposer of a 2.46 MB block with signatures of 2,404 bytes reached fewer nodes in time when it pushed each chunk once than when it pushed each chunk twice.

**Why the example schedule has a sending window.** Without one, a node hands all its chunks to its connections at once. They wait there, and the node can no longer drop those that a peer has received from others in the meantime. The window keeps them in the node's own queues until they can leave. Its size is what the uplink sends in a round trip, 112 milliseconds on average in the simulated networks, plus 20 milliseconds.

**Why the header travels ahead of a peer's first chunk.** A node must hold the header to verify any chunk. Sending it on a link ahead of the first chunk guarantees that a peer receives the header before any chunk, so a node asks for a header only if it had to drop it, or knows the block only from `Have`s. If a node waited for each peer's `Have` before pushing, each hop would add a round trip and the header's checks.

_The header ahead of any message about the block._ A node announces a block to every peer when it accepts the header, so the header would cross nearly every link.

_A topic of its own for the header._ In a simulation of one network of 100 nodes, sending the header there as well did not make the block faster, and each node received about 6 more copies of the header.

**Why holdings and offers are distinct.** A node tells the peers that push to it what it holds, so that they stop pushing it, without inviting them to request what they may be pushing to it.

**Why serving is limited per peer.** A node that had to serve every request right away could be made to queue a whole block for each peer that requests all of its chunks at once. Honest nodes keep at most `MAX_REQUESTS_PER_PEER` requests outstanding with a peer, so a node can ignore the requests beyond that. A request can also end because the chunk arrived from another peer. The requesting node then names the chunk in a holding, which clears the old request before the next one arrives. A node that gave up on a chunk without receiving it has no such holding to send, so the slow peer can ignore its next request.

**Why scheduling is left to nodes, except for two rules.** Whom a node pushes a chunk to, how many copies it pushes and whom it asks change neither what is valid nor what its peers must accept. Leaving them to nodes lets clients adopt better scheduling one release at a time, without a fork.

_Push or offer._ If nodes were free to do neither, all could follow the rules and wait for each other: a holding says that a node has a chunk, not that it invites requests. With this rule, a chunk that a node holds is always on its way to its relation peers, or theirs to request.

_Reserved places._ A node ends relations when it has too many. Without a reservation, a peer with many connections could propose relations until the node has ended those with all other peers. Gossipsub protects its mesh with a quota for outbound connections. That protection is stronger: only connections that the node opened count there, while here a peer that opened the connection counts too, once the node has proposed a relation to it. How many places to reserve above one is left to nodes.

_Backoff._ A node with an empty reserved place has to propose, and without a backoff it would propose again to a peer that is full as soon as that peer refuses. Both peers use the same length of time, each from when it sent or received the `Prune`, so it is a constant. Its value is gossipsub's default. A field in `Prune` would let the refusing peer choose the time, but would need limits of its own.

**Why a chunk can be sent twice.** A chunk that a node sent just before a peer joined the topic or reconnected can be lost. The peer's first `Have` shows this, and the node can then send the chunk once more. A peer can also drop a chunk that it received, with a header that it could not check yet. It then requests the chunk again. A node does not push such a chunk again unasked, because the chunk may still be on its way.

**Why a node says that it stopped.** Every node that rebuilds a failed block finds the failure. If it fell silent, its peers would still push it chunks, and would wait out their timeouts for the chunks they requested from it. A `BlockError` lets them move on at once. It carries no proof, so it only lets the sender withdraw itself.

## Backwards Compatibility

This EIP replaces the block's gossipsub topic with a topic of another transport, so all nodes have to change over together, at a fork. Relative to EIP-8554, it changes no block, state or signature. The history of blocks, `BeaconBlocksByRange` and `BeaconBlocksByRoot` are unaffected.

## Reference Implementation

### Example schedule

The Specification leaves open whom a node pushes to, how many copies it pushes, what it requests first and when it announces. This schedule is one way to decide, with the values used in the simulations. The [simulations](../assets/eip-draft_bitmap_chunk_broadcast/simulations.md) page lists where the simulated nodes differed from it.

| Parameter | Value |
| --- | --- |
| `D`, `D_LO`, `D_HI`: the relation peers that a node aims for, and the fewest and most it keeps | `8`, `6`, `12` |
| `RESERVED`: the places for relations that the node proposed (not simulated) | `2` |
| `HEARTBEAT` | `700` milliseconds |
| `PUSH_BUDGET` | `4`, or `6` for a node with an uplink of at least 500 Mbps |
| `PROPOSER_PUSH_BUDGET` | `2` |
| `ASK_WINDOW` | `200` milliseconds |
| `REQUEST_TIMEOUT` | `400` milliseconds |
| `WINDOW_TIME` | `132` milliseconds |
| `WINDOW_TIMEOUT` | `500` milliseconds |
| `GOSSIP_PEERS`, `GOSSIP_FACTOR` | `6`, `0.25` |

**Relations.** At each `HEARTBEAT`, a node with fewer than `D_LO` relation peers proposes relations to random other peers, to reach `D`. A node with an empty reserved place proposes relations to fill it, however many relation peers it has. A node with `D_HI` or more prunes random ones, down to `D`, but keeps `RESERVED` that it proposed itself. A node accepts a proposal while it has fewer than `D_HI` relation peers, not counting the empty reserved places as free. During `PRUNE_BACKOFF`, it also accepts no proposal from the peer, except in the last seconds, because the peer's time may have started earlier.

**Push.** When a node accepts a chunk, it pushes it at once to `PUSH_BUDGET` relation peers, less the number of relation peers that hold it.

- It leaves out peers that hold the chunk or set `complete`.
- It counts, for each remaining peer, the chunks of the block that the peer holds or that are queued to it. It draws at random among the peers at or below the median count.
- It puts last a peer that was pushed `PUSH_BUDGET` or more chunks of the block, the first more than 200 milliseconds ago, and has sent no `Have` about it.

It offers the chunk to the other relation peers that do not hold it. It does not push chunks that it derived rather than received.

**Proposer.** The proposer pushes `PROPOSER_PUSH_BUDGET` copies of each chunk to different relation peers, each to the peer with the fewest chunks so far. It queues the first copy of every chunk before the second copy of any. A proposer with an uplink of at least 1 Gbps chooses among all its peers on the topic instead, and can push more copies. The proposer names a chunk in a `Have` only once it has begun to send that chunk. It then offers the chunk to its other relation peers. A proposer without relation peers offers all chunks to all its peers on the topic at once.

**Sending window.** A node has at most `W` chunks in flight, over all peers, pushed and requested ones together:

`W = ceil(uplink in bytes per second * WINDOW_TIME / chunk size in bytes)`

A chunk is in flight from when the node sends it until the peer names it in a holding, or until `WINDOW_TIMEOUT`. After a chunk to a peer times out, the node sends that peer a chunk only when no other is in flight to it, until the peer names in a holding, for the first time, a chunk that the node sent it. This limit was not simulated. Messages other than chunks and headers do not wait for the window.

**Choice at sending.** When a node can send a peer a chunk, it chooses among those queued to that peer:

1. It drops the chunks that the peer has named in a holding since, and all of them if the peer has set `complete`.
2. It drops a pushed chunk, but not a requested one, if the peer is expected to get enough chunks without it: if the number of chunks the peer has named in holdings, plus twice the number the node has sent it that it has not named, is at least the number needed to rebuild the block. It then offers the chunk to the peer.
3. It sends the chunk that the fewest of its peers hold.

**Requests.** A node requests a chunk from one peer that offered it, or that sent it before the node had accepted the header, and the chunks that the fewest peers hold first. If the chunk has not arrived after `ASK_WINDOW`, it requests it from another peer that offered it. If a peer has not sent a requested chunk after `REQUEST_TIMEOUT`, the node requests no more chunks of the block from it while other peers offer them.

**Gossip.** At each `HEARTBEAT`, a node offers the chunks it accepted in the last three heartbeats to random peers outside its relation: `GOSSIP_PEERS` of them, or the share `GOSSIP_FACTOR` if that is more. It spreads these offers evenly over the time to the next heartbeat, and leaves out the chunks that a peer holds.

## Security Considerations

The authenticity of headers and chunks rests on EIP-8554's checks. A node forwards only valid chunks of blocks whose header it accepted, so unsigned chunk spam is filtered at the first hop.

A peer can push chunks behind a header before the receiver has accepted the header. The receiver holds them only while it checks or queues that header, and within the bounds it sets. A peer whose header is rejected is penalized, and its chunks are dropped.

A peer can send `Have`s about made-up blocks, which a node keeps and whose blocks it requests. The bound on what a node keeps and for how long limits this, together with the deduplication and rate limit on these requests.

A `Have` is a claim of the peer about itself. A false `Have` or `complete` can delay a block, but never makes an invalid chunk pass. For example, under the example schedule, `PUSH_BUDGET` relation peers whose holdings name every chunk of a block use up the push budget of every chunk, so the node pushes none of them. The node still offers its chunks to its other relation peers and serves their requests, so the block still spreads from it, by request rather than by push.

A node sends a peer each chunk at most once, apart from one resend, and remembers this when the peer leaves the topic or reconnects. A peer can make it upload more only under another peer ID.

A node can send a `BlockError` about a valid block. This removes only the sender from the block's exchange, and no node stops rebuilding the block because of it.

A peer that does not confirm the chunks it receives keeps places in the node's sending window until `WINDOW_TIMEOUT`, which slows the chunks to other peers. The example schedule limits such a peer to one chunk in flight after the first timeout. A peer that confirms late, or confirms only some chunks, can still slow the node.

Peers can propose relations to take the places among a node's relation peers, and then push nothing, or offer chunks they do not serve. The reserved places keep some relations with peers that the node chose itself, though those can misbehave too. A node also requests chunks from any peer that offered them, not only from relation peers. Such peers therefore delay the block, possibly past its deadline, rather than withhold it, as long as the node reaches a peer that serves it. Clients can also penalize peers that often propose and end relations, and prefer to keep the relation peers that delivered chunks.

No simulation cited here included nodes that misbehave.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
