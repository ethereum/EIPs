# KAT vectors

We provide four files containing Known Answer Test vectors:

- [mldsa65_32.rsp](mldsa65_32.rsp) containing test vectors for ML-DSA-65 with 32-byte messages,
- [mldsa87_32.rsp](mldsa87_32.rsp) containing test vectors for ML-DSA-87 with 32-byte messages,
- [mldsa65_nist.rsp](mldsa65_nist.rsp) containing the NIST KAT file for ML-DSA-65 (security category 3),
- [mldsa87_nist.rsp](mldsa87_nist.rsp) containing the NIST KAT file for ML-DSA-87 (security category 5).

## Format

All files use the format of the NIST KAT files. Each entry gives the public key `pk` and the signed message `sm`, the concatenation of the signature and of the message, in the encodings of FIPS-204. Signatures are computed in pure ML-DSA mode with an empty context string.

## NIST KAT files

The files `mldsa65_nist.rsp` and `mldsa87_nist.rsp` are produced by `PQCgenKAT_sign` of the NIST reference implementation of ML-DSA (pq-crystals). The message of entry `i` has `33 * (i + 1)` bytes, as set by the NIST generator, so these files test the FIPS-204 verification but cannot be given to the precompiled contracts as they are.

## Vectors with 32-byte messages

The files `mldsa65_32.rsp` and `mldsa87_32.rsp` follow the input format of the precompiled contracts. Entry `i` is derived from entry `i` of the NIST KAT file of the same parameter set:

- the random generator of the NIST KAT is seeded with the same `seed`, so `pk` and `sk` are the same as in the NIST KAT file,
- the message is the first 32 bytes of the NIST message,
- the signature is computed by the same reference implementation, its randomness being drawn from the same random generator.

The input of `VERIFY_MLDSA65` (5293 bytes) or `VERIFY_MLDSA87` (7251 bytes) is `msg || signature || pk`, where `signature` is the first 3309 bytes (ML-DSA-65) or 4627 bytes (ML-DSA-87) of `sm`. The expected output is 1 for every entry.
