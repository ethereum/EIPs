from remerkleable.basic import uint8, uint32, uint64, uint256
from remerkleable.byte_arrays import ByteVector, Bytes32
from remerkleable.complex import Container, List
from remerkleable.progressive import CompatibleUnion, ProgressiveByteList, ProgressiveContainer, ProgressiveList
from remerkleable.tree import Hasher

FRAME_TX_TYPE = 0x06
MAX_TOPICS_PER_LOG = 4

DEFAULT = 0
VERIFY = 1
SENDER = 2
PROOF = 3

PROOF_COMMIT_FLAG = uint8(0x8)

ExecutionAddress = ByteVector(hash=Hasher.keccak256)[20]
Hash32 = Bytes32(hash=Hasher.keccak256)
Root = Bytes32(hash=Hasher.keccak256)
VersionedHash = Bytes32(hash=Hasher.keccak256)


class FrameGasAmounts(ProgressiveContainer(active_fields=[1] * 2, hash=Hasher.keccak256)):
    execution: uint64
    state: uint64


class ProofClaim(Container(hash=Hasher.keccak256)):
    key: Bytes32(hash=Hasher.keccak256)
    msg: Bytes32(hash=Hasher.keccak256)


class BasicFrame(ProgressiveContainer(active_fields=[1] * 6, hash=Hasher.keccak256)):
    mode: uint8
    flags: uint8
    target: ExecutionAddress
    limits: FrameGasAmounts
    value: uint256
    data: ProgressiveByteList(hash=Hasher.keccak256)


class ImplicitTargetFrame(ProgressiveContainer(active_fields=[1, 1, 0, 1, 1, 1], hash=Hasher.keccak256)):
    mode: uint8
    flags: uint8
    limits: FrameGasAmounts
    value: uint256
    data: ProgressiveByteList(hash=Hasher.keccak256)


class ProofFrame(ProgressiveContainer(active_fields=[1, 1, 1, 1, 0, 0, 1, 1], hash=Hasher.keccak256)):
    mode: uint8
    flags: uint8
    target: ExecutionAddress
    limits: FrameGasAmounts
    claim: ProofClaim
    proof_length: uint32


class CommittedProofFrame(ProgressiveContainer(active_fields=[1, 1, 1, 1, 0, 0, 1, 1, 1], hash=Hasher.keccak256)):
    mode: uint8
    flags: uint8
    target: ExecutionAddress
    limits: FrameGasAmounts
    claim: ProofClaim
    proof_length: uint32
    proof_root: Root


class Frame(CompatibleUnion({
    0x01: BasicFrame,
    0x02: ImplicitTargetFrame,
    0x03: ProofFrame,
    0x04: CommittedProofFrame,
}, hash=Hasher.keccak256)):
    pass


class FrameTxFees(ProgressiveContainer(active_fields=[1] * 2, hash=Hasher.keccak256)):
    max_fee: uint256
    max_priority_fee_per_gas: uint256


class BasicFrameTransactionPayload(ProgressiveContainer(active_fields=[1] * 6, hash=Hasher.keccak256)):
    chain_id: uint256
    nonce: uint64
    sender: ExecutionAddress
    frames: ProgressiveList(hash=Hasher.keccak256)[Frame]
    fees: FrameTxFees
    blob_versioned_hashes: ProgressiveList(hash=Hasher.keccak256)[VersionedHash]


class TransactionPayload(CompatibleUnion({
    0x01: BasicFrameTransactionPayload,
}, hash=Hasher.keccak256)):
    pass


class Transaction(Container(hash=Hasher.keccak256)):
    payload: TransactionPayload
    proofs: ProgressiveList(hash=Hasher.keccak256)[ProgressiveByteList(hash=Hasher.keccak256)]


class Log(Container(hash=Hasher.keccak256)):
    address: ExecutionAddress
    topics: List(hash=Hasher.keccak256)[Bytes32(hash=Hasher.keccak256), MAX_TOPICS_PER_LOG]
    data: ProgressiveByteList(hash=Hasher.keccak256)


class BasicFrameReceipt(ProgressiveContainer(active_fields=[1] * 3, hash=Hasher.keccak256)):
    status: uint8
    gas_used: FrameGasAmounts
    logs: ProgressiveList(hash=Hasher.keccak256)[Log]


class FrameReceipt(CompatibleUnion({
    0x01: BasicFrameReceipt,
}, hash=Hasher.keccak256)):
    pass


class FrameTransactionReceipt(ProgressiveContainer(active_fields=[1] * 3, hash=Hasher.keccak256)):
    cumulative_gas_used: uint64
    payer: ExecutionAddress
    frame_receipts: ProgressiveList(hash=Hasher.keccak256)[FrameReceipt]


class Receipt(CompatibleUnion({
    0x01: FrameTransactionReceipt,
}, hash=Hasher.keccak256)):
    pass
