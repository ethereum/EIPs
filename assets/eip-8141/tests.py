import json
from typing import Any, Callable

from remerkleable.progressive import ProgressiveByteList, ProgressiveList
from remerkleable.tree import Hasher

from ssz_signing import Root
from ssz_types import (
    FRAME_TX_TYPE, PROOF,
    BasicFrame, BasicFrameReceipt, ExecutionAddress, Frame, FrameGasAmounts, FrameReceipt, FrameTransactionReceipt,
    Log, Receipt, Transaction,
)
from tx_hashes import (
    compute_tx_hash, keccak256, receipt_trie_value, transaction_trie_value,
    validate_ssz_form,
)
from vectors import (
    SCENARIOS, SENDER_ADDRESS, VECTORS_PATH, VERIFIER_ADDRESS,
    build_vectors, frame_transaction, proof_frame, sender_frame, to_hex, verify_frame,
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

        assert tx.payload.hash_tree_root() != tx.payload.data().hash_tree_root()
        assert to_hex(transaction_trie_value(tx)) == '0x06' + vector['txRoot'][2:]
        assert keccak256(transaction_trie_value(tx)) == compute_tx_hash(tx)

    by_name = {vector['name']: vector for vector in vectors}

    for name in ('replace-sighash-proof', 'replace-explicit-proof'):
        assert by_name[name]['sigHash'] == by_name['mixed']['sigHash']
        assert by_name[name]['txHash'] != by_name['mixed']['txHash']

    mixed = frame_transaction(**SCENARIOS['mixed'])
    for name, sighash in (('replace-sighash-proof', True), ('replace-explicit-proof', False)):
        tx = frame_transaction(**SCENARIOS[name])
        frames = tx.payload.data().frames
        replaced = [i for i, proof in enumerate(tx.proofs) if proof != mixed.proofs[i]]
        assert [frames[i].data().data[32:64] == bytes(32) for i in replaced] == [sighash]


def test_partial():
    with open(VECTORS_PATH) as f:
        vector = {vector['name']: vector for vector in json.load(f)}['mixed']
    partial = vector['partial']

    signing_preimage = bytes.fromhex(partial['signingPreimage'][2:])
    assert len(signing_preimage) == 64
    payload_root = signing_preimage[:32]
    assert to_hex(payload_root) == vector['payloadRoot']
    assert to_hex(Hasher.sha256(signing_preimage)) == vector['sigHash']

    proof_roots = [
        bytes.fromhex(proof_input['root'][2:]) if 'root' in proof_input
        else ProgressiveByteList(bytes.fromhex(proof_input['proof'][2:])).hash_tree_root()
        for proof_input in partial['proofInputs']
    ]
    proofs_root = ProgressiveList[Root](proof_roots).hash_tree_root()
    assert to_hex(proofs_root) == vector['proofsRoot']

    tx_root = Hasher.sha256(payload_root + proofs_root)
    assert to_hex(tx_root) == vector['txRoot']
    assert to_hex(keccak256(bytes([FRAME_TX_TYPE]) + tx_root)) == vector['txHash']


def test_ssz_form():
    def refuses(tx: Transaction) -> bool:
        return is_refused(lambda: validate_ssz_form(tx, tx.encode_bytes()))

    def with_frames(frames: list, proofs: list) -> Transaction:
        tx = frame_transaction(proofs=[])
        tx.payload.data().frames = frames
        tx.proofs = proofs
        return tx

    def with_proof_frame(target: bytes, data: bytes, value: int = 0) -> Transaction:
        limits = FrameGasAmounts(execution=8_000, state=0)
        frame = BasicFrame(mode=PROOF, flags=0, target=target, limits=limits, value=value, data=data)
        return with_frames([Frame(selector=0x01, data=frame), verify_frame(), sender_frame()], [proof])

    claim = (1).to_bytes(32, 'big') + (3).to_bytes(32, 'big')
    proof = bytes.fromhex('0001')
    length = len(proof).to_bytes(4, 'big')

    assert not refuses(frame_transaction(**SCENARIOS['mixed']))
    assert not refuses(with_frames([proof_frame(1, 3, proof), verify_frame(), sender_frame()], [proof]))

    tx = frame_transaction(**SCENARIOS['mixed'])
    tx_payload = tx.encode_bytes()
    assert is_refused(lambda: validate_ssz_form(tx, tx_payload + b'\x00'))
    assert is_refused(lambda: decode_transaction(
        bytes([FRAME_TX_TYPE]) + (9).to_bytes(4, 'little') + tx_payload[4:8] + b'\x00' + tx_payload[8:]
    ), Exception)

    assert not refuses(with_proof_frame(VERIFIER_ADDRESS, claim + length))
    assert not refuses(with_proof_frame((0x81a1).to_bytes(20, 'big'), claim + length))
    assert refuses(with_proof_frame(VERIFIER_ADDRESS, claim + length, value=1))
    assert refuses(with_proof_frame(ExecutionAddress(), claim + length))
    assert refuses(with_proof_frame(VERIFIER_ADDRESS, claim))
    assert refuses(with_proof_frame(VERIFIER_ADDRESS, claim + proof))
    assert refuses(with_proof_frame(VERIFIER_ADDRESS, claim + length[1:]))
    assert refuses(with_proof_frame(VERIFIER_ADDRESS, claim + length + b'\x00'))
    assert refuses(with_proof_frame(VERIFIER_ADDRESS, claim + length[::-1]))
    assert refuses(with_proof_frame(VERIFIER_ADDRESS, claim + b'\x01' + length[1:]))

    frames = [proof_frame(1, 3, proof), proof_frame(2, 3, proof), verify_frame(), sender_frame()]
    assert not refuses(with_frames(frames, [proof, proof]))
    assert refuses(with_frames(frames, [proof]))
    assert refuses(with_frames(frames, [proof, proof, proof]))
    assert refuses(with_frames(frames, [proof + b'\x00', proof]))
    assert refuses(with_frames(frames, [proof[:1], proof]))
    assert refuses(with_frames(frames, [proof, proof + b'\x00']))
    assert not refuses(with_frames(frames, [bytes.fromhex('0002'), proof]))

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
            FrameReceipt(selector=0x01, data=BasicFrameReceipt(
                status=2, gas_used=FrameGasAmounts(execution=0, state=0), logs=[],
            )),
        ],
    ))
    assert Receipt.decode_bytes(receipt.encode_bytes()) == receipt
    assert receipt_trie_value(receipt) == bytes([FRAME_TX_TYPE]) + receipt.hash_tree_root()
    assert to_hex(receipt.hash_tree_root()) == '0x3f3e7983830488e65ac01775115047df92b1d644a089de428c2235f4124ea779'


if __name__ == '__main__':
    test_vectors()
    test_partial()
    test_ssz_form()
    test_receipts()
