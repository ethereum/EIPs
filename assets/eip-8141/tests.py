import json
from typing import Any, Callable

from remerkleable.progressive import ProgressiveList
from remerkleable.tree import Hasher

from ssz_types import (
    FRAME_TX_TYPE, PROOF, PROOF_COMMIT_FLAG, VERIFY,
    BasicFrame, BasicFrameReceipt, CommittedProofFrame, Frame, FrameGasAmounts, FrameReceipt,
    FrameTransactionReceipt, ImplicitTargetFrame, Log, ProofClaim, ProofFrame, Receipt, Root, Transaction,
)
from tx_hashes import (
    compute_sig_hash, compute_tx_hash, keccak256, receipt_trie_value, transaction_trie_value,
    validate_ssz_form,
)
from vectors import (
    SCENARIOS, SENDER_ADDRESS, VECTORS_PATH, VERIFIER_ADDRESS,
    Proof, build_vectors, frame_transaction, proof_frame, sender_frame, to_hex, verify_frame,
)


def decode_transaction(raw_transaction: bytes) -> Transaction:
    assert raw_transaction[0] == FRAME_TX_TYPE
    tx = Transaction.decode_bytes(raw_transaction[1:])
    validate_ssz_form(tx, raw_transaction[1:])
    return tx


def is_refused(f: Callable[[], Any], error: type = AssertionError) -> bool:
    try:
        f()
    except error:
        return True
    return False


def test_vectors():
    with open(VECTORS_PATH) as f:
        vectors = json.load(f)
    assert vectors == build_vectors()

    for vector in vectors:
        raw_transaction = bytes.fromhex(vector['rawTransaction'][2:])
        tx = decode_transaction(raw_transaction)
        assert tx == frame_transaction(**SCENARIOS[vector['name']])

        for name, value in (
            ('payloadRoot', tx.payload),
            ('proofsRoot', tx.proofs),
            ('txRoot', tx),
        ):
            assert to_hex(value.hash_tree_root()) == vector[name]
        assert [to_hex(proof.hash_tree_root()) for proof in tx.proofs] == vector['proofRoots']

        # The signature hash is taken over the payload, a union, and not over its selected option.
        assert to_hex(compute_sig_hash(tx)) == vector['sigHash']
        assert tx.payload.hash_tree_root() != tx.payload.data().hash_tree_root()

        assert to_hex(compute_tx_hash(tx)) == vector['txHash']
        assert to_hex(transaction_trie_value(tx)) == '0x06' + vector['txRoot'][2:]
        assert keccak256(transaction_trie_value(tx)) == compute_tx_hash(tx)

    by_name = {vector['name']: vector for vector in vectors}

    # Replacing an uncommitted proof of the same length keeps the signature hash.
    assert by_name['replace-uncommitted']['sigHash'] == by_name['mixed']['sigHash']
    assert by_name['replace-uncommitted']['txHash'] != by_name['mixed']['txHash']

    # Replacing a committed proof changes it.
    assert by_name['replace-committed']['sigHash'] != by_name['mixed']['sigHash']
    assert by_name['replace-committed']['txHash'] != by_name['mixed']['txHash']


def test_partial():
    # The transaction hash, with a proof that is available only by its root
    with open(VECTORS_PATH) as f:
        vector = {vector['name']: vector for vector in json.load(f)}['mixed']
    partial = vector['partial']

    signing_preimage = bytes.fromhex(partial['signingPreimage'][2:])
    assert len(signing_preimage) == 65
    payload_root = signing_preimage[1:33]
    assert to_hex(payload_root) == vector['payloadRoot']
    assert to_hex(keccak256(signing_preimage)) == vector['sigHash']

    proof_roots = [
        bytes.fromhex(proof_input['root'][2:]) if 'root' in proof_input
        else Proof(bytes.fromhex(proof_input['proof'][2:])).hash_tree_root()
        for proof_input in partial['proofInputs']
    ]
    proofs_root = ProgressiveList(hash=Hasher.keccak256)[Root](proof_roots).hash_tree_root()
    assert to_hex(proofs_root) == vector['proofsRoot']

    tx_root = keccak256(payload_root + proofs_root)
    assert to_hex(tx_root) == vector['txRoot']
    assert to_hex(keccak256(bytes([FRAME_TX_TYPE]) + tx_root)) == vector['txHash']


def test_large_proof():
    # A proof of the size of a leanSPHINCS signature
    proof = bytes(i % 251 for i in range(7740))
    tx = frame_transaction(proofs=[(1, 0, proof, False)])
    assert decode_transaction(bytes([FRAME_TX_TYPE]) + tx.encode_bytes()) == tx
    assert tx.payload.data().frames[0].data().proof_length == 7740

    # Only the length of the proof is signed.
    other_tx = frame_transaction(proofs=[(1, 0, bytes(7740), False)])
    assert compute_sig_hash(other_tx) == compute_sig_hash(tx)
    assert compute_tx_hash(other_tx) != compute_tx_hash(tx)


def test_ssz_form():
    def refuses(tx: Transaction) -> bool:
        return is_refused(lambda: validate_ssz_form(tx, tx.encode_bytes()))

    def with_frames(frames: list, proofs: list) -> Transaction:
        tx = frame_transaction(proofs=[])
        tx.payload.data().frames = frames
        tx.proofs = proofs
        return tx

    limits = FrameGasAmounts(execution=8_000, state=0)
    claim = ProofClaim(key=(1).to_bytes(32, 'big'), msg=(3).to_bytes(32, 'big'))
    proof = bytes.fromhex('0001')
    proof_fields = dict(target=VERIFIER_ADDRESS, limits=limits, claim=claim, proof_length=len(proof))

    assert not refuses(frame_transaction(**SCENARIOS['mixed']))
    assert not refuses(with_frames([proof_frame(1, 3, proof), verify_frame(), sender_frame()], [proof]))

    # A payload is the serialization of the transaction it deserializes to.
    tx = frame_transaction(**SCENARIOS['mixed'])
    tx_payload = tx.encode_bytes()
    assert is_refused(lambda: validate_ssz_form(tx, tx_payload + b'\x00'))
    assert is_refused(lambda: decode_transaction(
        bytes([FRAME_TX_TYPE]) + (9).to_bytes(4, 'little') + tx_payload[4:8] + b'\x00' + tx_payload[8:]
    ), Exception)

    # A frame has a proof option if and only if its mode is `PROOF`.
    assert refuses(with_frames([
        Frame(selector=0x01, data=BasicFrame(mode=PROOF, flags=0, target=VERIFIER_ADDRESS, limits=limits, value=0)),
        verify_frame(), sender_frame(),
    ], [proof]))
    assert refuses(with_frames([
        Frame(selector=0x02, data=ImplicitTargetFrame(mode=PROOF, flags=0, limits=limits, value=0)),
        verify_frame(), sender_frame(),
    ], [proof]))
    assert refuses(with_frames([
        Frame(selector=0x03, data=ProofFrame(mode=VERIFY, flags=0, **proof_fields)),
        verify_frame(), sender_frame(),
    ], []))

    # A proof frame's option follows from `PROOF_COMMIT_FLAG`.
    assert refuses(with_frames([
        Frame(selector=0x03, data=ProofFrame(mode=PROOF, flags=PROOF_COMMIT_FLAG, **proof_fields)),
        verify_frame(), sender_frame(),
    ], [proof]))
    assert refuses(with_frames([
        Frame(selector=0x04, data=CommittedProofFrame(
            mode=PROOF, flags=0, proof_root=Proof(proof).hash_tree_root(), **proof_fields,
        )),
        verify_frame(), sender_frame(),
    ], [proof]))

    # `proofs` has one element per proof frame, of the frame's length and, if committed, root.
    frames = [proof_frame(1, 3, proof), proof_frame(2, 3, proof, committed=True), verify_frame(), sender_frame()]
    assert not refuses(with_frames(frames, [proof, proof]))
    assert refuses(with_frames(frames, [proof]))
    assert refuses(with_frames(frames, [proof, proof, proof]))
    assert refuses(with_frames(frames, [proof + b'\x00', proof]))
    assert refuses(with_frames(frames, [proof[:1], proof]))
    assert refuses(with_frames(frames, [proof, proof + b'\x00']))
    assert refuses(with_frames(frames, [proof, bytes.fromhex('0002')]))
    assert not refuses(with_frames(frames, [bytes.fromhex('0002'), proof]))

    # Proof frames lead the frame list.
    assert refuses(with_frames([verify_frame(), proof_frame(1, 3, proof), sender_frame()], [proof]))
    assert refuses(with_frames([frames[0], verify_frame(), frames[1], sender_frame()], [proof, proof]))
    assert refuses(with_frames([sender_frame(), proof_frame(1, 3, proof), verify_frame()], [proof]))


def test_receipts():
    log = Log(
        address=VERIFIER_ADDRESS,
        topics=[(1).to_bytes(32, 'big'), (2).to_bytes(32, 'big')],
        data=bytes.fromhex('0080ff'),
    )
    receipt = Receipt(selector=0x01, data=FrameTransactionReceipt(
        cumulative_gas_used=121_000,
        payer=SENDER_ADDRESS,
        frame_receipts=[
            FrameReceipt(selector=0x01, data=BasicFrameReceipt(
                status=1, gas_used=FrameGasAmounts(execution=8_000, state=0), logs=[],
            )),
            FrameReceipt(selector=0x01, data=BasicFrameReceipt(
                status=1, gas_used=FrameGasAmounts(execution=41_000, state=32_000), logs=[log, log],
            )),
            FrameReceipt(selector=0x01, data=BasicFrameReceipt(
                status=0, gas_used=FrameGasAmounts(execution=30_000, state=0), logs=[],
            )),
            # A frame that is skipped due to a failed atomic batch
            FrameReceipt(selector=0x01, data=BasicFrameReceipt(
                status=2, gas_used=FrameGasAmounts(execution=0, state=0), logs=[],
            )),
        ],
    ))
    assert Receipt.decode_bytes(receipt.encode_bytes()) == receipt
    assert receipt_trie_value(receipt) == bytes([FRAME_TX_TYPE]) + receipt.hash_tree_root()
    assert to_hex(receipt.hash_tree_root()) == (
        '0xf16c1d2622a3367c398d05b53fba6ed8e582baf2a698e445d4746e99a70e23bc'
    )


if __name__ == '__main__':
    test_vectors()
    test_partial()
    test_large_proof()
    test_ssz_form()
    test_receipts()
