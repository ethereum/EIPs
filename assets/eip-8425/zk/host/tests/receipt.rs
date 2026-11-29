// SPDX-License-Identifier: CC0-1.0

use std::{fs, path::Path};

use eip8425::{journal, verify, PROOF_BYTES, REQUEST_BYTES};

fn bip32_request() -> [u8; REQUEST_BYTES] {
    let mut request = [0; REQUEST_BYTES];
    hex::decode_to_slice(
        concat!(
            "0000000000000000000000000000000000000000000000000000000000000001", // chain ID
            "29379f45f515c494483298225d1b347f73d1babf",                         // account
            "0000000000000000",                                                 // nonce
            "1111111111111111111111111111111111111111",                         // source
            "bc36789e7a1e281436464229828f817d6612f7b477d66591ff96a9e064bcc98a", // code hash
            "a34052ff5d058c8e2a6bb8f638641423bdbff31fb29b2877f9d544abe75ce5b4", // tag
        ),
        &mut request,
    )
    .unwrap();
    request
}

#[test]
fn public_seed_journal() {
    let output = journal(&bip32_request());
    assert_eq!(
        hex::encode(&output[..20]),
        "29379f45f515c494483298225d1b347f73d1babf"
    );
    assert_eq!(
        hex::encode(&output[20..52]),
        "a34052ff5d058c8e2a6bb8f638641423bdbff31fb29b2877f9d544abe75ce5b4"
    );
    assert_eq!(
        hex::encode(&output[52..]),
        "f16c3a4aca62304b9e922848a695fbbb4433020c161d5d7e18ce966da916c9ad"
    );
}

#[test]
fn rejects_malformed_lengths() {
    let request = bip32_request();
    for len in [0, PROOF_BYTES - 4, PROOF_BYTES - 1, PROOF_BYTES + 4] {
        assert_eq!(
            verify(&request, &vec![0; len]).unwrap_err().to_string(),
            "invalid seal length"
        );
    }
}

#[test]
#[ignore = "run python3 generate_vector.py in assets/eip-8425 first"]
fn generated_bip32_proof() {
    // Cargo runs integration tests from the host crate's directory.
    let vectors = Path::new("../vectors");
    let request = bip32_request();
    assert_eq!(
        fs::read(vectors.join("bip32-vector-1-request.bin")).unwrap(),
        request
    );
    let proof = fs::read(vectors.join("bip32-vector-1-proof.bin")).unwrap();
    verify(&request, &proof).unwrap();

    for offset in [0, 32, 52, 60, 80, 112] {
        let mut changed = request;
        changed[offset] ^= 1;
        assert!(
            verify(&changed, &proof).is_err(),
            "accepted a change at byte {offset}"
        );
    }
    for offset in [0, 64, 128, 256, proof.len() - 4] {
        let mut corrupted = proof.clone();
        corrupted[offset] ^= 1;
        assert!(
            verify(&request, &corrupted).is_err(),
            "accepted corruption at byte {offset}"
        );
    }
    let mut noncanonical = proof;
    noncanonical[..4].copy_from_slice(&u32::MAX.to_le_bytes());
    assert!(verify(&request, &noncanonical).is_err());
}
