"""Run with python3 -m unittest discover -p 'test_recovery.py' from this directory.

Set EIP8425_VERIFIER to the compiled eip8425 executable for the proof fixture.
"""

import hmac
import os
import struct
import subprocess
import sys
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, patch

from eth_hash.auto import keccak

from generate_vector import vector_witness
from witness import encode_presale_witness, encode_seed_witness, mnemonic_seed, parse_path

from recovery import (
    Account, Context, ExceptionalHalt, FrameGas, InvalidRecoveryFrame, OutOfGas,
    PROOF_BYTES, RecoveryRevert, SEED_PROOF_GAS, recover,
)


ACCOUNT = bytes.fromhex("29379f45f515c494483298225d1b347f73d1babf")
SOURCE = b"\x11" * 20
SPONSOR = b"\x22" * 20
DELEGATION = b"\xef\x01\x00" + b"\x33" * 20
RECOVERED_DELEGATION = b"\xef\x01\x01" + SOURCE
CODE = b"\x00"  # The test delegate's runtime is one STOP byte.
TAG = bytes.fromhex("7a8d78fa6bacc0e746028e969e995c83b8f6f59a6765a97608e24bf80808a1f4")
NONCE = bytes(8)
FRAME_HEADER = NONCE + SOURCE + TAG
UNVERIFIED_FRAME = FRAME_HEADER + bytes(PROOF_BYTES)
CONTEXT = Context(chain_id=1, recovery_active=True, payer=SPONSOR)
SOURCE_ACCOUNT = Account(nonce=1, code=CODE, storage={1: 100})
WITNESS_CONTEXT = CONTEXT.chain_id.to_bytes(32, "big") + NONCE + SOURCE
REQUEST = CONTEXT.chain_id.to_bytes(32, "big") + ACCOUNT + FRAME_HEADER
CLAIM_DIGEST = bytes.fromhex("1554859e3a982cfa7e683ce518bcbc6b3caba0b6c92c97661df9a9d3ba78cdf6")
ZK_DIR = Path(__file__).resolve().parent / "zk"


def frame_gas():
    # Values supplied by the fork and frame for these tests.
    return FrameGas(execution=3_000_000, state=218_790, warm_access=100,
                    cold_access=3000, account_write=9000, create_account_state=183_600,
                    create_delegation_state=35_190)


def unexpected_verification(request, proof):
    raise AssertionError("the recovery eligibility check should fail before verification")


class WalletInputTests(unittest.TestCase):
    def test_bip32_request_vector(self):
        seed = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        path = bytes.fromhex("80000000 00000001")
        self.assertEqual(vector_witness(), bytes([16, 2]) + seed + path + WITNESS_CONTEXT)
        intent = b"EIP-8425/recover/v1" + REQUEST[:-len(TAG)]
        tag = hmac.digest(seed, intent, "sha256")
        self.assertEqual(tag, TAG)
        self.assertEqual(keccak(intent + tag).hex(),
                         "1ae6dba4f2a351f05a7145a3138abd1f3f1f307b49bd6ddf7cc8fc957a0e61c7")

    def test_bip39_passphrase(self):
        words = " ".join(["abandon"] * 11 + ["about"])
        self.assertEqual(mnemonic_seed(words, "").hex(),
                         "5eb00bbddcf069084889a8ab9155568165f5c453ccb85e70811aaed6f6da5fc1"
                         "9a5ac40b389cd370d086206dec8aa6c43daea6690f20ad3d8d48b2d2ce9e38e4")
        self.assertEqual(mnemonic_seed(words, "TREZOR").hex(),
                         "c55257c360c07c72029aebc1b53c05ed0362ada38ead3e3e9efa3708e5349553"
                         "1f09a6987599d18264c1e1c92f2cf141630c7a3c4ab7c81b2f001698e7463b04")

    def test_witness_cli_requires_derivation(self):
        result = subprocess.run(
            [sys.executable, ZK_DIR.parent / "witness.py", "--chain-id", "1", "--nonce", "0",
             "--source", SOURCE.hex()],
            stdin=subprocess.DEVNULL, capture_output=True, start_new_session=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--path --presale is required", result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_bip32_seed_and_path_encoding(self):
        seed = bytes(range(16))

        def encode(seed, path):
            return encode_seed_witness(seed, path, 1, 0, SOURCE)

        self.assertEqual(encode(seed, "m"), bytes([16, 0]) + seed + WITNESS_CONTEXT)
        self.assertEqual(encode(seed, "m/0'/1"),
                         bytes([16, 2]) + seed + bytes.fromhex("80000000 00000001") + WITNESS_CONTEXT)
        self.assertEqual(parse_path("m/2147483647/2147483647'"), [2**31 - 1, 2**32 - 1])
        self.assertEqual(encode(bytes(64), "m" + "/0" * 255),
                         bytes([64, 255]) + bytes(64 + 4 * 255) + WITNESS_CONTEXT)
        for length in (15, 65):
            with self.subTest(length=length), self.assertRaises(ValueError):
                encode(bytes(length), "m")
        for path in ("", "0/1", "m/", "m//1", "m/-1", "m/2147483648", "m/0''", "m" + "/0" * 256):
            with self.subTest(path=path), self.assertRaises(ValueError):
                encode(seed, path)

    def test_presale_seed_encoding(self):
        for length in (1, 592, 1024):
            seed = b"\xab" * length
            self.assertEqual(
                encode_presale_witness(seed, 1, 0, SOURCE),
                b"\x00" + length.to_bytes(2, "big") + seed + WITNESS_CONTEXT,
            )
        for length in (0, 1025):
            with self.subTest(length=length), self.assertRaises(ValueError):
                encode_presale_witness(bytes(length), 1, 0, SOURCE)

    def test_presale_cli_reads_plaintext_bytes(self):
        seed = bytes(range(16)) * 37
        result = subprocess.run(
            [sys.executable, ZK_DIR.parent / "witness.py", "--chain-id", "1", "--nonce", "0",
             "--source", SOURCE.hex(), "--presale"],
            input=seed, capture_output=True, check=True,
        )
        self.assertEqual(result.stdout, b"\x00\x02\x50" + seed + WITNESS_CONTEXT)

    def test_receipt_claim_vector(self):
        def tagged(label, children, words=()):
            data = sha256(label.encode("ascii")).digest() + b"".join(children)
            data += b"".join(struct.pack("<I", word) for word in words)
            return sha256(data + struct.pack("<H", len(children))).digest()

        image_id = bytes.fromhex((ZK_DIR / "image-id.hex").read_text().strip())
        zero = bytes(32)
        post = tagged("risc0.SystemState", [zero], [0])
        journal = ACCOUNT + TAG + keccak(b"EIP-8425/recover/v1" + REQUEST)
        output = tagged("risc0.Output", [sha256(journal).digest(), zero])
        claim = tagged("risc0.ReceiptClaim", [zero, image_id, post, output], [0, 0])
        self.assertEqual(claim, CLAIM_DIGEST)


class EligibilityTests(unittest.TestCase):
    def test_invalid_envelope(self):
        for active, target, data in (
            (False, ACCOUNT, UNVERIFIED_FRAME),
            (True, None, UNVERIFIED_FRAME),
            (True, ACCOUNT[1:], UNVERIFIED_FRAME),
            (True, ACCOUNT, FRAME_HEADER[:-1]),
            (True, ACCOUNT, FRAME_HEADER),
            (True, ACCOUNT, UNVERIFIED_FRAME[:-1]),
            (True, ACCOUNT, UNVERIFIED_FRAME + b"x"),
            (True, ACCOUNT, NONCE + SOURCE + keccak(CODE) + TAG + bytes(PROOF_BYTES)),  # Old 92-byte header.
        ):
            with self.subTest(active=active, length=len(data), target=target):
                state = {SOURCE: SOURCE_ACCOUNT}
                gas = frame_gas()
                with self.assertRaises(InvalidRecoveryFrame):
                    recover(state, replace(CONTEXT, recovery_active=active), target,
                            data, gas, unexpected_verification)
                self.assertEqual(state, {SOURCE: SOURCE_ACCOUNT})
                self.assertEqual(gas.execution, 3_000_000)

    def test_invalid_frame_placement_flags_and_value(self):
        for frame in ({"is_last": False}, {"previous_frame_flags": 4},
                      {"flags": 1}, {"flags": 4}, {"value": 1}):
            with self.subTest(frame=frame):
                state = {SOURCE: SOURCE_ACCOUNT}
                gas = frame_gas()
                with self.assertRaises(InvalidRecoveryFrame):
                    recover(state, CONTEXT, ACCOUNT, UNVERIFIED_FRAME, gas,
                            unexpected_verification, **frame)
                self.assertEqual(state, {SOURCE: SOURCE_ACCOUNT})
                self.assertEqual(gas, frame_gas())

    def test_ineligible_targets_and_sources(self):
        for reason, context, account, source in (
            ("already migrated", CONTEXT, Account(code=CODE), SOURCE_ACCOUNT),
            ("ECDSA-disabled target", CONTEXT, Account(code=RECOVERED_DELEGATION), SOURCE_ACCOUNT),
            ("malformed delegation", CONTEXT, Account(code=DELEGATION + b"x"), SOURCE_ACCOUNT),
            ("nonce changed", CONTEXT, Account(nonce=1), SOURCE_ACCOUNT),
            ("no payer", replace(CONTEXT, payer=None), Account(), SOURCE_ACCOUNT),
            ("reserved", replace(CONTEXT, reserved_targets=frozenset([ACCOUNT])), Account(), SOURCE_ACCOUNT),
            ("precompile target", replace(CONTEXT, precompiles=frozenset([ACCOUNT])), Account(), SOURCE_ACCOUNT),
            ("created target", replace(CONTEXT, created_in_transaction=frozenset([ACCOUNT])), Account(), SOURCE_ACCOUNT),
            ("created source", replace(CONTEXT, created_in_transaction=frozenset([SOURCE])), Account(), SOURCE_ACCOUNT),
            ("precompile delegate", replace(CONTEXT, precompiles=frozenset([SOURCE])), Account(), SOURCE_ACCOUNT),
            ("verifier delegate", replace(CONTEXT, protocol_verifiers=frozenset([SOURCE])), Account(), SOURCE_ACCOUNT),
            ("missing source", CONTEXT, Account(), None),
            ("empty source", CONTEXT, Account(), Account()),
            ("delegated source", CONTEXT, Account(), Account(code=DELEGATION)),
            ("ECDSA-disabled delegate", CONTEXT, Account(), Account(code=RECOVERED_DELEGATION)),
        ):
            with self.subTest(reason):
                state = {ACCOUNT: account}
                if source is not None:
                    state[SOURCE] = source
                before = state.copy()
                with self.assertRaises(RecoveryRevert):
                    recover(state, context, ACCOUNT, UNVERIFIED_FRAME, frame_gas(),
                            unexpected_verification)
                self.assertEqual(state, before)

    def test_zero_delegate_with_code(self):
        zero = bytes(20)
        data = NONCE + zero + UNVERIFIED_FRAME[28:]
        state = {zero: SOURCE_ACCOUNT}
        gas = frame_gas()
        with self.assertRaises(RecoveryRevert):
            recover(state, CONTEXT, ACCOUNT, data, gas, unexpected_verification)
        self.assertEqual(gas.execution, 3_000_000 - 3_000 - 3_100)
        self.assertNotIn(ACCOUNT, state)

    def test_protocol_verifier_target_halts(self):
        for payer in (SPONSOR, None):
            with self.subTest(payer=payer):
                state = {SOURCE: SOURCE_ACCOUNT}
                before = state.copy()
                context = replace(CONTEXT, payer=payer, protocol_verifiers=frozenset([ACCOUNT]))
                gas = replace(frame_gas(), warm_addresses=frozenset([SPONSOR]))
                with self.assertRaises(ExceptionalHalt) as cm:
                    recover(state, context, ACCOUNT, UNVERIFIED_FRAME, gas,
                            unexpected_verification)
                self.assertNotIsInstance(cm.exception, OutOfGas)
                self.assertEqual(gas.execution, 0)
                self.assertEqual(gas.state, frame_gas().state)
                self.assertEqual(gas.warm_addresses, {SPONSOR})
                self.assertEqual(state, before)

    def test_local_verifier_failure_is_not_a_revert(self):
        state = {SOURCE: SOURCE_ACCOUNT}
        with patch.dict(os.environ, EIP8425_VERIFIER="/dev/null/missing-verifier"):
            with self.assertRaises(OSError):
                recover(state, CONTEXT, ACCOUNT, UNVERIFIED_FRAME, frame_gas())
        self.assertNotIn(ACCOUNT, state)

    def test_charge_before_verifying(self):
        state = {SOURCE: SOURCE_ACCOUNT}
        gas = replace(frame_gas(), execution=SEED_PROOF_GAS)
        with self.assertRaises(OutOfGas):
            recover(state, CONTEXT, ACCOUNT, UNVERIFIED_FRAME, gas, unexpected_verification)
        self.assertEqual(gas.execution, 0)
        self.assertNotIn(ACCOUNT, state)


class StateTransitionTests(unittest.TestCase):
    def test_request_binds_delegate_address(self):
        for code in (CODE, b"\x01"):
            with self.subTest(code=code):
                state = {ACCOUNT: Account(code=DELEGATION), SOURCE: Account(code=code)}
                verifier = Mock(return_value=True)
                recover(state, CONTEXT, ACCOUNT, UNVERIFIED_FRAME, frame_gas(), verifier)
                verifier.assert_called_once_with(REQUEST, bytes(PROOF_BYTES))
                self.assertEqual(state[ACCOUNT].code, RECOVERED_DELEGATION)
                self.assertEqual(state[ACCOUNT].code_hash, keccak(RECOVERED_DELEGATION))

    def test_install_and_replay(self):
        for old, payer, expected_state_gas_left in (
            (None, SPONSOR, 0),
            (Account(), SPONSOR, 0),
            (Account(balance=5), b"\x44" * 20, 183_600),
            (Account(nonce=4, balance=10, code=DELEGATION, storage={1: 7}), SPONSOR, 218_790),
        ):
            with self.subTest(old=old):
                state = {SOURCE: SOURCE_ACCOUNT}
                if old is not None:
                    state[ACCOUNT] = old
                context = replace(CONTEXT, payer=payer)
                gas = frame_gas()
                verifier = Mock(return_value=True)
                account = old or Account()
                nonce = account.nonce.to_bytes(8, "big")
                data = nonce + UNVERIFIED_FRAME[8:]
                recover(state, context, ACCOUNT, data, gas, verifier)
                verifier.assert_called_once_with(REQUEST[:52] + nonce + REQUEST[60:], bytes(PROOF_BYTES))
                self.assertEqual(state[ACCOUNT], replace(account, code=RECOVERED_DELEGATION))
                self.assertEqual(state[SOURCE], SOURCE_ACCOUNT)
                self.assertEqual(gas.execution, 3_000_000 - 3_000 - 3_100 - SEED_PROOF_GAS - 9000)
                self.assertEqual(gas.warm_addresses, {ACCOUNT, SOURCE})
                self.assertEqual(gas.state, expected_state_gas_left)
                before = state.copy()
                with self.assertRaises(RecoveryRevert):
                    recover(state, context, ACCOUNT, data, frame_gas(),
                            unexpected_verification)
                self.assertEqual(state, before)

    def test_rejected_proof_rolls_back(self):
        state = {SOURCE: SOURCE_ACCOUNT}
        gas = replace(frame_gas(), warm_addresses=frozenset([SPONSOR]))
        with self.assertRaises(RecoveryRevert):
            recover(state, CONTEXT, ACCOUNT, UNVERIFIED_FRAME, gas, Mock(return_value=False))
        self.assertEqual(state, {SOURCE: SOURCE_ACCOUNT})
        self.assertEqual(gas.execution, 3_000_000 - 3_000 - 3_100 - SEED_PROOF_GAS)
        self.assertEqual(gas.warm_addresses, {SPONSOR})

    def test_switch_existing_delegate_at_exact_warm_cost(self):
        state = {ACCOUNT: Account(code=b"\xef\x01\x00" + SOURCE), SOURCE: SOURCE_ACCOUNT}
        gas = replace(frame_gas(), execution=SEED_PROOF_GAS + 100 + 200 + 9000,
                      state=0, warm_addresses=frozenset((ACCOUNT, SOURCE)))
        recover(state, CONTEXT, ACCOUNT, UNVERIFIED_FRAME, gas, Mock(return_value=True))
        self.assertEqual(state[ACCOUNT], Account(code=RECOVERED_DELEGATION))
        self.assertEqual((gas.execution, gas.state), (0, 0))

    def test_installation_out_of_state_gas(self):
        for old, budget in ((None, 218_789), (Account(balance=1), 35_189)):
            with self.subTest(old=old):
                state = {SOURCE: SOURCE_ACCOUNT}
                if old is not None:
                    state[ACCOUNT] = old
                before = state.copy()
                gas = replace(frame_gas(), state=budget)
                with self.assertRaises(OutOfGas):
                    recover(state, CONTEXT, ACCOUNT, UNVERIFIED_FRAME, gas, Mock(return_value=True))
                self.assertEqual(state, before)
                self.assertEqual(gas.execution, 0)
                self.assertEqual(gas.warm_addresses, frozenset())


class GeneratedProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        request = ZK_DIR / "vectors/bip32-vector-1-request.bin"
        proof = ZK_DIR / "vectors/bip32-vector-1-proof.bin"
        missing = [path.name for path in (request, proof) if not path.exists()]
        generate = "run python3 generate_vector.py from the recovery assets directory"
        if len(missing) == 2:
            raise unittest.SkipTest(generate)
        if missing:
            raise FileNotFoundError(f"incomplete test vector (missing {missing[0]}), {generate}")
        cls.request = request.read_bytes()
        cls.proof = proof.read_bytes()

    def test_seal_claim_matches_specification(self):
        prime = 15 * 2**27 + 1
        from_montgomery = pow(2**32, -1, prime)
        raw_limbs = struct.unpack_from("<16I", self.proof, 16 * 4)
        limbs = [word * from_montgomery % prime for word in raw_limbs]
        self.assertEqual(struct.pack("<16H", *limbs), CLAIM_DIGEST)

    def test_generated_proof_sets_delegate(self):
        self.assertEqual(self.request, REQUEST)
        for code in (CODE, b"\x01"):
            with self.subTest(code=code):
                state = {SOURCE: replace(SOURCE_ACCOUNT, code=code)}
                recover(state, CONTEXT, ACCOUNT, FRAME_HEADER + self.proof, frame_gas())
                self.assertEqual(state[ACCOUNT], Account(code=RECOVERED_DELEGATION))

    def test_bad_proof_or_statement_reverts(self):
        for chain_id, source, tag, proof in (
            (2, SOURCE, TAG, self.proof),
            (1, b"\x12" * 20, TAG, self.proof),
            (1, SOURCE, bytes(32), self.proof),
            (1, SOURCE, TAG, self.proof[:-4] + bytes([self.proof[-4] ^ 1]) + self.proof[-3:]),
        ):
            with self.subTest(chain_id=chain_id, source=source, tag=tag):
                state = {source: SOURCE_ACCOUNT}
                data = NONCE + source + tag + proof
                gas = replace(frame_gas(), warm_addresses=frozenset([SPONSOR]))
                with self.assertRaises(RecoveryRevert):
                    recover(state, replace(CONTEXT, chain_id=chain_id),
                            ACCOUNT, data, gas)
                self.assertNotIn(ACCOUNT, state)
                self.assertEqual(gas.execution, 3_000_000 - 3_000 - 3_100 - SEED_PROOF_GAS)
                self.assertEqual(gas.warm_addresses, {SPONSOR})


if __name__ == "__main__":
    unittest.main()
