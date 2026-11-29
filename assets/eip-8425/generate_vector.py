# SPDX-License-Identifier: CC0-1.0
"""Generate the EIP-8425 request and proof for BIP-32 test vector 1 at m/0'/1."""

import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from witness import encode_seed_witness


def vector_witness():
    return encode_seed_witness(
        seed=bytes(range(16)), path="m/0'/1", chain_id=1, nonce=0,
        source=bytes.fromhex("11" * 20),
        code_hash=bytes.fromhex("bc36789e7a1e281436464229828f817d6612f7b477d66591ff96a9e064bcc98a"),
    )


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    zk = Path(__file__).resolve().parent / "zk"
    prover = zk / "host/target/release/eip8425"
    elf = zk / "guest/elfs/eip8425-seed.elf"
    vectors = zk / "vectors"
    vectors.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=vectors) as tmp:
        request = Path(tmp) / "request.bin"
        proof = Path(tmp) / "proof.bin"
        subprocess.run([prover, "prove", elf, request, proof], input=vector_witness(), check=True)
        # The prover verifies both outputs before publishing this test pair.
        request.replace(vectors / "bip32-vector-1-request.bin")
        proof.replace(vectors / "bip32-vector-1-proof.bin")


if __name__ == "__main__":
    main()
