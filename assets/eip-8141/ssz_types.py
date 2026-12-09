from remerkleable.basic import uint8, uint32, uint64, uint256
from remerkleable.byte_arrays import ByteVector, Bytes32
from remerkleable.complex import Container, List
from remerkleable.progressive import CompatibleUnion, ProgressiveByteList, ProgressiveContainer, ProgressiveList

FRAME_TX_TYPE = 0x06
MAX_TOPICS_PER_LOG = 4

DEFAULT = 0
VERIFY = 1
SENDER = 2
PROOF = 3

ExecutionAddress = ByteVector[20]
Hash32 = Bytes32
VersionedHash = Bytes32


class FrameGasAmounts(ProgressiveContainer(active_fields=[1] * 2)):
    execution: uint64
    state: uint64


class ProofClaim(Container):
    key: Bytes32
    msg: Bytes32


class BasicFrame(ProgressiveContainer(active_fields=[1] * 6)):
    mode: uint8
    flags: uint8
    target: ExecutionAddress
    limits: FrameGasAmounts
    value: uint256
    data: ProgressiveByteList


class ImplicitTargetFrame(ProgressiveContainer(active_fields=[1, 1, 0, 1, 1, 1])):
    mode: uint8
    flags: uint8
    limits: FrameGasAmounts
    value: uint256
    data: ProgressiveByteList


class ProofFrame(ProgressiveContainer(active_fields=[1, 1, 1, 1, 0, 0, 1, 1])):
    mode: uint8
    flags: uint8
    target: ExecutionAddress
    limits: FrameGasAmounts
    claim: ProofClaim
    proof_length: uint32


class Frame(CompatibleUnion({
    0x01: BasicFrame,
    0x02: ImplicitTargetFrame,
    0x03: ProofFrame,
})):
    pass


class FrameTxFees(ProgressiveContainer(active_fields=[1] * 2)):
    max_fee: uint256
    max_priority_fee_per_gas: uint256


class BasicFrameTransactionPayload(ProgressiveContainer(active_fields=[1] * 7)):
    chain_id: uint256
    nonce_keys: ProgressiveList[uint256]
    nonce: uint64
    sender: ExecutionAddress
    frames: ProgressiveList[Frame]
    fees: FrameTxFees
    blob_versioned_hashes: ProgressiveList[VersionedHash]


class TransactionPayload(CompatibleUnion({
    0x01: BasicFrameTransactionPayload,
})):
    pass


class Transaction(Container):
    payload: TransactionPayload
    proofs: ProgressiveList[ProgressiveByteList]


class Log(Container):
    address: ExecutionAddress
    topics: List[Bytes32, MAX_TOPICS_PER_LOG]
    data: ProgressiveByteList


class BasicFrameReceipt(ProgressiveContainer(active_fields=[1] * 3)):
    status: uint8
    gas_used: FrameGasAmounts
    logs: ProgressiveList[Log]


class FrameReceipt(CompatibleUnion({
    0x01: BasicFrameReceipt,
})):
    pass


class FrameTransactionReceipt(ProgressiveContainer(active_fields=[1] * 3)):
    cumulative_gas_used: uint64
    payer: ExecutionAddress
    frame_receipts: ProgressiveList[FrameReceipt]


class Receipt(CompatibleUnion({
    0x01: FrameTransactionReceipt,
})):
    pass
