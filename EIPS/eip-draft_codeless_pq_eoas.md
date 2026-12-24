---
title: Codeless Post-Quantum EOAs
description: Post-quantum EOAs, key rotation for existing accounts using a protocol keystore and ecrecover compatibility for migrated and new accounts
author: Kushal Babel (@babelkushal), Jan Camenisch <jcamenisch@category.xyz>
discussions-to: https://ethereum-magicians.org/t/eip-codeless-post-quantum-eoas/30949
status: Draft
type: Standards Track
category: Core
created: 2026-12-20
requires: 1014, 2929, 7702, 8037, 8038, 8141
---


## Abstract

Crypto-agility requires the protocol to support new cryptographic signature schemes and to let accounts switch between them. This EIP allows users to create externally owned accounts (EOAs) using any scheme that has a verifier in the sense of frame transactions, and to rotate their keys. By EOA, we mean any account that has no code or delegated code (starting with the prefix 0xef0100) under [EIP-7702](./eip-7702.md). A scheme can consist of a single cryptographic signature scheme or be a composition of schemes, which enables authentication mechanisms such as multi-factor authentication and multi-signatures. For each scheme, a signature or relevant authentication data is checked by a verifier, as per [EIP-8141](./eip-8141.md) frame transactions' proof frames. The verifier is either built into the protocol or implemented as a simple deployed contract. A new account's address is derived from a verifier (whose address identifies the scheme) and an initial public key or public parameters of that scheme. A simple protocol keystore allows accounts to rotate their key and keep their address; no account code needs to be deployed for migration of existing accounts. Code delegations such as EIP-7702 keep working, and `ECRECOVER` is made compatible by simply encoding the account address in the supplied data and by the protocol checking whether a valid signature on the given hash under the account's key was supplied in the transaction (as a claim in one of its proof frames).

## Motivation

Today, an EOA can authenticate only with ECDSA over secp256k1, so its security rests on a single elliptic-curve and signature scheme. However, Ethereum needs to move to post-quantum security and be crypto-agile. This requires solving three problems: (1) creation of new accounts, where the user can choose the cryptographic scheme for their keys; (2) migration of existing accounts from an ECDSA key to any new cryptographic scheme (including multi-factor authentication or multisig); and (3) fixing `ECRECOVER` used by smart contracts that expect to authenticate a given account with the supplied `v`, `r` and `s` ECDSA signature values.

For (1), this EIP simply allows creation of new EOAs using any verifier or scheme that users choose. Frame transactions already provide a way to carry signature or authentication data for different cryptographic schemes (including multi-factor authentication). For new accounts, we target EOAs as they are the simplest accounts to create, and come with several benefits, some of which are: (a) they do not require code deployment on the user's behalf, reducing the trusted code base, (b) many users, custodians and regulated institutions, including cold wallet providers, hold funds in EOAs precisely because an EOA's security depends on its key alone, (c) codeless accounts enjoy support from all the smart contracts already deployed, (d) EIP-7702 delegation mechanisms and existing delegate contracts work seamlessly for codeless accounts, and (e) most importantly, EOAs are portable from one wallet to another and can be easily imported into a new wallet by just supplying the private key (or private keys if that is what the configured scheme requires). It is therefore important to preserve the ability to create EOAs and their ability to delegate to application-level logic while introducing the ability for them to use new cryptographic schemes.

For (2), this EIP proposes maintaining a basic record of the configured key for accounts so that all existing EOAs can swap the authentication scheme or policy for transactions sent by them. We utilize a separate storage space, under a keystore account, for storing these records. This allows for the simplest PQAI migration process for existing accounts, both conceptually and concretely.

For (3), `ECRECOVER` is made compatible by naming the account instead of supplying an ECDSA signature in the authentication data. For a given message to be authenticated, the protocol simply checks whether the message was "claimed" in some proof frame and whether the key and verifier under which it is claimed match the key and scheme configured for the account. Note that if no key is explicitly configured for the account, then the hash of the candidate key (and scheme) is checked against the address, as that is the key implicitly configured for the account.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

### Constants

| Name | Value |
| --- | --- |
| `MAGIC` | `0x50` |
| `KEYSTORE_ADDRESS` | TBD |
| `SET_PLAIN_DELEGATE_SELECTOR` | `0xca5eb5e1` |
| `DEFAULT_CODE_FLAG` | `0x8` |

`KEYSTORE_ADDRESS` is the address of the keystore contract, deployed with `CREATE2` ([EIP-1014](./eip-1014.md)) from the deterministic deployment proxy at `0x4e59b44847b379578588920ca78fbf26c0b4956c` with a zero salt. It is fixed once the keystore's bytecode is final. `SET_PLAIN_DELEGATE_SELECTOR` is the first four bytes of `keccak256("setDelegate(address)")`.

An **EOA** is an account whose code is empty or an EIP-7702 delegation indicator `0xef0100 || address`.

### Verifiers

A key belongs to a verifier of EIP-8141, either a protocol verifier or a contract verifier, and is 32 to 64 bytes long, as EIP-8141 claims require. A scheme whose public key is longer, such as ML-DSA or a 3-of-3 leanSPHINCS multisig, uses a hash of the public key(s) as its key, and its proofs carry the public key itself. Any verifier can be used, so a new signature scheme needs only a deployed verifier contract. Below, `verifier` is a verifier's 20-byte address.

### Address derivation

The address of a post-quantum EOA is derived from a verifier and a key:

```
address = keccak256(MAGIC || verifier || key)[12:]
```

The account needs no deployment and no state before its first transaction.

### Keystore: key rotation for existing accounts

The keystore is a contract at `KEYSTORE_ADDRESS`. Its storage holds at most one keystore record per account, and only its functions `setKey` and `clearKey` write it.

The keystore record of `account` starts at slot `base = keccak256(leftpad32(account))`. The record is the byte string `verifier || len(key) || key`, where `len(key)` is one byte. This byte string is right-padded with zero bytes to a multiple of 32 bytes and stored as words in consecutive slots from `base`: two words if `len(key) <= 43`, otherwise three. An account whose slot `base` is zero has no keystore record.

`KEYSTORE_ADDRESS` is in `accessed_addresses` from the start of every transaction. A read of one of its slots costs `COLD_STORAGE_ACCESS` or `WARM_ACCESS` ([EIP-8038](./eip-8038.md)) as an `SLOAD` would, and adds the slot to `accessed_storage_keys`.

### Authentication Pseudocode for native implementation

```python
def claim(key: bytes, msg: bytes) -> bytes:
    return bytes([len(key), len(msg)]) + key + msg

def record(account):
    base = int.from_bytes(keccak256(account.rjust(32, b"\x00")), "big")
    data = sload(KEYSTORE_ADDRESS, base)
    if data == bytes(32):
        return None
    data += sload(KEYSTORE_ADDRESS, base + 1)
    if data[20] > 43:
        data += sload(KEYSTORE_ADDRESS, base + 2)
    return data[:20], data[21:21 + data[20]]

def authenticates(tx, account, msgs) -> bool:
    current = record(account)
    if current is not None:
        verifier, key = current
        return any(proves(tx, verifier, claim(key, msg)) for msg in msgs)
    padded = account.rjust(32, b"\x00")
    if any(proves(tx, SECP256K1_VERIFIER, claim(padded, msg)) for msg in msgs):
        return True
    for verifier, key, msg in claims(tx):
        if msg in msgs and keccak256(MAGIC + verifier + key)[12:] == account:
            return True
    return False

def sig_hashes(tx):
    sig_hash_40 = compute_sig_hash_40(tx)
    return [sig_hash_40[:32], sig_hash_40]
```

`claims(tx)` lists the resolved claims of the transaction's proof frames as `(verifier, key, msg)`. `proves(tx, verifier, c)` is true if a proof frame of `tx` whose resolved target is `verifier` has the resolved claim `c`, as `HASCLAIM` tests it. Outside a frame transaction, `tx` has no claims.

An account's **current key** is the key of its keystore record if it has one. Otherwise it is the key its address derives from: its ECDSA key, or the post-quantum key its address is derived from.

### ECRECOVER

The `ECRECOVER` precompile at address `0x01` takes `hash`, `v`, `r` and `s`, each 32 bytes. It changes as follows.

If `r` is zero, the precompile performs no ECDSA recovery. Let `account` be `s[12:]`. If `v` is 27, `s < 2**160`, `account` is an EOA, and `authenticates(tx, account, [hash, hash + bytes(8)])` returns true, it returns `account` left-padded to 32 bytes. Otherwise it returns empty output. It charges the access of `account` as `COLD_ACCOUNT_ACCESS` or `WARM_ACCESS`, the keystore record reads, each claim test as `HASCLAIM` of that claim, and each derivation hash as `KECCAK256` of its input, and nothing else.

Otherwise, after recovering `signer` as today, the precompile reads slot `base` of `signer`'s keystore record. If `signer` has a keystore record and is an EOA, it returns empty output. The read adds `COLD_STORAGE_ACCESS` or `WARM_ACCESS` to the current cost of 3,000, and the check that `signer` is an EOA, made only if it has one, adds `COLD_ACCOUNT_ACCESS` or `WARM_ACCESS`.

Since `ECRECOVER` reads state, it is a precompile that reads state in the pure context of EIP-8141.

### Extensions to frame transactions

This EIP introduces three extensions to the frame transactions of EIP-8141. The default code authenticates an EOA natively, a frame flag lets an EOA execute the default code in place of its delegate, and a new operation of the default code sets an EOA's delegation. The extensions change nothing for accounts that are not EOAs, so they do not interfere with other smart account mechanisms that EIP-8141 may define and can live alongside them.

#### Validation

The default code authenticates an EOA natively with `authenticates(tx, account, sig_hashes(tx))`, as given above, wherever it tests the account's key. Each such test is charged for the keystore record reads, and for each derivation hash as `KECCAK256` of its input.

The words of the sender's keystore record read during validation are state dependencies of the transaction for the mempool.

#### Default code flag

Bit 3 of a frame's `flags` is the default code flag, `DEFAULT_CODE_FLAG` (`0x8`), valid with `VERIFY` frames and with `SENDER` frames that target `tx.sender`.

A frame that sets the flag executes the default code if its resolved target is an EOA, in place of any delegate's code, and halts otherwise.

A frame that does not set the flag executes as EIP-8141 specifies, so the default code still runs for an EOA without code. The one exception is a `VERIFY` frame whose resolved target is an EOA with a keystore record, which halts, so that only the recorded key validates the account's transactions.

#### Set delegate

A `SENDER` frame that sets `DEFAULT_CODE_FLAG`, whose resolved target is `tx.sender`, and whose data starts with `SET_PLAIN_DELEGATE_SELECTOR`, sets the sender's delegation. No account code runs in the frame. The operation reverts unless `authenticates(tx, tx.sender, sig_hashes(tx))` is true.

`frame.data` is `SET_PLAIN_DELEGATE_SELECTOR || delegate`, where `delegate` is 20 bytes. If `len(frame.data)` is not 24, revert. Set the code of `tx.sender` to `0xef0100 || delegate`, or to empty code if `delegate` is the zero address. Charge `ACCOUNT_WRITE` and, if the code was empty and `delegate` is not the zero address, `STATE_BYTES_PER_AUTH_BASE * CPSB` of state gas ([EIP-8037](./eip-8037.md)).

The operation ends the frame successfully, with no return data and no logs. A charge that its pool cannot cover halts the frame exceptionally.

#### Claims in proof frames

In the pure context of a proof frame, `HASCLAIM` is available at its usual cost. It tests only the claims of the proof frames that precede the current one.

### Keystore contract

The keystore contract has the following interface.

```solidity
interface IKeystore {
    event KeyChanged(address indexed account, address verifier, bytes key);

    function setKey(address verifier, bytes calldata key) external;
    function clearKey() external;
    function isAuthenticated(address account, bytes calldata message) external view returns (bool);
    function isAuthenticated(address account, bytes calldata message, address verifier, bytes calldata key) external view returns (bool);
}
```

`setKey` and `clearKey` act on the keystore record of `msg.sender`. Each reverts unless `FRAMEPARAM` reports the current frame, at `TXPARAM_CURRENT_FRAME_INDEX`, as a `SENDER` frame whose resolved target is `KEYSTORE_ADDRESS`. The keystore makes no calls, so only the sender's own frame to the keystore can reach them, and each reverts unless an earlier `VERIFY` frame whose resolved target is `msg.sender` sets the default code flag, so that the default code has authenticated the sender natively. Neither accepts value.

`setKey` reverts unless `HASCLAIM` finds a claim of `key` under `verifier` over the signature hash, which a zero message of 32 or 40 bytes stands for. It then writes `verifier || len(key) || key` to the sender's keystore record and emits `KeyChanged(msg.sender, verifier, key)`. `clearKey` writes zero to the three words from slot `base` of the sender's keystore record and emits `KeyChanged(msg.sender, address(0), "")`.

The contract's two `isAuthenticated` functions behave as follows. Unlike the native `authenticates` above, contract code cannot list the transaction's claims and tests only claims it names with the `HASCLAIM` instruction. `record` and `claim` are as above, with `record` reading the keystore's own storage.

```python
def is_eoa(account) -> bool:
    code = extcode(account)
    return len(code) == 0 or (len(code) == 23 and code[:3] == b"\xef\x01\x00")

def isAuthenticated(account, message) -> bool:
    if not is_eoa(account):
        return False
    current = record(account)
    if current is not None:
        verifier, key = current
        return HASCLAIM(verifier, claim(key, message))
    return HASCLAIM(SECP256K1_VERIFIER, claim(account.rjust(32, b"\x00"), message))

def isAuthenticated(account, message, verifier, key) -> bool:
    if not is_eoa(account):
        return False
    current = record(account)
    if current is not None:
        if (verifier, key) != current:
            return False
    elif verifier == SECP256K1_VERIFIER and key == account.rjust(32, b"\x00"):
        pass
    elif keccak256(MAGIC + verifier + key)[12:] != account:
        return False
    return HASCLAIM(verifier, claim(key, message))
```

### Other transaction types

A transaction of any type other than a frame transaction is invalid if its sender has a keystore record. Its intrinsic cost increases by `COLD_STORAGE_ACCESS`, for reading slot `base` of the sender's keystore record.

An EIP-7702 authorization whose authority has a keystore record is invalid, and is skipped as EIP-7702 skips any invalid authorization. The intrinsic cost of each authorization increases by `COLD_STORAGE_ACCESS`.

## Rationale

Frame transactions already carry proofs for any signature scheme and already run the default code for EOAs, so this EIP extends them rather than adding a new transaction type. The default code authenticates an EOA by its keystore record or derived address, and the default code flag lets a delegated EOA use that authentication. Signatures stay in proof frames, where they can be aggregated.

The design separates authentication from application-level authorization. The protocol decides which key controls an account, from its keystore record or its address, and tests that key natively without running account code. Application code decides what the account may do. An EIP-7702 delegate still runs in calls and in `SENDER` and `DEFAULT` frames, where it can enforce session keys, spending limits or other policies. The delegate cannot change the key, while the key can always change the delegation. Policies over keys themselves, such as multi-factor authentication, belong to authentication and take the form of verifiers, as in the example below.

### Example: multi-factor authentication

An account with two-factor authentication has as its key `virtual_key = keccak256(2 || members)` under a threshold verifier, where `members` lists two keys with their verifiers. An existing account sets this key with one transaction, in which its current key authenticates the transaction and both keys prove the virtual key.

```
0  PROOF   SECP256K1_VERIFIER    claim(sender, sig_hash) || ecdsa_sig
1  PROOF   LEANSPHINCS_VERIFIER  claim(key_a, sig_hash) || proof_a
2  PROOF   LEANSPHINCS_VERIFIER  claim(key_b, sig_hash) || proof_b
3  PROOF   threshold_verifier    claim(virtual_key, sig_hash) || (2, members)
4  VERIFY  sender                empty
5  SENDER  KEYSTORE_ADDRESS      setKey(threshold_verifier, virtual_key)
```

Frame 4 sets the default code flag and authenticates the account with its ECDSA key, and in frame 5 the keystore checks that frame 3 proves the virtual key. A new account can instead take its address from the threshold verifier and the virtual key, with no setup. Each later transaction proves a claim of both keys over the signature hash, then a claim of `virtual_key`.

```
0  PROOF   LEANSPHINCS_VERIFIER  claim(key_a, sig_hash) || proof_a
1  PROOF   LEANSPHINCS_VERIFIER  claim(key_b, sig_hash) || proof_b
2  PROOF   threshold_verifier    claim(virtual_key, sig_hash) || (2, members)
3  VERIFY  sender                empty
```

The threshold verifier checks that `(2, members)` hashes to `virtual_key`, and that `HASCLAIM` finds a claim of each member over the message of its own claim, counting each member once. The default code in frame 3 then finds the claim of `virtual_key` as it would find the claim of any other key.

## Backwards Compatibility

Transactions other than frame transactions cost `COLD_STORAGE_ACCESS` more, and so does each EIP-7702 authorization.

`ECRECOVER` no longer returns an EOA with a keystore record for its ECDSA signatures. With `r = 0` it used to return empty output; within a frame transaction it can now return an account.

## Security Considerations

**Clearing a keystore record.** `clearKey` returns an account to the key its address comes from. For an existing account, that is its ECDSA key, which regains every power it had. Wallets should make this explicit to users.

**Accounts that stop being EOAs.** A key stored in the keystore for an account applies only while that account is an EOA. If the code an account delegates to executes `SETSELFDELEGATE` ([EIP-7851](./eip-7851.md)), the account's code becomes `0xef0101 || address` and the account is no longer an EOA. From then on, the key stored for it in the keystore has no effect.

**Delegated EOAs.** With the default code flag, an EOA's transactions can be validated and its delegation changed with its key alone, without running its delegate. A delegate therefore cannot rely on its own validation being the only path to the account, as it already cannot while the account's ECDSA key can send transactions of other types and sign EIP-7702 authorizations.

**Signatures through `ECRECOVER`.** A result of the `r = 0` path holds only within the transaction that carries the proof. As with ECDSA signatures, contracts must provide their own replay protection, for example with nonces.

**Address collisions.** To mitigate any risk of a hash collision, where different keys may map to the same address, an account can store its own key in the keystore in its first transaction, so that no other key can control it even if there were hash collisions. This is similar to how `CREATE2` address cannot be deployed again even if there were hash collisions.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
