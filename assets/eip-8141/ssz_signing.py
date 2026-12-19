from typing import Any

from remerkleable.byte_arrays import Bytes4, Bytes40
from remerkleable.complex import Container
from remerkleable.tree import Hasher

Root = Bytes40(hash=Hasher.shake256_320)
Hash40 = Bytes40(hash=Hasher.shake256_320)
DomainType = Bytes4(hash=Hasher.sha256)
Domain = Bytes40(hash=Hasher.shake256_320)
SSZObject = Any

SHAKE256_320_SSZ_SIGNING_PREFIX = b'\x81'


class SigningData(Container(hash=Hasher.shake256_320)):
    object_root: Root
    domain: Domain


def compute_signing_hash(ssz_object: SSZObject, domain: Domain) -> Hash40:
    signing_data = SigningData(
        object_root=ssz_object.hash_tree_root(),
        domain=domain,
    )
    return Hash40(Hasher.shake256_320(SHAKE256_320_SSZ_SIGNING_PREFIX + signing_data.encode_bytes()))


def compute_ssz_sig_hash(ssz_object: SSZObject, domain_type: DomainType) -> Hash40:
    return compute_signing_hash(ssz_object, Domain(domain_type + b'\x00' * 36))
