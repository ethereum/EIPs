---
eip: 8051
title: Precompile for ML-DSA signature verification
description: Precompiled contracts for FIPS-204 ML-DSA-65 and ML-DSA-87 signature verification
author: Renaud Dubois (@rdubois-crypto), Simon Masson (@simonmasson)
discussions-to: https://ethereum-magicians.org/t/eip-8051-ml-dsa-verification/25857
status: Draft
type: Standards Track
category: Core
created: 2025-10-15
requires: 7932
---

## Abstract

This proposal adds precompiled contracts that perform signature verifications using ML-DSA, the NIST module-lattice signature scheme specified in FIPS-204. Two parameter sets are supported:

* **ML-DSA-65**, NIST security category 3,
* **ML-DSA-87**, NIST security category 5.

Two precompile contracts are specified:

* `VERIFY_MLDSA65`: verifies a ML-DSA-65 signature compliant to FIPS-204.
* `VERIFY_MLDSA87`: verifies a ML-DSA-87 signature compliant to FIPS-204.

Both take the public key and the signature in the encodings of FIPS-204 and use the hash functions of FIPS-204. ML-DSA-44 (NIST security category 2) and variants deviating from FIPS-204 are out of the scope of this EIP.

## Motivation

Quantum computers pose a long-term risk to classical cryptographic algorithms. In particular, signature algorithms based on the hardness of the Elliptic Curve Discrete Logarithm Problem (ECDLP) such as secp256k1, are widely used in Ethereum and threatened by quantum algorithms. This exposes potentially on-chain assets and critical infrastructure to quantum adversaries.

Integrating post-quantum signature schemes is crucial to future-proof Ethereum and other EVM-based environments. It shall be noted that infrastructure for post-quantum signatures should be deployed before quantum adversaries are known to be practical because it takes on the order of years for existing applications to integrate.

Dilithium, a lattice-based scheme standardized by NIST as FIPS-204, offers high security against both classical and quantum adversaries. As the main winner of the standardization, the scheme has been selected as the main alternative to elliptic curve signature algorithms, making it a serious option for Ethereum.

While the signature size (3.3kB for ML-DSA-65, 4.6kB for ML-DSA-87) and public key size (2kB and 2.6kB) are larger than other post-quantum candidates such as Falcon FN-DSA, this scheme is more flexible in terms of parameters. It is thus possible to derive a zero-knowledge version of Dilithium, keeping the security of the scheme together with an efficient in-circuit verification. This EIP does not dig into the details of this instance.

ML-DSA has a simpler signer algorithm than FN-DSA, making hardware implementation easier.
Finally, ML-DSA is based on the same mathematical construction as Kyber, the Post-Quantum Key Exchange algorithm standardized by NIST as FIPS-203.
All these properties make ML-DSA well-suited for blockchain applications.

In the context of the Ethereum Virtual Machine, ML-DSA verification is expensive: SHAKE128 and SHAKE256 rely on the `Keccak_f` permutation, which has no EVM opcode, and the polynomial arithmetic has to be emulated on 256-bit words. An optimized Solidity verifier costs about 1.2M gas of execution for ML-DSA-65 and 1.6M gas for ML-DSA-87. It also requires the public key in an expanded form of 38kB and 68kB, which adds about 0.5M and 0.9M gas of calldata to each verification. A precompile brings the cost of a verification down by about two orders of magnitude, with the standard encodings of the NIST specification for the public key and the signature.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

The following specification provides two precompiled contracts:

|**Precompiled contract**|**1**|**2**|
|-|-|-|
|**Name**|`VERIFY_MLDSA65`|`VERIFY_MLDSA87`|
|**Address**| 0x25| 0x26|
|**Gas cost**|  17000| 27000|

The addresses are provisional. They avoid the addresses used by other proposals at the time of writing and are set when the EIP is scheduled for a network upgrade.

ML-DSA can be instantiated for three security levels: NIST security categories 2, 3 and 5. This EIP covers category 3 (ML-DSA-65) and category 5 (ML-DSA-87). Category 2 (ML-DSA-44) is left out on purpose, as explained in the Rationale.

For the two parameter sets of this EIP, the following parameters are fixed:

* Polynomial degree: `n = 256`,
* Field modulus: `q = 8380417`,
* Number of dropped bits of `t`: `d = 13`.

The remaining parameters depend on the parameter set:

|**Parameter**|**ML-DSA-65**|**ML-DSA-87**|
|-|-|-|
|NIST security category|3|5|
|Matrix dimensions `(k, l)`|`(6, 5)`|`(8, 7)`|
|`η`|4|2|
|`τ`|49|60|
|`β = τ * η`|196|120|
|`γ_1`|`2¹⁹`|`2¹⁹`|
|`γ_2`|`(q-1)/32`|`(q-1)/32`|
|`ω` (maximum number of ones in the hint)|55|75|
|`λ` (collision strength of `c_tilde`)|192|256|

These parameters strictly follow NIST. More precisely, `q`, `n`, `k`, `l` and `η` are chosen in order to ensure a hard MLWE related problem, and the remaining parameters are chosen for the hardness of MSIS as well as for the efficiency of the scheme. The parameter `β = τ * η` is the norm bound used in the rejection condition `||z||_∞ < γ_1 - β` in FIPS-204.

The public key and the signature use the encodings of FIPS-204 (`pkEncode`, Algorithm 22, and `sigEncode`, Algorithm 26), without any expansion or precomputation:

* The public key is the concatenation of the 32-byte seed `ρ` and of the `k` polynomials of `t1`, packed with 10 bits per coefficient.
* The signature is the concatenation of `c_tilde`, of the `l` polynomials of `z`, packed with 20 bits per coefficient, and of the hint `h`.

The matrix `A_hat` and the hash `tr` of the public key are recomputed by the precompiled contract at each verification.

|**Size in bytes**|**ML-DSA-65**|**ML-DSA-87**|
|-|-|-|
|`ρ`|32|32|
|`t1`|1920|2560|
|**Public key**|**1952**|**2592**|
|`c_tilde`|48|64|
|`z`|3200|4480|
|`h`|61|83|
|**Signature**|**3309**|**4627**|

### Sub-algorithms of ML-DSA

#### Number Theoretic Transform

Polynomial arithmetic is computed efficiently using Number Theoretic Transform (NTT). Efficient polynomial multiplication can be implemented following the draft NTT EIP. NTT inverse cost is roughly the same as an NTT: $n\log(n)$ additions and $n/2 \log(n)$ multiplications over the field $\mathbb F_q$, where $q=8380417$ and $n=256$.

#### EXtendable Output Function

The verification algorithm requires eXtendable Output Functions (XOF) made from a hash function.
This EIP uses the two XOFs of FIPS-204: SHAKE256 for the hash of the public key, the message representative μ, the challenge and the final check, and SHAKE128 for the expansion of the matrix. Both are sponge constructions built on the `Keccak_f` permutation. Extracting bytes calls the `Keccak_f` permutation as described in Section 3.7 of FIPS-204. These constructions are expensive when computed in the Ethereum Virtual Machine because `Keccak_f` has no EVM opcode, which is one of the reasons for a precompile.

#### Matrix expansion

The matrix `A_hat` of `k * l` polynomials is derived from the seed `ρ` of the public key. The function `expand_a` must be implemented following Algorithm 32 of FIPS-204: each polynomial is sampled in the NTT domain by rejection on the output of SHAKE128, as specified in Algorithm 30 of FIPS-204.

#### Hints in ML-DSA

ML-DSA requires some hint computation. More precisely, the function `use_hint` must be implemented following Algorithm 40 of FIPS-204. The output hint is a polynomial with coefficients in {0,1}. Another function `sum_hint` is required, and counts the number of non-zero values of the hint.

#### Sample In Ball Challenge

In ML-DSA, a challenge is computed using a XOF.
This algorithm `sample_in_ball` outputs a polynomial with τ small coefficients (in {-1,1}).
The values of the coefficients as well as the position in the coefficients list is obtained using the XOF, as specified in Algorithm 29 of FIPS-204.

### ML-DSA verification algorithm

Verifying a ML-DSA signature follows Algorithm 3 of FIPS-204 (`ML-DSA.Verify`) with an empty context string, which calls Algorithm 8 of FIPS-204 (`ML-DSA.Verify_internal`). The same algorithm is used by the two precompiled contracts, with the parameters of ML-DSA-65 for `VERIFY_MLDSA65` and the parameters of ML-DSA-87 for `VERIFY_MLDSA87`.

```python
def VERIFY_MLDSA(public_key, message, signature) -> bool:
    ρ, t1 are decoded from public_key
    c_tilde, z, h are decoded from signature
    if h is not properly encoded, return False

    A_hat = expand_a(ρ)
    tr = shake_256(public_key).extract(64)
    # pure ML-DSA, empty context string
    M_prime = 0x00 + 0x00 + message
    μ = shake_256(tr + M_prime).extract(64)
    c = sample_in_ball(c_tilde, τ)
    # computed in the NTT domain
    # l NTTs for z, one NTT for c and k NTTs for t1
    # k final inverse NTTs.
    Az_minus_ct1 = A_hat * z - c * (2^d * t1)

    w_prime = h.use_hint(Az_minus_ct1, 2*γ_2)

    return check_norm_bound(z, γ_1 - β) and c_tilde == shake_256(μ + w_prime).extract(λ/4)
```

### Required checks in ML-DSA verification

* The hint `h` needs to be properly encoded. The malformation of the hint is specified in Algorithm 21 of FIPS-204.
* The element `z` must have a norm satisfying `||z||_∞ < γ_1 - β`. The norm `||.||_∞` is defined page 6 of FIPS-204.
* The final hash output must be equal to the signature bytes `c_tilde`.

### Precompiled contract specification

#### ML-DSA-65 precompiled contract

The precompiled contract VERIFY_MLDSA65 is proposed with the following input and outputs, which are big-endian values:

* **Input data** (5293 bytes)
    * 32 bytes for the message
    * 3309 bytes for ML-DSA-65 signature
    * 1952 bytes for the ML-DSA-65 public key
* **Output data**:
    * If the algorithm process succeeds, it returns 1 in 32 bytes format.
    * If the algorithm process fails, it returns 0 in 32 bytes format.

#### ML-DSA-87 precompiled contract

The precompiled contract VERIFY_MLDSA87 is proposed with the following input and outputs, which are big-endian values:

* **Input data** (7251 bytes)
    * 32 bytes for the message
    * 4627 bytes for ML-DSA-87 signature
    * 2592 bytes for the ML-DSA-87 public key
* **Output data**:
    * If the algorithm process succeeds, it returns 1 in 32 bytes format.
    * If the algorithm process fails, it returns 0 in 32 bytes format.

#### Error Cases

The error cases are the same for the two precompiled contracts:

* Insufficient gas has been provided.
* Invalid input length (not compliant to described input)
* Invalid norm  bound
* Invalid hint check
* Signature verification failure

### Precompiled contract gas usage

The cost of the **VERIFY_MLDSA65** and **VERIFY_MLDSA87** functions is dominated by the expansion of the matrix `A_hat`, the call to the NTTs, and the required hash calls (for `tr`, μ, sampling in the ball and the final check). For a message of 32 bytes, a verification represents:

|**Operation**|**ML-DSA-65**|**ML-DSA-87**|
|-|-|-|
|NTTs (for `z`, `c` and `t1`)|12|16|
|Inverse NTTs|6|8|
|Pointwise products of polynomials|36|64|
|Calls to `Keccak_f` for the expansion of `A_hat`|150|280|
|Calls to `Keccak_f` for `tr`, μ, the challenge and the final check|24|31|
|Time relative to ECRECOVER|3.0 to 4.2|4.9 to 6.6|

The last row was measured with the reference C implementation of ML-DSA against the public key recovery of libsecp256k1 on the same machine. The lower bound is obtained with a build tuned for the host processor, the upper bound with a portable build. Taking linearly the 3000 gas of ECRECOVER, it represents 9000 to 12500 gas for ML-DSA-65 and 15000 to 20000 gas for ML-DSA-87. The costs are set to 17000 gas and 27000 gas, one third above the upper bounds, in order to cover less optimized client implementations. These values are subject to benchmarking on client implementations.

### Compliance with [EIP-7932](./eip-7932.md)

This EIP defines two algorithmic types of EIP-7932, one for each parameter set:

|**Constant**|**ML-DSA-65**|**ML-DSA-87**|
|-|-|-|
|`ALG_TYPE`|`0x12`|`0x13`|
|`SIZE`|5262|7220|
|`SIG_LEN`|3309|4627|
|`PK_LEN`|1952|2592|
|`BASE_GAS`|14000|24000|
|`VERIFY_MLDSA`|`VERIFY_MLDSA65`|`VERIFY_MLDSA87`|

`ALG_TYPE` is the last arc of the NIST object identifier of the parameter set: `id-ml-dsa-65` is 2.16.840.1.101.3.4.3.18 and `id-ml-dsa-87` is 2.16.840.1.101.3.4.3.19. Both values are below `0x7F`, as required by EIP-7932, and the same rule gives distinct values to the other signature algorithms registered by NIST under the same arc.

The public key of ML-DSA cannot be recovered from a signature, so the signature container carries it: the container is `ALG_TYPE || signature || public_key`, and `SIZE = 1 + SIG_LEN + PK_LEN`. `BASE_GAS` is the cost of the precompiled contract minus the 3000 gas of secp256k1. As for secp256k1 in EIP-7932, signing data of a length other than 32 bytes is first hashed with keccak256.

```python
def gas_cost(signing_data: Bytes) -> Uint64:
    if len(signing_data) == 32:
        return Uint64(BASE_GAS)
    # Extra overhead for keccak256 hashing
    minimum_word_size = (len(signing_data) + 31) // 32
    return Uint64(BASE_GAS + 30 + (6 * minimum_word_size))

def validate(signature: Bytes) -> None | Error:
    assert len(signature) == SIZE
    assert signature[0] == ALG_TYPE
    # The hint h is made of the last ω + k bytes of the ML-DSA signature.
    # Its encoding MUST be canonical (Algorithm 21 of FIPS-204).
    h = signature[1 + SIG_LEN - (ω + k) : 1 + SIG_LEN]
    assert hint_bit_unpack(h) is not None

def verify(signature: Bytes, signing_data: Bytes) -> Bytes | Error:
    if len(signing_data) != 32:
        signing_data = keccak256(signing_data)
    mldsa_signature = signature[1 : 1 + SIG_LEN]
    public_key = signature[1 + SIG_LEN : SIZE]
    assert VERIFY_MLDSA(public_key, signing_data, mldsa_signature)
    return public_key

def merge_detached_signature(detached_signature: bytes, public_key: bytes) -> bytes:
    # detached_signature is ALG_TYPE || signature
    assert len(detached_signature) == 1 + SIG_LEN
    assert len(public_key) == PK_LEN
    return detached_signature + public_key
```

The address of the signer is derived by the function `pubkey_to_address` of EIP-7932, which returns `keccak256(ALG_TYPE || public_key)[12:]` for the public keys of ML-DSA.

## Rationale

The ML-DSA scheme was selected as a NIST-standardized post-quantum cryptographic algorithm due to its strong security guarantees and efficiency.

ML-DSA is a signature algorithm build from lattice-based cryptography. Specifically, its hardness relies on the Short Integer Solution (SIS) problem and the Learning With Errors (LWE) problem, which is believed to be hard for both classical and quantum computers.

ML-DSA (based on CRYSTALS-Dilithium) offers a strong balance between security, efficiency, and practicality compared to classical ECC and other post-quantum schemes. Its signature and key sizes remain reasonably small, making it practical for real-world deployments such as Ethereum blockchain. As the main winner of the NIST PQC standardization process, it benefits from a broad community consensus on its security, which is not yet the case for many alternatives. Moreover, its lattice-based structure allows flexible parameter tuning, making it easier to adapt for specialized contexts like zero-knowledge proofs. Schemes like Falcon (FN-DSA, another signature scheme built on top of lattice-based assumptions) have a more rigid parameterization, making zero-knowledge circuits larger, and thus proof computation more expensive.

Given the increasing urgency of transitioning to quantum-resistant cryptographic primitives, this EIP makes them available natively, so that they are ready in the event that research into quantum computers speeds up.

### Security levels

FIPS-204 defines three parameter sets: ML-DSA-44 (NIST security category 2), ML-DSA-65 (category 3) and ML-DSA-87 (category 5). This EIP specifies ML-DSA-65 and ML-DSA-87 only.

Given the era we are going through, the entry tier of the NIST call for proposals (category 1, the strength of AES-128, and the adjacent category 2 of ML-DSA-44) seems too weak to protect on-chain assets:

* The cryptanalysis of structured lattices is moving fast, and AI research models now produce original results. In November 2026, a quantum algorithm for module-lattice problems was published with machine-checked proofs: for a fixed module rank, its cost is quasi-polynomial in the degree of the ring. The result is asymptotic, has not been peer reviewed at the time of writing, and is far from practical against any ML-DSA parameter set, ML-DSA-44 included. Its reviewers expect it to be refined, and the recommendation that followed is to select the highest security level that an application can support.
* ML-DSA keeps the degree of the ring at `n = 256` and reaches the higher categories by raising the module rank: `(k, l) = (4, 4)` for ML-DSA-44, `(6, 5)` for ML-DSA-65 and `(8, 7)` for ML-DSA-87. The cost of the algorithm above still grows exponentially with the rank, which makes ML-DSA-65 and ML-DSA-87 the conservative instantiations of the same design.
* Ethereum keys are long-lived, public keys and signatures stay public forever, and migrating accounts at the scale of the network takes years. A precompile is consensus code: a parameter set enshrined today has to keep a comfortable margin for decades, including against attacks that are not known yet.
* Existing guidance points in the same direction: the German BSI recommends ML-DSA-65 and ML-DSA-87, and the CNSA 2.0 suite of the NSA mandates ML-DSA-87.

The price of the higher levels is moderate once the verification is a precompile. Compared with ML-DSA-44, a signature grows by 889 bytes for ML-DSA-65 and by 2207 bytes for ML-DSA-87, a public key by 640 and 1280 bytes, and a verification takes about 1.6 and 2.6 times longer.

Leaving ML-DSA-44 out of this EIP does not prevent its use on chain: optimized verifiers of ML-DSA-44 written in Yul already exist for the applications that need it. ML-DSA-65 and ML-DSA-87 are offered by commercial secure enclaves and key management services (Apple Secure Enclave, Google Cloud KMS, AWS KMS, etc.), some of which do not offer ML-DSA-44, and wallets that keep their keys there benefit directly from precompiles for these two parameter sets.

### Standard interface

The precompiled contracts expose ML-DSA as it is standardized: public key and signature in the encodings of FIPS-204, SHAKE128 and SHAKE256 as hash functions.

Inside a precompile, SHAKE256 runs as native code and costs the same as any other construction based on Keccak. A variant replacing the hash function would save no gas, and it would break the compatibility with standard signers (hardware wallets, HSMs, validated libraries).

The public key is not expanded either. A verifier written in EVM bytecode needs the matrix `A_hat` to be precomputed, which brings the public key to 38kB for ML-DSA-65 and 68kB for ML-DSA-87, and this material has to be carried to each verification. A precompile expands the matrix for a cost in the order of 10000 to 20000 gas, far below the cost of carrying it (about 0.5M and 0.9M gas when it travels in calldata). With the standard encoding, the keys produced by any FIPS-204 implementation are used as they are, and the input of the precompiled contracts stays below 8kB.

## Backwards Compatibility

No backward compatibility issues found.

## Test Cases

A set of test vectors for verifying implementations is located in separate files (see explanations in [this file](../assets/eip-8051/README.md)):

* The files [`mldsa65_32.rsp`](../assets/eip-8051/mldsa65_32.rsp) and [`mldsa87_32.rsp`](../assets/eip-8051/mldsa87_32.rsp) contain 100 vectors each with 32-byte messages, the input format of `VERIFY_MLDSA65` and `VERIFY_MLDSA87`.
* The files [`mldsa65_nist.rsp`](../assets/eip-8051/mldsa65_nist.rsp) and [`mldsa87_nist.rsp`](../assets/eip-8051/mldsa87_nist.rsp) contain the NIST KAT files for ML-DSA-65 (security category 3) and ML-DSA-87 (security category 5), with messages of 33 to 3300 bytes. They test the FIPS-204 verification itself, with the same key pairs as the files with 32-byte messages.

## Reference Implementation

The reference implementation is the NIST reference code for ML-DSA-65 and ML-DSA-87. Solidity verifiers are provided by ZKNOX for the two parameter sets.

## Security Considerations

### Malleability

ML-DSA signing is randomized by default (hedged variant of FIPS-204), so the holder of a private key can produce many valid signatures for the same message. Applications MUST NOT use the bytes of a signature as a unique identifier.

ML-DSA is designed to be strongly unforgeable: without the private key, deriving a second valid signature from a known one is as hard as forging a signature. This relies on canonical encodings. Each value of `z` and of `t1` has a single encoding, and the hint `h` is rejected when its encoding is not canonical (Algorithm 21 of FIPS-204), which both the precompiled contracts and `validate` check.

### Key generation and derivation

Key generation and key derivation are out of the scope of this EIP. The precompiled contracts accept any public key in the encoding of FIPS-204, whether it comes from a hardware wallet, an HSM or a software library. The derivation of ML-DSA keys from a recovery phrase is a wallet convention that does not affect consensus, and is left to a separate ERC.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
