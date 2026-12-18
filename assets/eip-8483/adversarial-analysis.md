# EIP-8483: adversarial analysis of the registration fee

What an attacker can do to the registration queue, what it costs, and how the fee changes that.

The gas figures below were measured on the 2,064-byte request with a six-slot record, before registrations moved to 2,394 bytes and a five-slot record. The EIP's "Gas cost before and after activation" section has the honest-request figures for the current layout. The spam figures have not been measured again.

## Assumptions

| | |
| - | - |
| Gas price | 1.1 gwei (0.1 gwei base fee + 1 gwei priority fee) |
| Attacker block share | 80% of the gas target |
| Drain rate after activation | 1,024 requests per block |
| Slot time | 12 s (300 blocks per hour) |
| Honest registrations | 1,000,000 |

Gas per request was measured with the execution-specs `t8n` tool on the validator contract bytecode in the EIP, with [EIP-8037](../../EIPS/eip-8037.md) state gas and the [EIP-7976](../../EIPS/eip-7976.md) calldata floor. Writing zero to a fresh slot creates no state, so the gas depends on which fields are zero:

| | Request with a target | Request without a target | Cheapest spam request |
| - | -: | -: | -: |
| Before activation (queue only grows) | 748,421 (6 new slots) | 639,925 (5 new slots) | 308,075 (2 new slots) |
| After activation (queue drains every block) | 153,096 | 153,096 | 153,096 |
| After activation, first request of a block | 258,821 | 248,245 | 210,155 |

These are requests sent in their own transaction. Each new slot is 97,920 state gas. After activation the calldata floor binds, except for the first request of a block, which recreates the queue tail slot.

The contract checks only the proof of possession. The cheapest spam request therefore sets to zero every byte it can: the BLS public key, the last 36 bytes of `pq_data`, the target and the threshold. It also picks its own leanXMSS key: the 18-byte hash parameter is not checked, so it is zero, and grinding about 2^16 keys makes the last 2 bytes of the 18-byte root zero. The proof stays valid, so the contract accepts the request, and only two slots are non-zero: the source address, and the first 16 bytes of the root. Calldata can also be replayed as is: the contract does not deduplicate, and anyone can make a valid proof of possession for any BLS public key. So spam costs only gas and the fee.

The contract also does not care who calls it, so an attacker's contract can hold one request and send it many times in one transaction. The 21,000 transaction base and the calldata floor are then paid once per transaction, not once per request. [EIP-7825](../../EIPS/eip-7825.md) caps a transaction's execution gas, which still allows about 265 cheapest requests per transaction. Sent this way, the cheapest request costs 258,066 gas before activation, 195,840 of it state gas. The figures below use that.

## Attack: fill the queue before activation

Before activation nothing is dequeued. Spam queued ahead of honest requests is dequeued first once this EIP activates. Every 1,024 spam requests delay the honest requests behind them by one block. Spam cannot drop or reorder honest requests, and the consensus layer ignores it.

Cost to delay every later registration, by fee:

| Fee (ETH) | Cost per request (ETH) | 1 h delay (ETH) | 24 h delay (ETH) | 24 h delay at 10x cheaper gas (ETH) | Fees paid by honest registrations (ETH) |
| -: | -: | -: | -: | -: | -: |
| 0 | 0.000284 | 87 | 2,093 | 209 | 0 |
| 0.0001 | 0.000384 | 118 | 2,830 | 947 | 100 |
| 0.0002 | 0.000484 | 149 | 3,567 | 1,684 | 200 |
| **0.0005** | **0.000784** | **241** | **5,779** | **3,896** | **500** |
| 0.001 | 0.001284 | 394 | 9,466 | 7,582 | 1,000 |
| 0.002 | 0.002284 | 702 | 16,839 | 14,955 | 2,000 |

![Attack cost and honest cost by fee](./fee-tradeoff.svg)

- Each 0.0001 ETH of fee costs honest validators 100 ETH in total, and the attacker 737 ETH more per day of delay.
- At 1.1 gwei, gas alone already makes a day of delay cost about 2,100 ETH. The fee matters when gas is cheap: at 0.11 gwei, gas alone gives only 209 ETH per day, and a 0.0005 ETH fee raises that to 3,896 ETH.
- Honest registrations also pay gas: at 1.1 gwei, 823 ETH in total if every registration sets a target and 704 ETH if none does, whatever the fee.

The attack takes time to set up, and it is visible on-chain the whole time. State gas is the bottleneck, at 195,840 per spam request:

| Gas target | Spam requests per block (80%) | Days of spam per day of delay |
| -: | -: | -: |
| 30M | 123 | 8.4 |
| 60M | 245 | 4.2 |
| 100M | 408 | 2.5 |
| 200M | 817 | 1.3 |

Each day of delay also leaves 14.7M storage slots (0.94 GB) in the contract, since dequeued slots are not cleared. The attacker pays for them in state gas.

A delay only matters if it pushes registrations past the fork that migrates to post-quantum signatures. If that fork comes months after activation, even a week of delay does not stop anyone from registering in time.

## After activation: batching can rebuild a backlog

A request sent in its own transaction costs at least 153,096 gas, the EIP-7976 floor. Batched requests skip that floor. Once the backlog has drained, head and tail reset to zero and new requests overwrite queue slots written before, so a batched request creates no new state:

| Batched request after activation | Gas per request |
| - | -: |
| Overwriting slots that hold the same values | 42,226 |
| Cheapest request overwriting an honest request | 81,781 |

That caps how many requests a block can add far above the drain rate:

| Gas target | Requests per block at 80% of target | Requests per block at the gas limit (2x target) |
| -: | -: | -: |
| 30M | 568 | 1,421 |
| 60M | 1,137 | 2,842 |
| 100M | 1,895 | 4,736 |
| 200M | 3,789 | 9,473 |

The queue drains 1,024 per block. An attacker at 80% of the target outpaces it above a gas target of about 54M, or about 105M when it overwrites honest requests. Head and tail reset only when the queue is empty, so while an attacker outpaces the drain, the tail only grows. The cheap requests last only until the tail passes the highest queue index used before, usually the end of the backlog queued before activation. The tail counts every request added since the queue was last empty, including those already drained: at A requests per block it grows by A while the backlog grows by only A − 1,024. Past that index, requests pay for new slots again, as before activation. Spam before activation therefore also widens this window, and fills it with the attacker's own request, which is the 42,226 gas case.

After activation the fee is most of what spam costs. While the queue drains 1,024 requests per block, keeping a backlog from shrinking takes at least 7.4 million requests a day. While they stay cheap, at 42,226 gas per request, that costs at least:

| Fee (ETH) | Per day at 1.1 gwei (ETH) | Per day at 0.11 gwei (ETH) |
| -: | -: | -: |
| 0 | 342 | 34 |
| **0.0005** | **4,029** | **3,721** |

Building the backlog costs more, because the queue drains while it grows: at A requests per block it grows by only A − 1,024. At 1.1 gwei with the fee, a one-day backlog costs about 8,800 ETH to build at a 100M gas target, and about 5,500 ETH at 200M, if the highest index used before is at least 7.4M × A / (A − 1,024), about 16M and 10M. Otherwise the rest costs as before activation.
