// SPDX-License-Identifier: CC0-1.0
#![no_main]

mod witness;

use hmac::{Hmac, Mac};
use k256::elliptic_curve::{sec1::ToEncodedPoint, PrimeField};
use k256::{Scalar, SecretKey};
use risc0_zkvm::guest::env;
use sha2::{Sha256, Sha512};
use sha3::{Digest, Keccak256};
use std::io::Read;

risc0_zkvm::guest::entry!(main);

fn extended_key(key: &[u8], data: &[u8]) -> (Scalar, [u8; 32]) {
    let mut mac = Hmac::<Sha512>::new_from_slice(key).unwrap();
    mac.update(data);
    let output = mac.finalize().into_bytes();
    // BIP-32 rejects IL >= n. A zero IL is permitted for a child tweak.
    let il: [u8; 32] = output[..32].try_into().unwrap();
    let scalar = Option::<Scalar>::from(Scalar::from_repr(il.into())).unwrap();
    (scalar, output[32..].try_into().unwrap())
}

fn derive_bip32_scalar(seed: &[u8], path: &[[u8; 4]]) -> Scalar {
    let (mut scalar, mut chain_code) = extended_key(b"Bitcoin seed", seed);
    assert!(!bool::from(scalar.is_zero()));
    for child in path {
        let mut input = [0u8; 37];
        if u32::from_be_bytes(*child) >= 1 << 31 {
            input[1..33].copy_from_slice(&scalar.to_bytes());
        } else {
            let secret = SecretKey::from_bytes(&scalar.to_bytes()).unwrap();
            input[..33].copy_from_slice(secret.public_key().to_encoded_point(true).as_bytes());
        }
        input[33..].copy_from_slice(child);
        let (tweak, next_chain_code) = extended_key(&chain_code, &input);
        scalar += tweak;
        assert!(!bool::from(scalar.is_zero()));
        chain_code = next_chain_code;
    }
    scalar
}

fn derive_account(seed: &[u8], path: Option<&[[u8; 4]]>) -> [u8; 20] {
    let key = match path {
        Some(path) => derive_bip32_scalar(seed, path).to_bytes(),
        None => Keccak256::digest(seed),
    };
    let secret = SecretKey::from_bytes(&key).unwrap();
    let point = secret.public_key().to_encoded_point(false);
    Keccak256::digest(&point.as_bytes()[1..])[12..]
        .try_into()
        .unwrap()
}

fn main() {
    let mut input = Vec::new();
    env::stdin()
        .take((witness::MAX_BYTES + 1) as u64)
        .read_to_end(&mut input)
        .unwrap();
    let (seed, path, context) = witness::decode(&input).expect("invalid recovery witness");
    let addr = derive_account(seed, path);

    let mut intent = Vec::with_capacity(99);
    intent.extend_from_slice(b"EIP-8425/recover/v1");
    intent.extend_from_slice(&context[..32]); // chain ID
    intent.extend_from_slice(&addr);
    intent.extend_from_slice(&context[32..]); // nonce and delegate address

    let mut mac = Hmac::<Sha256>::new_from_slice(seed).unwrap();
    mac.update(&intent);
    let tag = mac.finalize().into_bytes();
    let digest = Keccak256::new()
        .chain_update(&intent)
        .chain_update(tag)
        .finalize();
    env::commit_slice(&addr);
    env::commit_slice(&tag);
    env::commit_slice(&digest);
}
