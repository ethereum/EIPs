import json

from remerkleable.progressive import ProgressiveByteList, ProgressiveList
from remerkleable.tree import Hasher

import frame_tx_hashes as plain
from ssz_signing import Root
from ssz_types import FRAME_TX_TYPE
from tx_hashes import compute_tx_hash, receipt_trie_value, ssz_receipt, ssz_transaction, transaction_trie_value
from vectors import (
    RECIPIENT_ADDRESS, SCENARIOS, SENDER_ADDRESS, VECTORS_PATH, VERIFIER_ADDRESS,
    build_vectors, frame_transaction, sender_frame, to_hex, verify_frame,
)


def test_vectors():
    with open(VECTORS_PATH) as f:
        vectors = json.load(f)
    assert vectors == build_vectors()

    for vector in vectors:
        tx = frame_transaction(**SCENARIOS[vector['name']])
        ssz_tx = ssz_transaction(tx)

        assert ssz_tx.payload.hash_tree_root() != ssz_tx.payload.data().hash_tree_root()
        assert vector['wideSigHash'][:66] == vector['sigHash']
        assert to_hex(transaction_trie_value(tx)) == '0x06' + vector['txRoot'][2:]
        payload_root = bytes.fromhex(vector['payloadRoot'][2:])
        assert to_hex(Hasher.keccak256(bytes([FRAME_TX_TYPE]) + payload_root)) == vector['txHash']
        assert to_hex(compute_tx_hash(tx)) == vector['txHash']

    by_name = {vector['name']: vector for vector in vectors}

    for name in ('replace-sighash-proof', 'replace-explicit-proof'):
        assert by_name[name]['sigHash'] == by_name['mixed']['sigHash']
        assert by_name[name]['txRoot'] != by_name['mixed']['txRoot']
        assert by_name[name]['txHash'] == by_name['mixed']['txHash']

    for name, literal in (('wide-40', False), ('literal-40', True), ('literal-41', True)):
        claim = frame_transaction(**SCENARIOS[name]).frames[0].data
        resolved = claim if literal else claim[:34] + bytes.fromhex(by_name[name]['wideSigHash'][2:])
        assert by_name[name]['resolvedClaims'] == [to_hex(resolved)]

    mixed = ssz_transaction(frame_transaction(**SCENARIOS['mixed']))
    for name, sighash in (('replace-sighash-proof', True), ('replace-explicit-proof', False)):
        ssz_tx = ssz_transaction(frame_transaction(**SCENARIOS[name]))
        frames = ssz_tx.payload.data().frames
        replaced = [i for i, proof in enumerate(ssz_tx.proofs) if proof != mixed.proofs[i]]
        assert [frames[i].data().data[34:66] == bytes(32) for i in replaced] == [sighash]


def test_plain():
    with open(VECTORS_PATH) as f:
        vectors = json.load(f)

    for vector in vectors:
        tx = frame_transaction(**SCENARIOS[vector['name']])

        assert to_hex(plain.payload_root(tx)) == vector['payloadRoot']
        assert to_hex(plain.proofs_root(tx)) == vector['proofsRoot']
        assert to_hex(plain.transaction_root(tx)) == vector['txRoot']
        assert to_hex(plain.compute_sig_hash_40(tx)) == vector['wideSigHash']
        assert to_hex(plain.compute_sig_hash(tx)) == vector['sigHash']
        assert to_hex(plain.compute_tx_hash(tx)) == vector['txHash']
        assert plain.transaction_trie_value(tx) == transaction_trie_value(tx)


def test_partial():
    with open(VECTORS_PATH) as f:
        vector = {vector['name']: vector for vector in json.load(f)}['mixed']
    partial = vector['partial']

    signing_preimage = bytes.fromhex(partial['signingPreimage'][2:])
    assert len(signing_preimage) == 81
    payload_root = signing_preimage[1:41]
    assert to_hex(payload_root) == vector['payloadRoot']
    assert to_hex(Hasher.shake256_320(signing_preimage)) == vector['wideSigHash']

    proof_roots = [
        bytes.fromhex(proof_input['root'][2:]) if 'root' in proof_input
        else ProgressiveByteList(hash=Hasher.shake256_320)(bytes.fromhex(proof_input['proof'][2:])).hash_tree_root()
        for proof_input in partial['proofInputs']
    ]
    proofs_root = ProgressiveList(hash=Hasher.shake256_320)[Root](proof_roots).hash_tree_root()
    assert to_hex(proofs_root) == vector['proofsRoot']

    tx_root = Hasher.shake256_320(payload_root + proofs_root)
    assert to_hex(tx_root) == vector['txRoot']
    assert to_hex(Hasher.keccak256(bytes([FRAME_TX_TYPE]) + payload_root)) == vector['txHash']


def test_targets():
    def payload_root(target):
        frame = sender_frame()
        frame.target = target
        tx = frame_transaction(proofs=[])
        tx.frames = [verify_frame(), frame]
        assert plain.payload_root(tx) == ssz_transaction(tx).payload.hash_tree_root()
        return plain.payload_root(tx)

    roots = [payload_root(target) for target in (bytes(20), SENDER_ADDRESS, RECIPIENT_ADDRESS)]
    assert len(set(roots)) == 3


def test_receipts():
    log = plain.Log(
        address=VERIFIER_ADDRESS,
        topics=[(1).to_bytes(32, 'big'), (2).to_bytes(32, 'big')],
        data=bytes.fromhex('0080ff'),
    )
    receipt = (121_000, SENDER_ADDRESS, [
        plain.FrameReceipt(status=1, gas_used=plain.FrameLimits(execution=8_000, state=0)),
        plain.FrameReceipt(status=1, gas_used=plain.FrameLimits(execution=41_000, state=32_000), logs=[log, log]),
        plain.FrameReceipt(status=0, gas_used=plain.FrameLimits(execution=30_000, state=0)),
        plain.FrameReceipt(status=2, gas_used=plain.FrameLimits(execution=0, state=0)),
    ])
    root = ssz_receipt(*receipt).hash_tree_root()
    assert receipt_trie_value(*receipt) == bytes([FRAME_TX_TYPE]) + root
    assert plain.receipt_trie_value(*receipt) == receipt_trie_value(*receipt)
    assert to_hex(root) == (
        '0xf94e32afc56e89623c3abee505467d7abd2b587537bb7ee36f1282e758589d5f305e2ad7613b79e1'
    )


if __name__ == '__main__':
    test_vectors()
    test_plain()
    test_partial()
    test_targets()
    test_receipts()
