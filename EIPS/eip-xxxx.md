---
eip: XXXX
title: Compute Token Standard — Metered GPU and Model-Time Settlement
description: A standard interface for escrowing, metering, proving, and settling payment for GPU-seconds and model-tokens
author: Adam Shirey (@ariel3samael57-sonofjerry)
status: Draft
type: Standards Track
category: ERC
created: 2026-12-12
requires: 20, 165

## Abstract

This ERC defines a standard interface for buying and selling metered compute: GPU-seconds qualified by compute class, and model-tokens qualified by model and direction. A buyer escrows an ERC-20 payment against a job specification; a staked provider accepts, executes, and submits a result hash with a metering attestation; after a dispute window, escrow settles per an on-chain-readable fee split. The standard specifies metering units, the escrow lifecycle, proof-of-compute evidence formats, provider staking and slashing, and a signed quote format for price discovery. It does not specify pricing, routing policy, or token economics.

## Motivation

Compute billing is fragmented: every provider invents its own unit, price, and invoice; payment is fiat-gated; idle GPUs are stranded for lack of a standard rent-meter-prove-pay loop; and per-token model pricing has no common metering definition, making prices incomparable. Bilateral trust is manual — buyers prepay strangers, providers work for strangers, disputes have no shared evidence format.

Token standards solved the analogous problem for assets: ERC-20 made every token wallet-compatible. A compute settlement standard makes every provider buyer-compatible and every buyer provider-compatible, with one integration instead of N. The natural first buyer is an autonomous agent holding a compute budget: no card, no invoice, no human in the payment loop, full on-chain audit trail.

A reference implementation already runs end-to-end on a public testnet (Sei atlantic-2, December 11, 2026): post → accept → submit → complete settled on-chain with result-hash matching against independent re-execution and the fee split verified to the decimal; a volunteer loop completed 6 hash-matched workunits with 12 credit payments. This proposal standardizes that working interface, with its known gaps named in Security Considerations.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119.

### Metering units

- A **GPU-second (GS)** unit MUST be qualified by a compute class identifier (e.g. `gs:A100-80GB`, `gs:RTX4090`, `gs:T4`). A class SHOULD be defined by a public benchmark profile, not a marketing name.
- A **model-token (MT)** unit MUST be qualified by model identifier and direction: `mt:<model>:in`, `mt:<model>:out`, `mt:<model>:cache-read`. Reasoning/internal tokens MUST count as output unless the model publishes a separate class.
- A job is priced as a bundle of units. Providers quote per-unit; the interface MUST NOT hide unit conversions.

### Interfaces

```solidity
interface ICTS1Marketplace {
    struct UnitBundle { bytes32 unitClass; uint256 quantity; }
    struct FeeSplit { address[] recipients; uint16[] basisPoints; } // sum MUST be 10000

    event JobPosted(uint256 indexed jobId, address indexed buyer, uint256 maxPrice, uint64 deadline, bytes32 resultSpecHash);
    event JobAccepted(uint256 indexed jobId, address indexed provider);
    event ResultSubmitted(uint256 indexed jobId, bytes32 resultHash, bytes meterProof);
    event JobCompleted(uint256 indexed jobId, uint256 paid);
    event JobDisputed(uint256 indexed jobId, bytes32 evidenceHash);
    event ProviderStaked(address indexed provider, uint256 amount);
    event ProviderSlashed(address indexed provider, uint256 amount, bytes32 reasonHash);

    /// @notice Buyer escrows payment for a job. Fee split MUST be readable before posting.
    function postJob(UnitBundle[] calldata units, uint256 maxPrice, uint64 deadline, bytes32 resultSpecHash) external returns (uint256 jobId);
    /// @notice A staked provider claims the job; escrow locks.
    function acceptJob(uint256 jobId) external;
    /// @notice Provider submits result hash plus signed metering attestation.
    function submitResult(uint256 jobId, bytes32 resultHash, bytes calldata meterProof) external;
    /// @notice After dispute window or buyer confirmation, escrow settles per fee split.
    function completeJob(uint256 jobId) external;
    /// @notice Opens the dispute path; provider stake is at risk.
    function dispute(uint256 jobId, bytes32 evidenceHash) external;
    function feeSplit() external view returns (FeeSplit memory);
    function disputeWindow() external view returns (uint64 seconds_);
    function minimumStake() external view returns (uint256);
}
```

Implementations MUST support ERC-165 interface detection. Settlement token MUST be ERC-20. The fee split is a parameter set, not standardized economics; it MUST be readable on-chain before a job is posted and MUST NOT change for an already-posted job.

### Proof of compute

Settlement MUST require evidence the work happened, in at least one of these profiles:

- **Result-hash matching** (deterministic work): replicated execution, hashes compared.
- **Meter attestation**: signed metering records (units consumed, wall time, class) from the provider runtime, with spot-check re-execution by buyer or verifier.
- **TEE attestation** (OPTIONAL profile): hardware attestation where available; MUST NOT be required — the standard must work on consumer hardware.

### Staking and slashing

Providers MUST stake the settlement token to accept jobs. Proven fraud (hash mismatch on replicated work, meter forgery) MUST slash stake. Minimum stake is a marketplace parameter readable via `minimumStake()`.

### Price discovery

Providers publish per-unit quotes on-chain or via a signed quote feed anchored on-chain. The standard defines the quote format (unit class, per-unit price, validity window, provider signature); routing policy is out of scope.

## Rationale

- **Units before marketplace.** The missing piece is common metering, not another venue; standardizing units + escrow + proof lets any marketplace interoperate.
- **Fee split as parameter.** Hard-coding economics (the reference uses provider 95% / burn 2.5% / staker 1.5% / project 0.5% / treasury 0.5%) would freeze one project's choices into an industry standard; readability is standardized, values are not.
- **Proof profiles, not one proof.** Deterministic batch work, inference serving, and TEE-equipped datacenters have different evidence; one mandatory profile would exclude the others.
- **ERC-20 settlement.** Reuses wallet/exchange tooling; the standard is about compute, not a new asset class.

## Backwards Compatibility

No existing ERC covers compute settlement; this proposal is additive. It requires ERC-20 (settlement) and ERC-165 (detection) and conflicts with neither.

## Test Cases

Conformance suite:

1. Post → accept → submit → complete settles escrow exactly per fee split (basis points sum 10000, rounding dust assigned deterministically).
2. `completeJob` before dispute window without buyer confirmation reverts.
3. Dispute freezes settlement; proven hash mismatch slashes stake and refunds buyer.
4. Unstaked provider cannot `acceptJob`; stake below `minimumStake()` cannot accept.
5. Fee split readable pre-post and immutable for posted jobs.
6. Meter attestation with invalid signature is rejected.
7. ERC-165 `supportsInterface` returns true for ICTS1Marketplace.

Reference vectors from the testnet pilot: 100-unit job settled provider +95 / burn +2.5 / staker +1.5 / project +0.5 / treasury +0.5; 6 workunits hash-matched at 50 credits each.

## Security Considerations

- **Sybil replication.** Hash matching proves consistency, not independence; replicas on one host (as in the current reference) do not prove honest execution. Verifier diversity requirements are marketplace policy and MUST be documented by implementers.
- **Meter forgery.** Signed attestations shift trust to runtime keys; spot-check re-execution and slashing are the mitigations, not prevention.
- **Unauthenticated listeners.** Provider/buyer endpoints MUST authenticate before mainnet use; the reference volunteer listener is unauthenticated pending hardening.
- **Escrow custody.** Contracts hold buyer funds; audit before mainnet value is REQUIRED practice, multisig control of admin functions RECOMMENDED.
- **Regulatory.** Whether a compute-credit token is a security in any jurisdiction is out of scope for this ERC and a question for counsel before public deployment. This standard defines an interface, not an offering.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
