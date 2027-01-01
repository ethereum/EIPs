# SPDX-License-Identifier: CC0-1.0
"""Prepare private input for the local EIP-8425 prover."""
import argparse
import getpass
import hashlib
import re
import sys
import unicodedata
import warnings

MAX_PRESALE_SEED_BYTES = 1024


def hex_bytes(value, size):
    digits = value[2:] if value.startswith("0x") else value
    if len(digits) != 2 * size:
        raise ValueError(f"expected {size} bytes of hexadecimal")
    raw = bytes.fromhex(digits)
    if len(raw) != size:
        raise ValueError("embedded whitespace in hexadecimal input")
    return raw


def mnemonic_seed(mnemonic, passphrase):
    words = unicodedata.normalize("NFKD", mnemonic).encode("utf-8")
    salt = b"mnemonic" + unicodedata.normalize("NFKD", passphrase).encode("utf-8")
    return hashlib.pbkdf2_hmac("sha512", words, salt, 2048, dklen=64)


def parse_path(path):
    root, *steps = path.split("/")
    if root != "m" or len(steps) > 255:
        raise ValueError("expected a path from m with at most 255 child indices")
    children = []
    for step in steps:
        match = re.fullmatch(r"([0-9]{1,10})(['hH]?)", step)
        if not match or int(match[1]) >= 2**31:
            raise ValueError("expected a child index below 2^31, optionally hardened")
        child = int(match[1])
        children.append(child + (2**31 if match[2] else 0))
    return children


def encode_context(chain_id, nonce, source):
    if not (0 <= chain_id < 2**256 and 0 <= nonce < 2**64):
        raise ValueError("chain ID or nonce out of range")
    if len(source) != 20:
        raise ValueError("expected a 20-byte source address")
    return chain_id.to_bytes(32, "big") + nonce.to_bytes(8, "big") + source


def encode_seed_witness(seed, path, chain_id, nonce, source):
    if not 16 <= len(seed) <= 64:
        raise ValueError("expected a 16- to 64-byte BIP-32 seed")
    children = parse_path(path)
    indices = b"".join(child.to_bytes(4, "big") for child in children)
    context = encode_context(chain_id, nonce, source)
    return bytes((len(seed), len(children))) + seed + indices + context


def encode_presale_witness(seed, chain_id, nonce, source):
    if not 1 <= len(seed) <= MAX_PRESALE_SEED_BYTES:
        raise ValueError(f"expected a 1- to {MAX_PRESALE_SEED_BYTES}-byte presale seed")
    return b"\x00" + len(seed).to_bytes(2, "big") + seed + encode_context(chain_id, nonce, source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chain-id", type=int, required=True)
    parser.add_argument("--nonce", type=int, required=True)
    parser.add_argument("--source", required=True, help="deployed wallet delegate address, hex")
    derivation = parser.add_mutually_exclusive_group(required=True)
    derivation.add_argument("--path", help="wallet's full BIP-32 path, e.g. m/0'/1")
    derivation.add_argument("--presale", action="store_true", help="read the plaintext presale seed from stdin")
    parser.add_argument("--raw-seed", action="store_true", help="prompt for the original BIP-32 seed in hex")
    args = parser.parse_args()
    if args.presale and args.raw_seed:
        parser.error("--raw-seed requires --path")
    if sys.stdout.isatty():
        parser.error("pipe the private witness directly to the local prover")
    if args.presale and sys.stdin.isatty():
        parser.error("supply the plaintext presale seed bytes on stdin")
    try:
        source = hex_bytes(args.source, 20)
        if args.presale:
            seed = sys.stdin.buffer.read(MAX_PRESALE_SEED_BYTES + 1)
            witness = encode_presale_witness(seed, args.chain_id, args.nonce, source)
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                if args.raw_seed:
                    seed = bytes.fromhex(getpass.getpass("BIP-32 seed (hex): ").removeprefix("0x"))
                else:
                    mnemonic = getpass.getpass("BIP-39 mnemonic: ")
                    passphrase = getpass.getpass("BIP-39 passphrase (empty if unused): ")
                    seed = mnemonic_seed(mnemonic, passphrase)
            witness = encode_seed_witness(seed, args.path, args.chain_id, args.nonce, source)
    except getpass.GetPassWarning:
        parser.error("a terminal with hidden input is required to enter the seed or mnemonic")
    except ValueError as err:
        parser.error(str(err))
    sys.stdout.buffer.write(witness)


if __name__ == "__main__":
    main()
