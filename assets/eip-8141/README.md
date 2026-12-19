# EIP-8141 assets

The Python files need [`remerkleable`](https://github.com/etan-status/remerkleable) with `Hasher.shake256_320`, the SHAKE256/320 hash function of EIP-8526, which its releases up to `v0.1.33` do not have:

```sh
python tests.py
```

The library takes Keccak-256 from `hashlib`, which needs OpenSSL 3.2 or newer.

| File | Content |
| - | - |
| `ssz_types.py` | The SSZ types of the specification |
| `ssz_signing.py` | The signature scheme of EIP-6493 |
| `tx_hashes.py` | The signature hash, the transaction hash, the trie values, and the rules of the SSZ form |
| `vectors.py` | The scenarios of `transaction-hash-vectors.json`; running it writes that file |
| `transaction-hash-vectors.json` | The vectors of the specification's "Test Cases" section, written by `vectors.py` |
| `data_efficiency.py` | Prints the table and the sizes of the specification's "Data Efficiency" section |
| `tests.py` | Checks the vectors, the rules of the SSZ form, and a receipt |

The assets of EIP-8250 build on these files and need the same library.
