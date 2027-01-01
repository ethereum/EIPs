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
            "fabd9305bdae1e144212c0d0458b86fc0389448875915d91895bcac0f9f9eccb", // tag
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
        "fabd9305bdae1e144212c0d0458b86fc0389448875915d91895bcac0f9f9eccb"
    );
    assert_eq!(
        hex::encode(&output[52..]),
        "5f58a999babc119aeaac653576c2a3293e90ea3f8c986cacf3277561aebf708d"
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
#[ignore = "run python3 generate_vector.py from the recovery assets directory"]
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

    for offset in [0, 32, 52, 60, 80] {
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
