# The signature scheme of EIP-6493, as its specification has it.

from typing import Any

from remerkleable.byte_arrays import Bytes1, Bytes4, Bytes32
from remerkleable.complex import Container
from remerkleable.tree import Hasher

Root = Bytes32
Hash32 = Bytes32
DomainType = Bytes4
Domain = Bytes32
SSZObject = Any

KECCAK256_SSZ_SIGNING_PREFIX = Bytes1('0x81')


class SigningData(Container):
    object_root: Root
    domain: Domain


SSZ_SIGNING_PREFIXES = {
    Hasher.sha256: b'',
    Hasher.keccak256: KECCAK256_SSZ_SIGNING_PREFIX,
}


def compute_signing_hash(ssz_object: SSZObject, domain: Domain, H: Hasher) -> Hash32:
    signing_data = SigningData(
        object_root=ssz_object.hash_tree_root(),
        domain=domain,
    )
    return Hash32(H(SSZ_SIGNING_PREFIXES[H] + signing_data.encode_bytes()))


def compute_ssz_sig_hash(ssz_object: SSZObject, domain_type: DomainType, H: Hasher) -> Hash32:
    return compute_signing_hash(ssz_object, Domain(domain_type + b'\x00' * 28), H)
