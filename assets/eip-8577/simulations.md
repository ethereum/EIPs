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
- The slot's other messages also waited for a free place in the sending window, but took none.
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

## How often the proposer pushes each chunk

In all cases above, the proposer pushed each chunk to 2 peers. More than 2 were not simulated.

Pushing each chunk once was simulated earlier, with another slot design and signatures of 2,404 bytes, from a home proposer at 2.46 MB. In each of three networks it reached fewer nodes within 3 seconds than pushing twice.

| Copies pushed | Network 1 | Network 2 | Network 3 |
| --- | --- | --- | --- |
| 1 | 0 | 910 | 907 |
| 2 | 927 | 942 | 929 |

## A gossipsub topic for the header

This was simulated in one network of 100 nodes. Sending the header on a topic of its own, as well as ahead of the first chunk on each link, took the same time as sending it only ahead of the first chunk. Each node received about 6 more copies of the header.
