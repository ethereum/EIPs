# EIP-8141 assets

`frame_tx_hashes.py` needs the Python standard library alone. The other Python files need [`remerkleable`](https://github.com/etan-status/remerkleable) with `Hasher.shake256_320`, the SHAKE256/320 hash function of EIP-8526, which its releases up to `v0.1.33` do not have:

```sh
python tests.py
```

`hashlib` and the library take Keccak-256 from OpenSSL, which has it from version 3.2.

| File | Content |
| - | - |
| `frame_tx_hashes.py` | The signature hash, the transaction hash, and the trie values, without a library |
| `ssz_types.py` | The SSZ types of the specification |
| `ssz_signing.py` | The signature scheme of EIP-6493 |
| `tx_hashes.py` | The functions of the specification on these types |
| `vectors.py` | The scenarios of `transaction-hash-vectors.json`; running it writes that file |
| `transaction-hash-vectors.json` | The vectors of the specification's "Test Cases" section, written by `vectors.py` |
| `tests.py` | Checks the vectors, that both implementations agree, and a receipt |

The assets of EIP-8250 build on these files and need the same library.
