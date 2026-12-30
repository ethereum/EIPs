import json
import subprocess
import sys
from dataclasses import asdict
from os import path as os_path
from shutil import which

from frame_tx_hashes import (
    Frame, FrameGasAmounts, FrameTx, FrameTxFees,
    compute_sig_hash, compute_sig_hash_40, compute_tx_hash, signing_preimage,
)

ASSETS = os_path.dirname(os_path.dirname(os_path.realpath(__file__)))
LEAN = os_path.join(ASSETS, 'eip-8141', 'lean')
FRAME_TX_TYPE = 0x06


def rlp_decode(data: bytes) -> tuple:
    prefix = data[0]
    if prefix < 0x80:
        return data[:1], data[1:]
    offset = 0x80 if prefix < 0xc0 else 0xc0
    start, length = 1, prefix - offset
    if length > 55:
        start = 1 + length - 55
        length = int.from_bytes(data[1:start], 'big')
    body, rest = data[start:start + length], data[start + length:]
    if offset == 0x80:
        return body, rest
    items = []
    while body:
        item, body = rlp_decode(body)
        items.append(item)
    return items, rest


def uint(data: bytes) -> int:
    return int.from_bytes(data, 'big')


def frame_transaction(raw_transaction: bytes) -> FrameTx:
    assert raw_transaction[0] == FRAME_TX_TYPE
    (chain_id, nonce_keys, nonce, sender, frames, fees, blob_versioned_hashes), rest = rlp_decode(raw_transaction[1:])
    assert rest == b''
    return FrameTx(
        chain_id=uint(chain_id),
        nonce_keys=[uint(key) for key in nonce_keys],
        nonce=uint(nonce),
        sender=sender,
        frames=[
            Frame(uint(mode), uint(flags), target, FrameGasAmounts(*map(uint, limits)), uint(value), data)
            for mode, flags, target, limits, value, data in frames
        ],
        fees=FrameTxFees(*map(uint, fees)),
        blob_versioned_hashes=blob_versioned_hashes,
    )


def load_vectors() -> list[dict]:
    vectors = []
    for eip in ('eip-8141', 'eip-8250'):
        with open(os_path.join(ASSETS, eip, 'transaction-hash-vectors.json')) as f:
            vectors += json.load(f)
    with open(os_path.join(ASSETS, 'eip-8141', 'mixed-signatures.json')) as f:
        vectors.append(json.load(f))
    return vectors


def test_vectors():
    for vector in load_vectors():
        tx = frame_transaction(bytes.fromhex(vector['rawTransaction'][2:]))
        assert '0x' + signing_preimage(tx).hex() == vector['signingPreimage']
        assert '0x' + compute_sig_hash_40(tx).hex() == vector['wideSigHash']
        assert '0x' + compute_sig_hash(tx).hex() == vector['sigHash']
        assert '0x' + compute_tx_hash(tx).hex() == vector['txHash']


def test_remerkleable():
    import ssz_tx_hashes
    from remerkleable.byte_arrays import hash_tree_root

    for vector in load_vectors():
        tx = frame_transaction(bytes.fromhex(vector['rawTransaction'][2:]))
        assert '0x' + ssz_tx_hashes.compute_sig_hash_40(tx).hex() == vector['wideSigHash']
        ssz_tx = ssz_tx_hashes.ssz_transaction(tx)
        assert '0x' + hash_tree_root(ssz_tx)[:32].hex() == vector['payloadHash']
        if 'txRoot' in vector:
            assert ['0x' + hash_tree_root(proof).hex() for proof in ssz_tx.proofs] == vector['proofRoots']
            assert '0x' + hash_tree_root(ssz_tx.proofs).hex() == vector['proofsRoot']
            assert '0x' + hash_tree_root(ssz_tx).hex() == vector['txRoot']

    with open(os_path.join(ASSETS, 'eip-8141', 'receipt-vectors.json')) as f:
        receipts = json.load(f)
    for vector in receipts:
        receipt = ssz_tx_hashes.ssz_receipt(
            int(vector['cumulativeGasUsed'], 16),
            bytes.fromhex(vector['payer'][2:]),
            [
                ssz_tx_hashes.BasicFrameReceipt(
                    status=int(frame['status'], 16),
                    gas_used=ssz_tx_hashes.FrameGasAmounts(
                        execution=int(frame['gasUsed']['execution'], 16),
                        state=int(frame['gasUsed']['state'], 16),
                    ),
                    logs=[ssz_tx_hashes.Log.from_obj(log) for log in frame['logs']],
                )
                for frame in vector['frameReceipts']
            ],
        )
        assert '0x' + hash_tree_root(receipt).hex() == vector['receiptRoot']


def test_lean_model():
    vectors = load_vectors()
    txs = [frame_transaction(bytes.fromhex(vector['rawTransaction'][2:])) for vector in vectors]
    output = subprocess.run(
        ['lake', 'exe', 'sig_hash'],
        cwd=LEAN,
        input=json.dumps([asdict(tx) for tx in txs], default=list),
        stdout=subprocess.PIPE, text=True, check=True,
    ).stdout
    assert output.split() == [vector['wideSigHash'][2:] for vector in vectors]


def test_lean_proofs():
    # The same `compute_sig_hash_40` means the same signed content, or a collision of SHAKE256/320.
    sandbox = [] if which('bwrap') else ['--inadvisably-no-sandbox']
    subprocess.run(['lake', 'comparator', '--paranoid', *sandbox], cwd=LEAN, check=True)


if __name__ == '__main__':
    test_vectors()
    if '--remerkleable' in sys.argv:
        test_remerkleable()
    if '--lean' in sys.argv:
        test_lean_model()
        test_lean_proofs()
