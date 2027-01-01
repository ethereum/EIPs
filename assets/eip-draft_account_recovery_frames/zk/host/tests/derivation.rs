// SPDX-License-Identifier: CC0-1.0

use risc0_zkvm::{Executor, ExecutorEnv, ExitCode, ExternalProver};
use std::{env, fs};

#[test]
#[ignore = "requires the pinned guest ELF and r0vm"]
fn bip32_guest_paths() {
    let elf = fs::read("../guest/elfs/eip8425-seed.elf").unwrap();
    let server = env::var_os("RISC0_SERVER_PATH").unwrap_or_else(|| "r0vm".into());
    let executor = ExternalProver::new("local-r0vm", server);
    // Eleven "abandon" words followed by "about", with an empty BIP-39 passphrase.
    let mnemonic_seed = hex::decode(concat!(
        "5eb00bbddcf069084889a8ab9155568165f5c453ccb85e70811aaed6f6da5fc1",
        "9a5ac40b389cd370d086206dec8aa6c43daea6690f20ad3d8d48b2d2ce9e38e4",
    ))
    .unwrap();
    let vector1: Vec<u8> = (0..16).collect();
    let mut seed_with_trailing_zero = vector1.clone();
    seed_with_trailing_zero.push(0);
    let vector4 =
        hex::decode("3ddd5602285899a946114506157c7997e5444528f3003f6134712147db19b678").unwrap();
    const HARDENED: u32 = 1 << 31;
    let cases: &[(&[u8], &[u32], &str)] = &[
        // Standard Ethereum path m/44'/60'/0'/0/0.
        (
            &mnemonic_seed,
            &[44 | HARDENED, 60 | HARDENED, HARDENED, 0, 0],
            "9858effd232b4033e47d90003d41ec34ecaeda94",
        ),
        (
            &mnemonic_seed,
            &[44 | HARDENED, 60 | HARDENED, HARDENED, 0],
            "b8fd42000d00202dcbcf5e18d6640d656345fd6a",
        ),
        (
            &mnemonic_seed,
            &[44 | HARDENED, 60 | HARDENED, HARDENED],
            "2043858da83bcd92ae342c1baad4d5f5b5c328b3",
        ),
        (&vector1, &[], "056db290f8ba3250ca64a45d16284d04bc6f5fbf"),
        (
            &seed_with_trailing_zero,
            &[HARDENED, 1],
            "73557c732a765a305b611c2e8664a17e9f12617f",
        ),
        (
            &vector1,
            &[HARDENED, 1],
            "29379f45f515c494483298225d1b347f73d1babf",
        ),
        (
            &vector1,
            &[HARDENED, 1, 2 | HARDENED, 2, 1_000_000_000],
            "73659c60270d326c06ac204f1a9c63f889a3d14b",
        ),
        (
            &vector1,
            &[HARDENED - 1, u32::MAX],
            "7048f90fd5aebb2f7ac0f6a2f09eff7650758c42",
        ),
        (
            &vector4,
            &[HARDENED, 1 | HARDENED],
            "54aa448b70a7d6b5641fb694c1ede6a56669d1cf",
        ),
        (
            &vector1,
            &[0; 255],
            "2cdd9eb9b62357e5c1eea29031abf5600b3ec76e",
        ),
    ];
    for &(seed, path, address) in cases {
        let mut input = vec![seed.len() as u8, path.len() as u8];
        input.extend_from_slice(seed);
        for child in path {
            input.extend_from_slice(&child.to_be_bytes());
        }
        input.extend([0; 60]); // chain ID, nonce and delegate address
        let env = ExecutorEnv::builder().write_slice(&input).build().unwrap();
        let session = executor.execute(env, &elf).unwrap();
        assert_eq!(session.exit_code, ExitCode::Halted(0));
        assert_eq!(session.journal.bytes.len(), 84);
        assert_eq!(hex::encode(&session.journal.bytes[..20]), address);
    }
}

#[test]
#[ignore = "requires the pinned guest ELF and r0vm"]
fn presale_guest_journal() {
    let elf = fs::read("../guest/elfs/eip8425-seed.elf").unwrap();
    let server = env::var_os("RISC0_SERVER_PATH").unwrap_or_else(|| "r0vm".into());
    let executor = ExternalProver::new("local-r0vm", server);
    let seed: Vec<u8> = (0..16).collect::<Vec<_>>().repeat(37);
    let mut input = vec![0, 0x02, 0x50]; // Presale marker and 592-byte length.
    input.extend_from_slice(&seed);
    input.extend([0; 31]);
    input.push(1); // Chain ID
    input.extend([0; 8]); // Nonce
    input.extend([0x11; 20]); // Delegate address
    let env = ExecutorEnv::builder().write_slice(&input).build().unwrap();
    let session = executor.execute(env, &elf).unwrap();
    assert_eq!(session.exit_code, ExitCode::Halted(0));
    assert_eq!(
        hex::encode(session.journal.bytes),
        concat!(
            "cfdf961591ae453c8f58ee6489bbc6b5f9bb5d48",
            "908c775af24d1e9b28fb71c824347ca78bd385b57b9e51ceea78b8106d295264",
            "e0914bd11abd6b8c0b44ae63b778e5a5443bffcfc09b9fb3dc9e2f4de8623349",
        ),
    );
}
