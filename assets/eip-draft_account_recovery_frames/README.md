# Account Recovery Frames

Run these commands from this directory. The [guest](zk/guest/src/main.rs) derives the account and binds the request to its seed. The [state model](recovery.py) checks the delegate's eligibility and reconstructs the public request from the chain ID, target and frame header. If the [verifier](zk/host/src/lib.rs) accepts the proof, the model sets the recovered account's code to `0xef0101 || source`, where `source` is the authorized delegate address.

## Build and run fast tests

On a clean checkout these tests check witness encoding, the public journal, recursion parameters, seal length and recovery state transitions. To exercise the guest and full STARK verifier, run the [proof tests](#full-proof-tests).

```sh
cargo +1.96.0 build --release --locked --manifest-path zk/host/Cargo.toml
prover=zk/host/target/release/eip8425
cargo +1.96.0 test --release --locked --manifest-path zk/host/Cargo.toml
python3 -m pip install 'eth-hash[pycryptodome]'
python3 -m unittest discover -p 'test_recovery.py' -v
```

## Build the guest

The shared witness decoder uses `slice::as_chunks`, stabilized in [Rust 1.88](https://blog.rust-lang.org/2025/06/26/Rust-1.88.0/#stabilized-apis). The locked host and guest dependencies require at least Rust 1.90 through [ruint 1.21.1](https://github.com/alloy-rs/ruint/blob/v1.21.1/Cargo.toml#L31). The host tests and benchmarks use Rust 1.96.0.

To reproduce the guest ELF, use the [pinned builder](zk/guest/Dockerfile) on native or emulated Linux/amd64. It uses the RISC Zero Rust toolchain `r0.1.97.0` and `cargo-risczero` 3.2.0. Check the ELF against the [expected image ID](zk/image-id.hex).

```sh
docker buildx build --platform linux/amd64 \
  --output type=local,dest=zk/guest/elfs zk/guest
elf=zk/guest/elfs/eip8425-seed.elf
test "$("$prover" image-id "$elf")" = "$(cat zk/image-id.hex)"
```

ELF SHA-256 is `15dcc05d81020feaa9c8caf3fcf46c6ab10f1a324bed690552981cd9cf23fecb`. The [outer control ID list](zk/allowed-control-ids.hex) reproduces the [pinned recursion set](https://github.com/risc0/risc0/blob/31f6d18c3aac6032f2d1730f9886af3c2724ad6d/risc0/circuit/recursion/src/control_id.rs#L23-L51). The EIP specifies the [claim encoding](../../EIPS/eip-draft_account_recovery_frames.md#proof-system). RISC Zero documents the [FRI parameters](https://github.com/risc0/risc0/blob/v3.2.0/risc0/zkp/src/lib.rs) and [security assumptions](https://dev.risczero.com/api/3.0/security-model).

## Full proof tests

Install `r0vm` with `rzup install r0vm 3.2.0` and put it on `PATH` or set `RISC0_SERVER_PATH` to its executable. The generator uses the 16-byte seed and path `m/0'/1` from BIP-32 test vector 1 to produce the 112-byte request and 222,668-byte proof for the [public test case](../../EIPS/eip-draft_account_recovery_frames.md#test-cases).

```sh
python3 generate_vector.py &&
"$prover" verify zk/vectors/bip32-vector-1-request.bin zk/vectors/bip32-vector-1-proof.bin &&
cargo +1.96.0 test --release --locked --manifest-path zk/host/Cargo.toml -- --include-ignored &&
python3 -m unittest discover -p 'test_recovery.py' -v
```

The verifier needs only the request and proof. It exits 0 on success, 2 for invalid input and 1 for a local error. Valid proof bytes may differ between runs for the same request.

For another account, pipe the output of `witness.py` to `"$prover" prove "$elf" REQUEST_OUT PROOF_OUT`. For BIP-32, supply the wallet's actual full path with `--path`, for example `--path "m/0'/1"`. Use `--path m` for the master key. The helper prompts privately for the BIP-39 mnemonic and passphrase. Use `--raw-seed` to enter the original BIP-32 seed in hex at the hidden prompt.

For a presale wallet, pass `--presale` and supply the exact plaintext seed bytes on standard input. Use the same bytes that the [presale wallet importer](https://github.com/ethereum/go-ethereum/blob/b9f3a3d964ed3d31e710ec7dd66da9181477ecb2/accounts/keystore/presale.go#L88) passes to Keccak-256. The seed and any derivation path are private prover inputs. Share only the public request and proof.

The EIP reports [prover measurements](../../EIPS/eip-draft_account_recovery_frames.md#prover-measurements) for the test vector and a depth-255 path, and [verification timings](../../EIPS/eip-draft_account_recovery_frames.md#rationale) for the test proof.

## Assemble the recovery frame

The example below uses the locally generated BIP-32 test vector 1. The public request encodes `be32(chain_id) || target || be8(nonce) || source || tag`. The sponsor checks the chain ID and target, approves payment in an earlier frame and inserts the decoded recovery frame last in the EIP-8141 transaction.

```sh
python3 -m pip install 'rlp==4.1.0'
python3 - <<'PY'
from pathlib import Path
import rlp

request = Path("zk/vectors/bip32-vector-1-request.bin").read_bytes()
proof = Path("zk/vectors/bip32-vector-1-proof.bin").read_bytes()
assert len(request) == 112 and int.from_bytes(request[:32], "big") == 1
target = request[32:52]
assert target.hex() == "29379f45f515c494483298225d1b347f73d1babf"
state_gas = (120 + 23) * 1_530  # New account and its first delegation at the draft's state-byte price.
frame = [8, 0, target, [2_100_000, state_gas], 0, request[52:] + proof]
Path("recover-frame.rlp").write_bytes(rlp.encode(frame))
PY
```
