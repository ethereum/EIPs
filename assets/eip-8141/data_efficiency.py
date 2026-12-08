# Prints the tables of the specification's "Data Efficiency" section: the bytes that each field
# contributes to the EIP-2718 `TransactionPayload` of an example transaction.

from typing import Any, Iterator, Sequence

from remerkleable.complex import Container, List
from remerkleable.progressive import CompatibleUnion, ProgressiveList

from ssz_types import (
    DEFAULT, PROOF, SENDER, VERIFY,
    BasicFrame, BasicFrameTransactionPayload, Frame, FrameGasAmounts, FrameTxFees, ImplicitTargetFrame,
    ProofClaim, ProofFrame, Transaction, TransactionPayload,
)

OFFSET_SIZE = 4
SELECTOR_SIZE = 1

SENDER_ADDRESS = bytes.fromhex('11' * 20)
SECP256K1_VERIFIER_ADDRESS = (0x81a1).to_bytes(20, 'big')
RECIPIENT_ADDRESS = bytes.fromhex('33' * 20)
DEPLOYER_ADDRESS = bytes.fromhex('44' * 20)
SPONSOR_ADDRESS = bytes.fromhex('55' * 20)
TOKEN_ADDRESS = bytes.fromhex('66' * 20)

PAYLOAD_LABELS = {
    'payload': 'Payload wrapper',
    'payload.chain_id': 'Chain ID',
    'payload.nonce_keys': 'Nonce keys (empty)',
    'payload.nonce': 'Nonce',
    'payload.sender': 'Sender',
    'payload.frames': 'Frames wrapper',
    'payload.fees.max_fee': 'Max fee',
    'payload.fees.max_priority_fee_per_gas': 'Max priority fee',
    'payload.blob_versioned_hashes': 'Blob versioned hashes',
    'proofs': 'Proofs wrapper',
}

BASIC_FRAME_NAMES = ['Proof frame', 'Sender validation frame', 'Execution frame']

FRAME_LABELS = {
    'mode': 'mode',
    'flags': 'flags',
    'target': 'target',
    'limits.execution': 'execution gas',
    'limits.state': 'state gas',
    'value': 'value',
    'data': 'data',
    'claim.key': 'claim',
    'claim.msg': 'claim',
    'proof_length': 'proof length',
}


def field_sizes(value: Any, path: str = '') -> Iterator[tuple]:
    # The serialized bytes of `value` by field, with a `#offset` entry for every offset and a
    # `#selector` entry for every selector.
    typ = type(value)
    if issubclass(typ, CompatibleUnion):
        yield path + '#selector', SELECTOR_SIZE
        yield from field_sizes(value.data(), path)
    elif issubclass(typ, Container):
        for name in typ.fields().keys():
            field = getattr(value, name)
            field_path = f'{path}.{name}' if path else name
            if not type(field).is_fixed_byte_length():
                yield field_path + '#offset', OFFSET_SIZE
            yield from field_sizes(field, field_path)
    elif issubclass(typ, (List, ProgressiveList)) and not typ.element_cls().is_fixed_byte_length():
        for i, element in enumerate(value):
            yield f'{path}[{i}]#offset', OFFSET_SIZE
            yield from field_sizes(element, f'{path}[{i}]')
    else:
        yield path, len(value.encode_bytes())


def label_of(path: str, frame_names: Sequence[str]) -> str:
    path = path.split('#')[0]
    for prefix in ('payload.frames[', 'proofs['):
        if path.startswith(prefix):
            index, _, field = path[len(prefix):].partition(']')
            if prefix == 'proofs[':
                return f'{frame_names[int(index)]}: proof'
            return f'{frame_names[int(index)]}: {FRAME_LABELS[field[1:]] if field else "wrapper"}'
    return PAYLOAD_LABELS[path]


def rows_of(tx: Transaction, frame_names: Sequence[str]) -> dict:
    rows = {'Transaction type': 1}
    for path, size in field_sizes(tx):
        label = label_of(path, frame_names)
        rows[label] = rows.get(label, 0) + size
    assert sum(rows.values()) == 1 + len(tx.encode_bytes())
    return rows


def print_table(title: str, rows: dict, total_label: str):
    rows = {**rows, f'**{total_label}**': sum(rows.values())}
    width = max(len(label) for label in rows)
    print(f'**{title}:**')
    print()
    print(f'| {"Field".ljust(width)} | Bytes |')
    print(f'| {"-" * width} | ----- |')
    for label, size in rows.items():
        print(f'| {label.ljust(width)} | {str(size).ljust(5)} |')
    print()


def call_frame(mode: int, target: Any, execution: int, state: int = 0, value: int = 0, data: bytes = b'') -> Frame:
    fields = dict(mode=mode, flags=0, limits=FrameGasAmounts(execution=execution, state=state), value=value, data=data)
    if target is None:
        return Frame(selector=0x02, data=ImplicitTargetFrame(**fields))
    return Frame(selector=0x01, data=BasicFrame(target=target, **fields))


def example_transaction(extra_frames: Sequence[Frame] = ()) -> Transaction:
    signature = bytes(65)
    frames = [
        Frame(selector=0x03, data=ProofFrame(
            mode=PROOF,
            flags=0,
            target=SECP256K1_VERIFIER_ADDRESS,
            limits=FrameGasAmounts(execution=3_100, state=0),
            claim=ProofClaim(key=SENDER_ADDRESS.rjust(32, b'\x00'), msg=bytes(32)),
            proof_length=len(signature),
        )),
        call_frame(VERIFY, None, 50_000),
        call_frame(SENDER, RECIPIENT_ADDRESS, 0, value=10**18),
        *extra_frames,
    ]
    return Transaction(
        payload=TransactionPayload(selector=0x01, data=BasicFrameTransactionPayload(
            chain_id=1,
            nonce_keys=[],
            nonce=7,
            sender=SENDER_ADDRESS,
            frames=frames,
            fees=FrameTxFees(max_fee=10**16, max_priority_fee_per_gas=10**9),
            blob_versioned_hashes=[],
        )),
        proofs=[signature],
    )


def print_additional(title: str, extra_frames: Sequence[Frame], extra_frame_names: Sequence[str]):
    basic_tx = example_transaction()
    tx = example_transaction(extra_frames)
    rows = {
        label: size for label, size in rows_of(tx, BASIC_FRAME_NAMES + list(extra_frame_names)).items()
        if label.partition(':')[0] in extra_frame_names
    }
    assert sum(rows.values()) == len(tx.encode_bytes()) - len(basic_tx.encode_bytes())
    print_table(title, rows, 'Total additional')


if __name__ == '__main__':
    print_table(
        'Basic transaction sending ETH from a smart account',
        rows_of(example_transaction(), BASIC_FRAME_NAMES),
        'Total',
    )
    print_additional(
        'First transaction from an account (add deployment frame)',
        [call_frame(DEFAULT, DEPLOYER_ADDRESS, 200_000, state=200_000, data=bytes(100))],
        ['Deployment frame'],
    )
    print_additional(
        'Trustless pay-with-ERC-20 sponsor (add these frames)',
        [
            call_frame(VERIFY, SPONSOR_ADDRESS, 100_000),
            call_frame(SENDER, TOKEN_ADDRESS, 100_000, data=bytes(68)),
            call_frame(DEFAULT, SPONSOR_ADDRESS, 100_000),
        ],
        ['Sponsor validation frame', 'Send to sponsor frame', 'Sponsor post op frame'],
    )
