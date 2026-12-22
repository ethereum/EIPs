# EIP-8483: adversarial analysis of queue spam and registration fees

What an attacker can do to the registration queues, what it costs, and how optional fixed fees compare. EIP-8483 charges no fee (`0` ETH); non-zero fees are shown for comparison.

## Assumptions

| | |
| - | - |
| Gas price | 1.1 gwei (0.1 gwei base fee + 1 gwei priority fee) |
| Attacker block share | 80% of the gas target |
| Drain rate after activation | 1,024 requests per block |
| Slot time | 12 s (300 blocks per hour) |
| Honest registrations | 1,000,000 |

Gas per request was measured with the Bogota `execution-specs` `t8n` tool (with [EIP-2780](../../EIPS/eip-2780.md), [EIP-7976](../../EIPS/eip-7976.md), [EIP-8037](../../EIPS/eip-8037.md) state gas, and [EIP-8038](../../EIPS/eip-8038.md)) on the validator, builder, and leanXMSS verifier bytecodes specified in [EIP-8483](../../EIPS/eip-8483.md). Writing zero to a fresh slot creates no state, so the gas depends on how many of a record's five slots (four for builders) are non-zero:

| Direct zero-value validator tx | Registration (5 non-zero slots) | Registration (4 non-zero slots) | Consolidation (5 non-zero slots) | Cheapest spam (128 zero-byte consolidation) |
| - | -: | -: | -: | -: |
| Before activation (non-zero tail; queue only grows) | 642,812 (5 new slots) | 534,400 (4 new slots) | 582,932 (5 new slots) | 150,100 (1 new slot) |
| After activation (reusing non-zero slots, later in block) | 168,216 (floor) | 168,216 (floor) | 43,332–93,332 | 42,180–73,744 |
| After activation, first request after reset (recreates tail; overwriting different non-zero slots) | 251,132 | 239,024 | 191,252 | 140,100–152,080 |

Each new non-zero storage slot costs 97,920 state gas (plus execution gas for `SSTORE`). The very first request after deployment pays 97,920 extra state gas to initialize the queue tail from zero. For the post-reset row, the first three columns overwrite five different non-zero slots (reusing five identical slots costs `141,252` for a five-slot consolidation), and the zero-consolidation ranges compare overwriting matching spam slots against overwriting five different non-zero slots (clearing a single non-zero word with the same source can be slightly lower due to storage-clear refunds). Under EIP-2780 and EIP-7976, the zero-value calldata floor is `15,000 + 64 * len(calldata)`: 168,216 gas for a 2,394-byte validator registration, 23,192 gas for a 128-byte consolidation, and 165,528 gas for a 2,352-byte builder registration. For registrations after activation, the calldata floor binds on reused non-zero slots except for the first request after a queue reset, which recreates the tail slot. For consolidations, execution gas (43,332 to 93,332 depending on whether reused slots hold matching or different values) exceeds the 23,192 floor.

On the validator contract, consolidations share the same FIFO queue as registrations and require no proof of possession. The cheapest validator spam request is therefore 128 zero bytes (all-zero source pubkey, 32-zero-byte consolidation prefix, and all-zero target pubkey), which passes every contract check and writes only one non-zero slot: the source address in slot 0. Calldata can be replayed as is because the contract does not deduplicate. So spam costs only gas (plus any contract fee, if one were charged).

The contract also does not care who calls it, so an attacker's contract can hold one request and send it many times in one transaction. The transaction base and calldata floor are then paid once per transaction, not once per request. [EIP-7825](../../EIPS/eip-7825.md) (with EIP-8037) caps a transaction's execution gas at `16,777,216`, which allows about 730 fresh zero-consolidation calls per transaction (`22,825` marginal execution gas each; 733 with a looping relay contract, assuming sufficient block gas). Sent this way with zero value, the cheapest validator spam request costs 120,745 marginal gas before activation (97,920 state gas + 22,825 execution gas). For the hypothetical non-zero fee rows below, a value-bearing `CALL` adds 9,000 net execution gas per batched call (`129,745` gas). The validator figures below use these measurements.

## Attack: fill the validator queue before activation

Before activation nothing is dequeued. Spam queued ahead of honest requests is dequeued first once this EIP activates. Every 1,024 spam requests delay the honest requests behind them by one block (assuming dequeuing continues until the backlog clears before the migration fork disables the queue). Spam cannot drop or reorder honest requests, and the consensus layer ignores it.

Cost to delay every later validator registration, by fee (using batched 128-zero-byte consolidations; non-zero rows include the 9,000 gas call-value surcharge):

| Fee (ETH) | Cost per request (ETH) | 1 h delay (ETH) | 24 h delay (ETH) | 24 h delay at 0.11 gwei (ETH) | Fees paid by 1M honest registrations (ETH) |
| -: | -: | -: | -: | -: | -: |
| **0** | **0.000133** | **41** | **979** | **98** | **0** |
| 0.0001 | 0.000243 | 75 | 1,790 | 843 | 100 |
| 0.0002 | 0.000343 | 105 | 2,527 | 1,580 | 200 |
| 0.0005 | 0.000643 | 197 | 4,739 | 3,792 | 500 |
| 0.001 | 0.001143 | 351 | 8,425 | 7,478 | 1,000 |
| 0.002 | 0.002143 | 658 | 15,798 | 14,851 | 2,000 |

![Attack cost and honest cost by fee](./fee-tradeoff.svg)

- Each 0.0001 ETH of fee would cost honest validators 100 ETH per million registrations and add 737 ETH per day of delay in fees alone (moving from 0 to 0.0001 ETH adds 810 ETH total at 1.1 gwei because value-bearing calls also pay 9,000 extra gas for the value transfer).
- At 1.1 gwei, gas alone makes a day of delay cost about 979 ETH (98 ETH at 0.11 gwei). A non-zero fee such as 0.0005 ETH would raise the 0.11 gwei figure to 3,792 ETH, but would tax honest registrations 500 ETH per million; EIP-8483 charges no fee (`0` ETH).
- Honest registrations also pay gas: at 1.1 gwei before activation, 1,000,000 direct registrations cost about 707 ETH if all five slots are non-zero (588 ETH if `pq_data[48:80]` is zero, leaving slot 4 zero), and 1,000,000 direct consolidations cost about 641 ETH.

The attack is visible on-chain while it builds. State gas is the bottleneck before activation, at 97,920 per zero consolidation:

| Gas target | Spam requests per block (80% of target) | Days of spam per day of delay |
| -: | -: | -: |
| 30M | 245 | 4.18 |
| 60M | 490 | 2.09 |
| 100M | 816 | 1.25 |
| 200M | 1,633 | 0.63 |

Each day of delay also leaves 7.4M non-zero storage slots (0.47 GB) in the contract, since dequeued slots are not cleared. The attacker pays for them in state gas.

A delay only matters if it pushes honest registrations past the cutoff at which the migration fork disables the queue. If that fork comes months after activation, even days of delay do not prevent honest validators who register early from being processed in time.

## After activation: batching can rebuild a backlog

Direct registrations pay at least the 168,216 gas calldata floor (23,192 for consolidations). Batched requests skip that floor. Once the backlog has drained, head and tail reset to zero and new requests overwrite queue slots written before, so a batched zero consolidation creates no new state when it writes no non-zero value to a zero slot (writing a non-zero value to a previously zero slot still pays state gas; writing zero to zero does not):

| Batched zero-consolidation spam after activation (zero fee) | Marginal gas per request |
| - | -: |
| Overwriting slots that hold the same values | 12,825 |
| Overwriting a 5-non-zero-slot honest request (clearing 4 slots, 20% refund cap) | 50,260 paid / 62,825 block gas |

Ignoring per-transaction overhead, marginal matching-slot gas (`12,825`) gives these upper bounds, which outpace the 1,024/block drain rate even at modest gas targets:

| Gas target | Upper bound at 80% of target (req/block) | Upper bound at the gas limit (2x target, req/block) |
| -: | -: | -: |
| 30M | 1,871 | 4,678 |
| 60M | 3,742 | 9,356 |
| 100M | 6,237 | 15,594 |
| 200M | 12,475 | 31,189 |

The queue drains 1,024 per block. At 80% of the gas target (ignoring per-transaction overhead), an attacker outpaces the drain above a gas target of about 16.4M when overwriting matching slots, or about 80.4M when overwriting five different non-zero slots (because block gas accounting ignores the storage-clear refund under [EIP-7778](../../EIPS/eip-7778.md), counting 62,825 gas against block capacity while the sender pays 50,260). Head and tail reset only when the queue empties, so while an attacker outpaces the drain (or merely matches it without letting the queue empty), the tail only grows. The cheap reused-slot requests last only until the tail passes the highest queue index used before, usually the end of the backlog queued before activation. The tail counts every request added since the queue was last empty, including those already drained: at `A` requests per block it grows by `A` while the backlog grows by only `A - 1,024`. Past that index, requests pay 97,920 state gas per fresh slot again, as before activation; at 80% of the gas target, fresh zero consolidations only outpace 1,024 per block above a gas target of about 125M (below that, once reused slots are exhausted, fresh throughput drops below 1,024 per block and the backlog shrinks). Spam before activation therefore also widens the reused-slot window, and fills it with the attacker's own request, which is the 12,825 gas case.

While the queue drains 1,024 requests per block, keeping a backlog from shrinking takes at least 7.4 million requests a day. While batched zero consolidations stay in the reused matching-slot window, that costs at least:

| Fee (ETH) | Per day at 1.1 gwei (ETH) | Per day at 0.11 gwei (ETH) |
| -: | -: | -: |
| **0** | **104** | **10** |
| 0.0005 | 3,863 | 3,704 |

Building the backlog costs more, because the queue drains while it grows: at `A` requests per block it grows by only `A - 1,024`. Using the marginal matching-slot upper bounds at 1.1 gwei with no fee, building a one-day backlog inside the reused matching-slot window costs about 124 ETH at a 100M gas target and about 113 ETH at 200M, provided the highest index used before is at least `7.4M * A / (A - 1,024)` (about 8.8M and 8.0M for zero fee; the 0.0005 ETH comparison costs about 5,361 ETH and 4,491 ETH and needs about 10.2M and 8.6M reused slots). Beyond that index, requests hit fresh slots: at a 200M gas target (`A = 1,633 > 1,024` fresh requests per block at 80%), further growth pays pre-activation fresh-slot gas; at 100M (`A = 816 < 1,024`), the backlog cannot grow past the reused-slot window at 80% of the target.

## Builder queue

The builder contract has no consolidation path, so every builder spam request must carry a valid leanXMSS proof of possession over the domain-separated, chain-bound builder message (`BUILDER_POP_DOMAIN ++ chain_id ++ builder_pubkey ++ pq_data`). Setting `builder_pubkey` and the 20-byte parameter `P` of `pq_data` to zero leaves the 20-byte `root` entirely inside slot 3 (`pq_data[16:40] ++ 0x00*8`), so no key grinding is needed to reach two non-zero slots (slot 0 for `msg.sender` and slot 3 for `root`).

Sample measurements on Bogota with zero fee (assuming a non-zero tail before activation; proof verification varies by about 200 gas across proofs):

- Direct zero-value builder registration: 531,779 gas before activation (4 new slots), 238,019 first after a queue reset (overwriting 4 different non-zero slots), and 165,528 (calldata floor) for subsequent calls overwriting non-zero slots.
- Batched cheapest builder spam registration (sample valid 2-non-zero-slot proof): 246,633 marginal gas before activation (195,840 state gas + 50,793 execution gas), costing about 2,000 ETH per day of delay at 1.1 gwei (200 ETH at 0.11 gwei).
- Batched builder spam after activation overwriting matching slots: 30,793 marginal gas per request (56,634 gas paid when overwriting four different non-zero slots with the 20% storage-clear refund on the two cleared slots, or 70,748 gas for a 4-non-zero-slot registration overwriting four different non-zero slots), costing at least about 250 ETH per day to sustain at 1.1 gwei (25 ETH at 0.11 gwei).
