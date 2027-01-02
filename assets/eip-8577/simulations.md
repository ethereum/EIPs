# Simulations of the bitmap-based chunk broadcast

This page describes the simulations that EIP-8577, Bitmap-Based Chunk Broadcast, cites. They use the networks, slots, block sizes, proposers and other traffic of the [simulations of EIP-8554](../eip-8554/simulations.md), whose Setup section describes them, and the same three networks and nine slots per case. Sizes are those of the attestation signatures, at 2,264 bytes each.

## Differences from the EIP

The nodes followed the EIP's example schedule with its values, except as follows.

- The messages went over gossipsub's connections, not over Waggle.
- The chunks carried the attestation signatures alone. The rest of the block, 6,534 bytes, was sent as the header, ahead of the first chunk on each link.
- All chunks were plain chunks.
- A node did not limit the requests outstanding with a peer to `MAX_REQUESTS_PER_PEER`. It had at most one request outstanding per chunk.
- A node sent its holdings when chunks arrived, to its relation peers and to the peer that sent the chunk. It did not send every peer a holding when it accepted a header.
- No place among the relation peers was reserved for relations that the node proposed itself.
- No node asked for a header, ignored a request because earlier ones waited, or limited the chunks in flight to a peer after a timeout.
- A node did not send a holding to a peer when a chunk that it had requested from that peer arrived from another.
- The slot's other messages were pushed and requested as in gossipsub, with three changes. A node spread each heartbeat's gossip over the time to the next heartbeat. It accepted up to 4,096 messages with `IHAVE`s and 4,096 with `IDONTWANT`s from a peer in a heartbeat. And these messages also waited for a free place in the sending window, but took none.
- Checking the header, hashing the chunks and rebuilding the block took no time.
- Every node followed the protocol.

The schedule's values were not tuned for the block, and what each of its rules contributes to the results is not known.

## Results

The table gives the time by which 99 percent of the nodes had the block, as the range over the nine slots.

| Signatures | Size | Home proposer | Server proposer | Data centre proposer |
| --- | --- | --- | --- | --- |
| 256 | 0.58 MB | 0.74 to 0.83 s | 0.48 to 0.74 s | 0.51 to 0.66 s |
| 512 | 1.16 MB | 1.05 to 1.23 s | 0.70 to 0.97 s | 0.67 to 0.88 s |
| 768 | 1.74 MB | 1.73 to 2.22 s | 0.91 to 1.23 s | 0.86 to 1.10 s |
| 1,024 | 2.32 MB | 2.31 to 2.63 s | 1.15 to 2.22 s | 1.00 to 1.63 s |

At 2.32 MB from the home proposer, 997 to 999 of the 999 nodes had the block within 3 seconds, and the last node had it at 2.7 to 3.5 seconds. In every other case every node had it within 3 seconds. The median home node received 1.8 to 4.0 copies of the block.

With EIP-8554's recommended forwarding in the same slots, 2.32 MB from the server and the data centre node reached 982 to 999 of the 999 nodes within 3 seconds. From the home proposer, two of the nine slots at 1.74 MB and two at 2.32 MB had no node with the block within 3 seconds, all four in the same one of the three networks.

## Simulations of the rules as written

Later simulations ran another implementation over Waggle, in the same networks and slots. It followed the EIP's rules and example schedule, so of the differences above only these remained: the chunks were plain, they carried the attestation signatures alone, the values were not tuned, and checking the header, hashing the chunks and rebuilding the block took no time. The slot's other messages had their gossip spread over the heartbeat and the limits of 4,096, without a sending window. One difference from the example schedule was new: only a holding, not an offer, freed a chunk's place in the block's sending window. With offers freeing it too, blocks of 2.32 MB from the home proposer in the three networks, and from the server in one, also reached every node within 3 seconds.

Every node had the block within 3 seconds in every case. The table gives the time by which 99 percent of the nodes had it, as the range over the nine slots.

| Signatures | Size | Home proposer | Server proposer | Data centre proposer |
| --- | --- | --- | --- | --- |
| 256 | 0.58 MB | 0.70 to 0.83 s | 0.57 to 0.79 s | 0.54 to 0.66 s |
| 512 | 1.16 MB | 0.96 to 1.23 s | 0.81 to 1.10 s | 0.76 to 0.90 s |
| 768 | 1.74 MB | 1.54 to 2.03 s | 1.03 to 1.66 s | 0.96 to 1.07 s |
| 1,024 | 2.32 MB | 1.87 to 2.29 s | 1.22 to 1.96 s | 1.14 to 1.46 s |

The median home node received 2.1 to 4.8 copies of the block. The rules of the first simulations, on this implementation, also brought every block of 2.32 MB to every node within 3 seconds.

## The slot's other messages

The results depend on how the nodes send the slot's other messages. With blocks of 2.32 MB, each case below ran from the three proposers in the three networks.

- **Gossipsub unchanged.** In the first slot, every node had the block within 3 seconds. In the two slots after it, 894 to 991 of the 999 nodes had it from the home proposer, 983 to 995 from the server and 988 to 997 from the data centre. The median home node received the 1 MiB payload 27 to 49 times a slot, and its link was still busy when the next slot started.
- **Gossip spread, limits of 4,096.** Every node had the block within 3 seconds in every slot, as the table above shows.
- **Gossip spread, gossipsub's default limits, and each message requested from one peer at a time.** Every node had the block within 3 seconds in every slot. A node waited 800 milliseconds before it requested a message from another peer. The median home node received the payload 8 or 9 times.

## Nodes that misbehave

These cases ran with blocks of 2.32 MB and the gossip of the other messages spread. In each, a fifth of the nodes, drawn at random and without the proposer, misbehaved. The figures count the other 799 nodes.

- **Nodes that offer chunks and never send any,** in the three networks. From the data centre proposer, every node had the block within 3 seconds in all nine slots. From the home proposer, 792 to 799 nodes had it within 3 seconds in eight of the nine slots, and no node in the other one, where all had it within 4. Half of the nodes had it after 1.4 to 2.8 seconds in the eight slots and after 3.5 in the other. The proposer also answered 7 to 105 requests for chunks beside its pushes in the eight slots, and 153 in the other.
- **Nodes that claim to hold every chunk,** in one network. From the home proposer, every node had the block within 3 seconds in all three slots.

## How often the proposer pushes each chunk

In all cases above, the proposer pushed each chunk to 2 peers. More than 2 were not simulated.

Pushing each chunk once was simulated earlier, with another slot design and signatures of 2,404 bytes, from a home proposer at 2.46 MB. In each of three networks it reached fewer nodes within 3 seconds than pushing twice.

| Copies pushed | Network 1 | Network 2 | Network 3 |
| --- | --- | --- | --- |
| 1 | 0 | 910 | 907 |
| 2 | 927 | 942 | 929 |

## A gossipsub topic for the header

This was simulated in one network of 100 nodes. Sending the header on a topic of its own, as well as ahead of the first chunk on each link, took the same time as sending it only ahead of the first chunk. Each node received about 6 more copies of the header.
