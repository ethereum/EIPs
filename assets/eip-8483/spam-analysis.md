# EIP-8483: spam analysis of registration fees

[EIP-8483](../../EIPS/eip-8483.md) lets validators commit to a post-quantum key ahead of the migration fork. The execution address in a validator's withdrawal credentials sends a registration to a predeployed contract, which appends it to a first-in, first-out queue. The same queue also takes consolidations: short requests that name another validator to consolidate into and carry no post-quantum key. Once the EIP activates, the consensus layer takes up to **1,024 requests per block** from the front of the queue.

The contract cannot tell whether a request belongs to a real validator. The consensus layer discards a spam request only when it reaches the front of the queue, so an attacker can join the queue just to make everyone behind it wait. If the migration fork ejects validators that miss its deadline, that wait has a real cost.

EIP-8483 charges no registration fee: requests pay only gas. Earlier revisions charged a fee, first a dynamic one and then a constant 0.0005 ETH per request. This document records how much lead time an honest validator needs against an attacker with a given budget, and how that lead time changes with:

- **the fee policy:** charging only gas (this EIP), a constant fee of 0.0005 ETH, and the dynamic fee of an earlier revision;
- **the pre-registration period:** the time between the contract's deployment and the EIP's activation;
- **the level of the constant fee.**

It complements the [adversarial analysis](./adversarial-analysis.md), which measures the gas of each request on the current contract and estimates what it costs to fill the queue. Here we instead search for the cheapest ways to delay validators, and model how ordinary users react to the higher base fees an attack causes, since that reaction sets how long an attacker can keep them high.

## Summary

- **With no fee, the lead time stays under a month.** At central demand, with 30 days of pre-registration and 90 days from activation to the deadline, a validator willing to pay 0.06 ETH needs about 13 and a half days of lead time against a 10k ETH attacker, 17 days against 100k ETH and 23 days against 1M ETH. The longest window we find, for a validator willing to pay only 0.03 ETH against 1M ETH, is 24 days.
- **A fee helps most against small and medium attackers.** A constant fee of 0.0005 ETH cuts the lead time to about 18 hours against 10k ETH and about 7 and a half days against 100k ETH.
- **Against the largest attackers, the fee matters less than the pre-registration period.** Such an attacker can pay the fee on every request, so its window is set by how many spam records it prepared before activation. Against 1M ETH, the window is about 21 days with a 0.0005 ETH fee and 23 days without one. With 14 days of pre-registration instead of 30, it falls to about 11 days with or without the fee.
- **The dynamic fee does not protect validators who will pay little.** It makes spam unaffordable, so the attacker has to price validators out instead. Against 1M ETH, a validator willing to pay 0.03 ETH still needs about 23 days.
- **Every honest registration pays the fee.** A million registrations pay about 11 ETH in gas alone, about 512 ETH with a 0.0005 ETH fee, and about 3,012 ETH with a 0.003 ETH fee, the fee that minimises the lead time for validators who will pay least.

## Contract version

We analyse the contract planned for `hegota-devnet-1` ([sys-asm#62](https://github.com/ethereum/sys-asm/pull/62) at `bc5fa024`), which charged a constant fee of 0.0005 ETH. The gas-only policy is the same contract without that fee. The contract in EIP-8483 has since changed: it charges no fee, its calls and constructors are non-payable, and it calls a newer version of the standalone leanXMSS verifier. The queue layout, the five-slot records, the request sizes and the consolidation path are unchanged.

We measured gas under Glamsterdam rules ([EIP-8037](../../EIPS/eip-8037.md) state gas and the [EIP-7976](../../EIPS/eip-7976.md) calldata floor). The [adversarial analysis](./adversarial-analysis.md) measures the current contract on the Bogota execution spec, which also includes [EIP-2780](../../EIPS/eip-2780.md) and [EIP-8038](../../EIPS/eip-8038.md). Its spam measurements agree with ours. For a batched zero consolidation:

- **With no fee, over the attacker's own records:** 12,825 gas there, against our 13k.
- **With a fee, over the attacker's own records:** about 21.8k there, against our 22k. A fee-paying call adds 9,000 gas, so we add it to the adversarial analysis's zero-fee measurements in this and the next two bullets.
- **With a fee, over an empty slot:** about 129.7k there, against our 32k + 98k.
- **With a fee, over an honest record:** about 71.8k there (counted against the block), against our 72k.

Code, inputs and the supporting tables are in [misilva73/eip-8483-spam-analysis](https://github.com/misilva73/eip-8483-spam-analysis/tree/2394d5d381f0141fb5862e1ebfc6b63360717995).

## Method

### How we measure an attack

Registration runs between three points in time:

- **Deployment.** The contract goes live. From then on, validators can send registrations, which wait in the queue.
- **Activation.** The consensus layer starts processing the queue, up to 1,024 requests per block. Unless stated otherwise, this comes 30 days after deployment.
- **Deadline.** The migration fork sets it. A validator whose registration has not been processed by then may be ejected. We assume it comes 90 days after activation.

An attacker can hold up an honest validator in two ways. It can put spam ahead of the validator in the queue, so the validator's request takes longer to be processed. Or it can push the base fee so high that registering costs more than the validator will pay, so the validator has to wait for the attack to end before it can submit.

We measure each attack by the **delay** it causes: how much later an honest registration is processed than it would be without the attack. Spam ahead of the validator adds the time the queue takes to drain. Being priced out adds the time until the attack ends, plus the blocks the base fee needs to fall back. The **exposure window** $\Delta(W)$ is the longest delay an attacker with budget $W$ can cause with any of the attacks we test.

An attacker gets the most out of an attack by timing it to end at the deadline. The exposure window is therefore the lead time a validator needs: **a registration submitted more than $\Delta(W)$ before the deadline is processed in time**, whatever the attacker does. One submitted later can miss it.

![Registration timeline from deployment to deadline, with the exposure window shaded before the deadline](./spam-analysis/exposure_window.png)

### The attacks we test

We test four attacks. The first targets the period before activation, and the other three run in the hours or days before the deadline. Three of them put spam ahead of validators in the queue, and one prices validators out:

- **Pre-activation backlog.** Fill the queue before activation, so that it is still full at the deadline. To last the 90 days to the deadline, the backlog would need 3,072 spam requests in every block of the 30 days before activation. New queue slots are limited by the state gas target: a block at the target holds at most about 1,021 of them (100M state gas over the 97,920 of a new slot), and next to ordinary demand the most we find is 924, with the base fee held at 1,000 gwei. Even a 1M ETH attacker's backlog drains within about 24 days of activation, so this attack never sets the window. [Feasibility](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/pre_activation.md)
- **Burst.** Shortly before the deadline, fill whole blocks with spam. Each block adds more spam than the 1,024 requests the queue drains, so the queue jumps. But every full block raises the base fee by 12.5%, so each extra block costs more than the last, and the delay grows only with the logarithm of the budget.
- **Rebuild.** Add spam faster than the queue drains, while keeping blocks at the gas target so the base fee does not rise. The queue then grows block after block for hours or days. This works only because spam can be made very cheap, as the next section explains.
- **Lockout.** Fill blocks with the attacker's own transactions until registering costs more than validators will pay, and keep the base fee there. Validators then have to wait until the attack ends. A fee counts towards what registering costs, so the higher the fee, the lower the base fee the attacker needs: about 231 gwei under the constant fee for a validator willing to pay 0.06 ETH. If the attacker fills the held blocks with spam, a queue also builds behind the lockout (the **lockout with spam**).

For each policy and budget, we search over how high the attacker pushes the base fee, when it stops, where it writes its spam and what base fee it holds before activation, and keep the attack that causes the longest delay.

![Base fee and spam queue for the best attack with 100k ETH under each policy](./spam-analysis/attack_paths.png)

*Best attack with 100k ETH, central demand, a validator willing to pay 0.06 ETH. Under gas-only (this EIP), the attacker holds 10 gwei for about 4 and a half days while its queue grows to about 17 days. Under the constant fee, the rebuild holds about 4 gwei for almost 5 days, until its budget runs out, and leaves a queue of about 7 and a half days. Under the dynamic fee, the attacker locks validators out at 163 gwei for about a day. The figures label the 0.0005 ETH constant fee "constant fee (EIP)", after the revision it was taken from.*

### How the attacker writes its spam

The burst, the rebuild and the lockout with spam all put spam in the queue, and what that spam costs depends on what the attacker sends and where it lands. We found four details that matter by running the contract's bytecode on the execution-specs EVM:

- **Spam needs no signature.** A registration (2,394 bytes) carries a leanXMSS proof of possession, which the contract checks by calling a standalone verifier. A consolidation (128 bytes) carries none, and the contract checks neither of its public keys, only that 32 of its bytes are zero. The cheapest spam is therefore a consolidation of 128 zero bytes. Of the five storage slots its record takes, only the one holding the sender's address is non-zero.
- **Queue slots are reused.** Records are not cleared after they are dequeued, and when the queue empties its pointers reset to position 0. A later request overwrites an old record instead of creating new storage, so it pays no state gas.
- **Rewriting an identical record is almost free.** If a request matches the record already stored in its slot, the storage writes change nothing and cost almost no gas.
- **One request can be replayed.** A relay contract stores one request and sends it to the registration contract repeatedly, up to 767 times per transaction. The attacker pays the transaction's base cost once per transaction, not once per request.

The attacker exploits these details in three steps:

1. **Prepare, right after deployment.** The attacker sends millions of copies of the zero consolidation, filling the low queue positions with identical records. Each copy creates new storage, which costs state gas. Blocks already sit at the gas target, so the attacker raises the base fee slightly to crowd out some ordinary users and make room. The higher the base fee it holds, the more records it fits (table below). Honest validators that register before activation pay that base fee too.
2. **Wait.** After activation, the network drains these records and discards them as invalid, but they stay in storage. They can only be overwritten once the queue has emptied, so the attacker waits until the backlog has drained, including the honest registrations sent before activation. After this first drain, honest validators register less than once per block on average. The queue therefore empties almost every block, and new requests start again at position 0.
3. **Attack, near the deadline.** The attacker's spam now lands on its own prepared records. It does not need exact positions, because every prepared record is the same. Honest requests take under 1% of them and only make the attacker's writes slightly dearer.

The table shows how much gas a zero consolidation uses under the constant fee, depending on what it overwrites, and how many fit in a block at the 100M gas target. Honest validators never get the saving in the last row, because their requests always differ from the record they overwrite. [Gas measurements](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/gas.md)

| Spam written over | Gas per request | Spam per block at the target |
| --- | ---: | ---: |
| an empty slot | 32k + 98k state | 1,021 |
| an honest validator's old record | 72k | 1,392 |
| the attacker's own identical record | **22k** | **4,582** |

Over its own records, the attacker fits more than four times the drain into a block at the gas target. This is what lets the rebuild grow the queue without raising the base fee, and it makes every other spam attack cheaper too.

How many records the attacker can prepare depends on the base fee it holds before activation. The table shows this for 30 days of pre-registration at central demand, with the time those records take to drain at 1,024 per block. [Pre-spam capacity](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/pre_spam.md)

| Base fee held before activation | Records per block | Records over 30 days | Gas per record | Drain time |
| ---: | ---: | ---: | ---: | ---: |
| 0.016 gwei | 368 | 80M | 0.000002 ETH | 10.8 days |
| 0.1 gwei | 565 | 122M | 0.000013 ETH | 16.6 days |
| 10 gwei | 780 | 168M | 0.0013 ETH | 22.9 days |
| 1,000 gwei | 924 | 200M | 0.13 ETH | 27.1 days |

What spam costs on top of gas depends on the policy:

- **Gas-only (this EIP).** Spam pays nothing but gas, and uses even less of it: 13k per request over its own records instead of 22k, because a call that sends no value skips the 9,000 gas value-transfer cost.
- **Constant fee.** Each record pays the fee twice, once when the attacker prepares it and once when it reuses it. At 0.0005 ETH that adds about 1 ETH for every thousand spam requests, and about 40k ETH to prepare 80 million records.
- **Dynamic fee.** Every request beyond 512 in a block multiplies the fee by $e^{1/17}$. This limits the burst to a single block and makes the rebuild impossible.

### How we model it

**Fee market.** How long an attacker can hold a base fee depends on how ordinary users react to it. We run a deterministic block model with demand from our [Glamsterdam fee-market simulation](https://ethresear.ch/t/from-60m-to-200m-simulating-glamsterdam-s-fee-market/25957) at a 200M gas limit. Demand reacts to a smoothed price with elasticity 0.2, builders order by tip, and the base fee follows EIP-1559 on the busier of the execution and state gas dimensions. We run the model once per demand case and base fee level, then apply each policy's fees and gas afterwards.

**Policies.** We compare three policies, all on the same contract and queue:

| Policy | Before activation | After activation |
| --- | --- | --- |
| Gas only (this EIP) | none | none |
| Constant fee (earlier revision) | 0.0005 ETH | 0.0005 ETH |
| Dynamic fee (earlier revision) | 0.0005 ETH | starts at 1 wei and multiplies by $e^{1/17}$ for every request beyond 512 in a block |

The dynamic fee's honest registrations use more gas after activation (368k against 257k), because they also re-create a per-block counter slot.

**Scenarios.**

- **Timeline.** Activation 30 days after deployment and the deadline 90 days after activation. We vary the pre-registration period from 7 to 60 days in a separate sweep.
- **Validators.** 1,000,000 validators must register (a December 2026 snapshot gives 677,699), and half of them register before activation. Honest consolidations are counted among them.
- **Attacker budget.** 10k to 1M ETH. The largest is roughly 1% of the circulating ETH supply.
- **Network demand.** Low (base fee at its floor), central and high cases, from the Glamsterdam simulation.
- **Willingness to pay, $C_H$.** The most an honest validator will spend on one registration before it waits instead. Each value is what a validator would lose by missing the deadline: it keeps its stake but loses its rewards while it exits and re-enters (assuming a 2.8% APR).

| $C_H$ | Who it represents |
| --- | --- |
| 0.03 ETH | A 32 ETH validator, ejected with today's queues |
| **0.06 ETH** (central) | A 32 ETH validator, ejected when 20,000 ejected validators re-enter at once |
| 0.8 ETH | The mean `0x02` validator (790 ETH), ejected with today's queues |

**Checks.** Gas is measured on the `hegota-devnet-1` contract and the standalone leanXMSS verifier it calls, with registrations signed by the lean-xmss reference signer. The EVM tests check that both kinds of request are accepted, and that a bad signature, a short fee, a registration with the consolidation prefix and a missing verifier are rejected. The spam gas agrees with the independent measurements of the current contract in the [adversarial analysis](./adversarial-analysis.md) (see [Contract version](#contract-version)). The block model's settled state matches the Glamsterdam simulator. The queue recursion, lockout formula, window search and dynamic fee are unit-tested, and the dynamic fee is checked against its contract.

## Results

### Lead times by policy

The table shows the exposure window at central demand, with 30 days of pre-registration. [All demand cases](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/windows.md) · [All spending limits](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/windows_by_CH.md)

| $C_H$ | Policy | 10,000 ETH | 100,000 ETH | 500,000 ETH | 1,000,000 ETH |
| --- | --- | ---: | ---: | ---: | ---: |
| 0.03 ETH | Gas only (this EIP) | 13d12h | 17d2h | 22d20h | 24d0h |
| | Constant fee | 18h14min | 7d12h | 18d23h | 22d20h |
| | Dynamic fee | 5h24min | 2d6h | 11d7h | 22d14h |
| **0.06 ETH** | **Gas only (this EIP)** | **13d12h** | **17d2h** | **20d6h** | **22d20h** |
| | Constant fee | 18h14min | 7d12h | 15d11h | 20d17h |
| | Dynamic fee | 2h34min | 1d2h | 5d10h | 10d20h |
| 0.8 ETH | Gas only (this EIP) | 13d12h | 17d2h | 18d23h | 20d1h |
| | Constant fee | 18h14min | 7d12h | 15d11h | 16d18h |
| | Dynamic fee | 8min | 1h43min | 8h45min | 17h32min |

![Exposure window against attacker budget for each policy, one panel per validator spending limit](./spam-analysis/delta_vs_budget.png)

*Lines are central demand; shaded bands span the low and high demand cases. Dashed lines mark one hour, one day, one week and one month. "Constant fee (EIP)" is the 0.0005 ETH constant fee; "gas only" is this EIP.*

The figure below shows which attack sets the window in every scenario, with one panel per policy. Each row is a spending limit and demand case, and each column an attacker budget: B for the burst, R for the rebuild, L for the lockout and LS for the lockout with spam. [Attacks](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/attacks.md)

![Which attack sets the exposure window, for each policy, spending limit, demand case and attacker budget](./spam-analysis/attack_map.png)

Three mechanisms explain these windows:

- **Under gas-only, spam is almost free, so prepared spam sets the window at every budget.** Preparing records costs only gas, so even a 10k ETH attacker holds about 0.25 gwei before activation and prepares about 130 million records. The rebuild then keeps validators waiting about two weeks at central demand. Larger budgets add little: they can only prepare more records by holding a higher base fee before activation, and lock out validators who will pay 0.03 ETH (from 300k ETH) or 0.06 ETH (from 500k ETH) while spamming. The window stays under a month at every budget.
- **Under the constant fee, the fee limits spam against small and medium attackers.** Every spam record pays the fee twice, so the budget limits how long the attacker can keep the queue full, and the window grows in proportion to the budget up to about 150k ETH. Up to 200k ETH the rebuild sets the window in every demand case, so it is the same at every spending limit. Above that the attacker is limited by how many records it prepared, and the window grows more slowly, converging with gas-only. Against the largest budgets, validators who will pay 0.03 or 0.06 ETH are also locked out while the attacker spams. A burst never wins, because the base fee rises 12.5% with every full block.
- **Under the dynamic fee, the attacker can only lock validators out.** The fee multiplies with every spam request beyond 512 in a block, so spam quickly becomes unaffordable, and preparing spam before activation gains nothing. The attacker has to push the base fee above what validators will pay, about 163 gwei for 0.06 ETH. The window therefore depends only on the spending limit: validators who will pay 0.8 ETH need less than a day against 1M ETH, while those who will pay 0.03 ETH need almost 23 days, about the same as under the constant fee.

**Network demand** matters most for gas-only and against the largest budgets. At low demand the base fee sits at its floor and there is room under the state target for about 520 records per block before activation, so the attacker prepares more spam for free. At a 0.06 ETH spending limit, this lengthens gas-only's window against 10k ETH from about 13 and a half to 17 and a half days, and the constant fee's against 1M ETH from about 21 to 22 days. Against small budgets the constant fee changes little (about 21 hours at low demand and 11 at high demand against 10k ETH). Demand elasticity from 0.1 to 1.0 moves the constant fee's central window against 100k ETH between about 7 and 9 days. [Elasticity](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/elasticity.md)

**Cost to honest validators.** Without an attack, a million registrations pay about 11 ETH in gas alone. The constant fee brings this to about 512 ETH and the dynamic fee to about 263 ETH, because its fee falls to 1 wei after activation. [Honest costs](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/honest_cost.md)

### The pre-registration period

The attacker prepares its spam between deployment and activation, so every extra day of pre-registration gives it another day of records. How long those records take to drain depends on the base fee the attacker holds: a day of preparation adds about 8 and a half hours of drain at 0.016 gwei, about 18 hours at 10 gwei, and at most almost a full day at any base fee, because a block holds at most about 1,021 new records and the queue drains 1,024 per block.

Against large attackers, these records set the window. We therefore varied the period from one week to two months against the largest attacker, 1M ETH, keeping 90 days from activation to the deadline. The table shows the exposure window at central demand. [Other demand cases](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/pre_registration_by_demand.md) · [Attacks](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/pre_registration_attacks.md) · [All spending limits](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/pre_registration.md)

| $C_H$ | Policy | 7 days | 14 days | 21 days | 30 days | 45 days | 60 days |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.03 ETH | Gas only (this EIP) | 15d2h | 15d2h | 16d19h | 24d0h | 34d6h | 45d16h |
| | Constant fee | 15d18h | 15d18h | 16d19h | 22d20h | 32d8h | 37d21h |
| | Dynamic fee | 22d14h | 22d14h | 22d14h | 22d14h | 22d14h | 22d14h |
| **0.06 ETH** | **Gas only (this EIP)** | 7d6h | 11d16h | 16d19h | **22d20h** | 32d8h | 40d13h |
| | Constant fee | 7d12h | 11d5h | 16d0h | 20d17h | 23d23h | 30d22h |
| | Dynamic fee | 10d20h | 10d20h | 10d20h | 10d20h | 10d20h | 10d20h |
| 0.8 ETH | Gas only (this EIP) | 5d1h | 9d18h | 14d2h | 20d1h | 29d12h | 37d22h |
| | Constant fee | 4d7h | 8d7h | 12d1h | 16d18h | 23d23h | 30d22h |
| | Dynamic fee | 17h32min | 17h32min | 17h32min | 17h32min | 17h32min | 17h32min |

![Exposure window against 1M ETH by time from deployment to activation, one panel per validator spending limit](./spam-analysis/pre_registration.png)

*Attacker budget 1M ETH. Lines are central demand; shaded bands span the low and high demand cases. The vertical line marks the 30 days assumed elsewhere.*

- **The dynamic fee does not depend on the period**, because its attacker does not spam and has nothing to prepare.
- **For the other two policies, the window grows almost linearly with the period**, by about 3 to 4 and a half days per week, wherever prepared spam sets it. Going from 30 days to 14 roughly halves the window against 1M ETH: for a validator willing to pay 0.06 ETH, from about 23 to 11 and a half days under gas-only and from about 21 to 11 days under the constant fee.
- **Below a month, gas-only and the constant fee converge.** To prepare enough spam in fewer days, the attacker has to hold a higher base fee before activation. The gas for each record then costs more than the fee, so the fee adds little to what spam costs.
- **One week helps further for validators willing to pay 0.06 or 0.8 ETH, but not for those who will pay 0.03 ETH.** Below two weeks, the attacker does better against them by locking them out and spamming over honest records, which needs no preparation.
- **A short period raises what early registrants pay.** Honest validators that register before activation pay the base fee the attacker holds. Against 1M ETH at a 0.06 ETH spending limit, a registration before activation costs about 0.006 ETH under gas-only with 30 days of pre-registration and about 0.04 ETH with 14 days (0.003 and 0.017 ETH under the constant fee). This stays below every spending limit.

The pre-activation backlog stays out of reach across the range: even with two months of pre-registration, a backlog still full at the deadline needs 1,536 spam requests per block, half as many again as a block can hold.

### Choosing a constant fee

Raising a constant fee has two opposite effects on the window:

- **It makes spam more expensive.** The attacker pays the fee on every spam record, which shortens the window.
- **It makes the lockout cheaper.** Honest validators pay the fee too, which leaves less of their budget for gas. A smaller rise in the base fee is then enough to price them out, which lengthens the window.

At low fees the first effect wins and the window shrinks as the fee rises. At high fees the second wins and the window grows again, until a fee close to the spending limit prices validators out permanently. For each budget there is therefore a fee that minimises the window. We scanned fees from 0.00001 to 0.7 ETH with both 30 and 14 days of pre-registration.

![Exposure window against the constant fee, one line per spending limit, for the smallest and largest budgets and two pre-registration times](./spam-analysis/delta_vs_fee.png)

*Attacker budgets 10k ETH (left) and 1M ETH (right), with 30 days (top) and 14 days (bottom) of pre-registration. Lines are central demand; shaded bands span the low and high demand cases. The vertical line, labelled "EIP fee", marks the earlier revision's fee of 0.0005 ETH.*

- **Against small attackers, the fee is the main defence.** The budget limits how much spam the attacker can afford, so above about 0.0001 ETH doubling the fee roughly halves the window. The pre-registration period matters only at the lowest fees, where even a small attacker can afford to prepare plenty of spam.
- **Against the largest attackers, low fees barely matter.** The attacker can pay the fee on all the spam it prepared, so prepared spam sets the window. Only fees from about 0.001 ETH with 30 days of pre-registration, and about 0.003 ETH with 14, make spam expensive enough to shorten it.
- **The optimal fee depends mostly on what validators will pay**, at about a tenth of it, and hardly on the budget or the pre-registration period.

The table shows the fee with the shortest window at central demand, and compares its window with a 0.0005 ETH fee. [Fee scan](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/fee_best.md)

| $C_H$ | Budget | Optimal fee | Its window | 0.0005 ETH, 30 days | 0.0005 ETH, 14 days |
| --- | --- | ---: | ---: | ---: | ---: |
| 0.03 ETH | 10,000 ETH | 0.003 ETH | 4h7min | 18h14min | 18h14min |
| | 100,000 ETH | 0.003 ETH | 1d17h | 7d12h | 6d3h |
| | 500,000 ETH | 0.003 ETH | 8d15h | 18d23h | 10d17h |
| | 1,000,000 ETH | 0.003 ETH (30 days), none (14 days) | 17d7h, 15d2h | 22d20h | 15d17h |
| 0.06 ETH | 10,000 ETH | 0.007 ETH | 2h0min | 18h14min | 18h14min |
| | 100,000 ETH | 0.007 ETH | 20h18min | 7d12h | 6d3h |
| | 500,000 ETH | 0.007 ETH | 4d6h | 15d11h | 10d1h |
| | 1,000,000 ETH | 0.007 ETH | 8d11h | 20d17h | 11d5h |
| 0.8 ETH | 10,000 ETH | 0.15 ETH | 6min | 18h14min | 18h14min |
| | 100,000 ETH | 0.1 ETH | 1h21min | 7d12h | 6d3h |
| | 500,000 ETH | 0.1 ETH | 6h56min | 15d11h | 7d21h |
| | 1,000,000 ETH | 0.1 ETH | 13h55min | 16d18h | 8d7h |

At its optimum, the window is the same with 30 and 14 days of pre-registration, except for validators who will pay 0.03 ETH against 1M ETH. There the lockout over honest records sets the window even with no fee, so with 14 days any fee only makes it longer.

A fee above a validator's optimum makes the lockout cheaper, so the validators who will pay least are the most sensitive to it. A fee chosen for them is **0.003 ETH**, their optimum at every budget with 30 days of pre-registration and up to 500k ETH with 14 days. The table shows the windows at that fee, at central demand.

| $C_H$ | Pre-registration | 10,000 ETH | 100,000 ETH | 500,000 ETH | 1,000,000 ETH |
| --- | --- | ---: | ---: | ---: | ---: |
| 0.03 ETH | 30 or 14 days | 4h7min | 1d17h | 8d15h | 17d7h |
| 0.06 ETH | 30 days | 3h34min | 1d10h | 7d2h | 13d14h |
| | 14 days | 3h34min | 1d10h | 6d13h | 10d16h |
| 0.8 ETH | 30 days | 3h34min | 1d10h | 7d2h | 13d14h |
| | 14 days | 3h34min | 1d10h | 6d13h | 7d23h |

Against up to 100k ETH, every validator then needs under 2 days of lead time, against about 7 and a half days at 0.0005 ETH and about two weeks or more with no fee. Against 1M ETH, validators who will pay 0.03 ETH still need about 17 days, because the attacker locks them out.

**Cost to honest validators.** Each 0.0001 ETH of fee adds about 100 ETH to what a million honest registrations pay, on top of about 11 ETH of gas. [Cost by fee](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/fee_cost.md) · [Fees meeting each target](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/report/tables/fee_choice.md)

| Fee | Paid by 1,000,000 honest registrations |
| ---: | ---: |
| none (this EIP) | 11 ETH |
| 0.0002 ETH | 212 ETH |
| 0.0005 ETH | 512 ETH |
| 0.001 ETH | 1,012 ETH |
| 0.003 ETH | 3,012 ETH |
| 0.007 ETH | 7,012 ETH |
| 0.1 ETH | 100,012 ETH |

## Assumptions and limitations

- **The contract analysed predates the current one.** We measure the `hegota-devnet-1` contract under Glamsterdam rules and model gas-only by removing its fee. The spam gas agrees with the adversarial analysis's measurements of the current contract (see [Contract version](#contract-version)), but we have not re-run the full analysis on it.
- **Every validator has the same fixed spending limit**, set to what missing the deadline would cost it. In practice validators differ. Inattentive owners, and staking tools whose fee caps sit near normal prices, would pay less, which makes lockouts longer. Validators should also pay more as the deadline nears. This input sets every dynamic-fee window, the constant fee's against the largest attackers and the optimal fee.
- **We search one family of attacks**: raise the base fee to one level and keep it there, with one choice of filler and one pre-activation base fee per run. An attacker that mixes strategies could do somewhat better, so the windows show what a capable attacker can do, not a proven worst case.
- **The attacker holds one base fee for the whole period before activation** and writes its pre-spam under the state target next to ordinary users. The search picks the best level for each attack. Capping the attacker at 368 records per block would limit every window that reuses prepared records to about 11 days.
- **We follow each attack for at most 90 days**, the period between activation and the deadline. No window reaches that cap.
- **No one intervenes.** Anyone watching would notice blocks filled for days with millions of identical consolidations, or a lockout lasting days at over 100 gwei, but in the model builders and the community do nothing.
- **Other reasons to charge a fee**, such as state growth or consensus-layer load, are out of scope.

More detail is in the [model description](https://github.com/misilva73/eip-8483-spam-analysis/blob/2394d5d381f0141fb5862e1ebfc6b63360717995/MODEL.md).

## Reproducing the analysis

From the root of [misilva73/eip-8483-spam-analysis](https://github.com/misilva73/eip-8483-spam-analysis/tree/2394d5d381f0141fb5862e1ebfc6b63360717995), with the committed inputs (about 7 minutes):

```bash
bash run_all.sh
```

`bash run_all.sh --all` also regenerates the inputs. It downloads the pinned sources (an execution-specs snapshot carrying the `hegota-devnet-1` contracts, the lean-xmss reference signer, two earlier EIP-8483 revisions for the dynamic-fee comparison, and the Glamsterdam simulator run `20260907T122124Z`, about 400 MB), checks their hashes, and queries a public beacon node.
