# Simulations of the beacon block's broadcast

This page describes the simulations that EIP-8554 cites: what was simulated, how it differs from the EIP, and the results.

## Setup

- **Networks.** Three random networks of 1,000 nodes, each node with 100 peers. The average round trip between nodes is 112 milliseconds.

| Nodes | Downlink | Uplink | Called below |
| --- | --- | --- | --- |
| 100 | 10 Gbps | 10 Gbps | Data centre |
| 600 | 500 Mbps | 500 Mbps | Server |
| 100 | 200 Mbps | 100 Mbps | |
| 100 | 100 Mbps | 50 Mbps | |
| 100 | 50 Mbps | 25 Mbps | Home |

- **Slots.** Each run covers three consecutive slots of 12 seconds, so traffic left over from one slot delays the next. Every case ran once in each network, which gives nine slots per case unless stated otherwise.
- **Block.** The block is released at the start of the slot by a proposer on a home connection, a server or a data centre node. The sizes are those of its attestation signatures: 256, 512, 768 or 1,024 signatures of 2,264 bytes each, for one to four slots of EIP-8558. The signature size is that of the XMSS scheme in the consensus specifications' Izar upgrade. EIP-8558 itself gives 1,894 bytes, at which one slot's signatures are 0.48 MB rather than 0.58 MB.
- **Other traffic.** It shares the links. From 1 second into the slot, a data centre node sends an execution payload of 1 MiB as one message, and 128 data columns of 42 KiB. From 3 seconds, 256 attestations go to every node. The payload's 1 MiB is an example, well below the 10 MiB networking limit. A larger payload takes more of the links that the block needs, and can lower the size of block that arrives in time.
- **Deadline.** Attesters need the block at about 3 seconds. The proposer is not counted, so 999 nodes receive the block.

## Differences from the EIP

- The chunks carried the attestation signatures alone. The rest of the block, 6,534 bytes, was sent as the header.
- The header had a gossipsub topic of its own, with its own mesh. A node also sent it to a peer ahead of the first chunk.
- All chunks were plain chunks. The coded scheme was not simulated with this forwarding.
- A node never pushed a chunk because a peer had reached its limits on `IHAVE` messages. With that rule, gossipsub's default limit of 10 might suffice.
- A node spread each heartbeat's gossip over the time to the next heartbeat. This and the limits on control messages given below applied to all its messages, including the payload, the data columns and the attestations. Gossipsub without these changes delivers more copies of the payload to home nodes, which can delay the next slot's block. That was not simulated with this EIP's forwarding.
- Checking the header, hashing the chunks and rebuilding the block took no time.
- Every node followed the protocol.

## Chunks with the recommended forwarding

The nodes used the values of the EIP's Recommended forwarding section, except that the limit on control messages was 512. The EIP's rule gives at least 568 for the largest block, of 142 chunks. The proposer pushed each chunk to 2 mesh peers. The table gives the time by which 99 percent of the nodes had the block, as the range over the nine slots.

| Signatures | Size | Home proposer | Server proposer | Data centre proposer |
| --- | --- | --- | --- | --- |
| 256 | 0.58 MB | 0.97 to 1.20 s | 0.68 to 0.89 s | 0.69 to 0.99 s |
| 512 | 1.16 MB | 1.33 to 2.98 s | 0.79 to 1.04 s | 0.75 to 1.10 s |
| 768 | 1.74 MB | 1.93 to 5.20 s | 0.97 to 1.30 s | 0.95 to 1.28 s |
| 1,024 | 2.32 MB | 2.98 to 5.43 s | 1.47 to 3.64 s | 1.60 to 3.62 s |

The next table gives the number of nodes, of 999, that had the block within 3 seconds, as the lowest and the highest of the nine slots.

| Signatures | Size | Home proposer | Server proposer | Data centre proposer |
| --- | --- | --- | --- | --- |
| 256 | 0.58 MB | 999 | 999 | 999 |
| 512 | 1.16 MB | 992 to 999 | 999 | 999 |
| 768 | 1.74 MB | 0 to 999 | 998 to 999 | 998 to 999 |
| 1,024 | 2.32 MB | 0 to 994 | 983 to 999 | 982 to 999 |

From the home proposer, no node had the block within 3 seconds in two of the nine slots at 1.74 MB and in two at 2.32 MB. All four slots are in the same one of the three networks.

The median home node received 1.3 to 3.4 copies of the block. No chunk had to wait for its header.

## Chunks pushed to the whole mesh

Here every node pushed each chunk to all its mesh peers that had not sent an `IDONTWANT` for it, as gossipsub does by default. The requests followed the same rules as above. The limits on control messages were 4,096, and no message was ignored in either case.

Blocks of up to 1.16 MB reached 99 percent of the nodes within 3 seconds in every slot, from each proposer. Larger ones did not. The median home node received 8 to 12 copies of the block.

## The block sent whole

Here the block was one gossipsub message.

- From the server and the data centre node, it reached 99 percent of the nodes within 3 seconds only at 0.58 MB, and only in the first slot of three of the six runs.
- From the home proposer, only 0.58 MB was run. The block reached no node within 3 seconds in eight of the nine slots, and 91 percent of the nodes in the other.

In a second form, the nodes also requested the block from one peer at a time and spread their gossip as above. The 0.58 MB block then reached every node within 3 seconds from the server and the data centre node. Larger blocks did not reach 99 percent in that time. From the home proposer, no size reached any node in it.

## The limit on control messages

By default a gossipsub node ignores a peer's `IHAVE` messages after the tenth in a heartbeat, and go-libp2p-pubsub counts every message with control data towards the ten.

The recommended forwarding ran with this limit in one of the three networks. Blocks of 1.74 and 2.32 MB then missed 99 percent of the nodes within 3 seconds in all three slots, from every proposer. From the home proposer, so did blocks of 1.16 MB.

With a limit of 512, no `IHAVE` was ignored in any of the three networks. The most messages with control data that a peer sent in one heartbeat was 449.

## Chunk size

These are earlier simulations of the execution payload, sent in segments over gossipsub, with payloads of 128 KiB to 2 MiB.

- At 1 MiB, the latency reached its floor at about 16 KiB per chunk.
- At every size tested, chunks of 16 KiB gave a lower latency than chunks of 32 KiB.
- Splitting every payload into the same number of chunks, 32, was about as fast as chunks of 16 KiB at 128 and 256 KiB, and slower than chunks of 32 KiB at 2 MiB.
