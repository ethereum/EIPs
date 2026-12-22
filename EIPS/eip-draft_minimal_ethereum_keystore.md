---
title: Minimal Ethereum Keystore
description: A shared contract that holds the keys of every account as rows and tells an account which of its keys signed
author: Mislav Javor (@oxshaman), Chris Hunter (@chunter-cb)
discussions-to: https://ethereum-magicians.org/t/eip-xxxx-minimal-ethereum-keystore/30902
status: Draft
type: Standards Track
category: Core
created: 2026-12-16
requires: 4337, 7562, 7702, 7851, 8141
---

> **Work in progress.** This draft is still changing. Any part of it, the interface included, can change.

## Abstract

This EIP defines the Keystore, one contract on each chain that holds the keys of Ethereum accounts as rows `id | config | authenticator`. An authenticator is a contract that verifies signatures of one key type and answers with the id of the key that signed. Anyone can deploy one. Where the protocol checks the signature in a proof frame of [EIP-8141](./eip-8141.md), the authenticator asks for the result. To check a signature, an account asks the Keystore which of its keys signed a hash or the current transaction, and the Keystore reads one storage slot.

The rows do not depend on the account's code, so an account can change its key type or its code and keep its address and its keys. Two events log every change of a row, and a user who holds a key finds the accounts of that key in those logs. The same rows serve [ERC-4337](./eip-4337.md) user operations and EIP-8141 frame transactions. This EIP sets no mempool rules. Other standards do that, such as [ERC-7562](./eip-7562.md). The purpose is an orderly transition of accounts to post-quantum, post-AI (PQAI) cryptography.

This EIP is inspired by [EIP-8130](./eip-8130.md).

## Motivation

An Ethereum account without code is bound to one secp256k1 key: the address is derived from the key, so the key cannot change. Code lifts that limit. ERC-4337 standardized how an operation reaches an account's code and left key storage to that code. Each wallet chose its own storage layout, signature format and events. An account therefore works only in the wallet that created it, and its keys do not survive a move to other code.

Accounts are now about to change keys more than once. Ethereum is moving to post-quantum, post-AI (PQAI) cryptography: keys that withstand quantum computers and rest on as few mathematical assumptions as possible. The first move is from secp256k1 to leanSPHINCS, a hash-based signature. A later move is to leanPCS, where a proof that the block aggregates takes the place of the signature. Once the secp256k1 key is switched off ([EIP-7851](./eip-7851.md)), the keys that the account lists are the only way into it.

This EIP fixes one place and one format for those keys. It has six goals:

1. **Keys change and the address stays.** A key change is one transaction that adds a row and removes one. An account without code makes its first move in one frame transaction that writes the row and switches the secp256k1 key off.
2. **Account discovery is trustless.** With a private key and the Keystore's logs, a user finds every account that the key directly controls. The search needs no registry and no service of a wallet.
3. **Any wallet can use the account.** Wallets share the rows and the format of the bytes that authenticate an operation, and one standard call moves an account to another wallet's code. On ERC-4337 the call format of an operation stays with the account's code.
4. **A new key type changes neither the Keystore nor the account's code.** It is a new authenticator contract.
5. **A signature check reads one storage slot.** Only the account can change that slot, so mempool rules can allow a transaction that reads it.
6. **The Keystore is small.** Every account depends on it, so it has to be reviewable in full. Its storage layout is fixed, so code that the protocol runs for an account can read a row straight from state.

The Keystore could be a system contract that a network upgrade installs. The default account of EIP-8141, the code that the protocol itself runs for accounts without wallet code, could use it for its keys. An account that moves between the default account and a wallet's code would keep its keys, because both read the same rows.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

This EIP specifies the Keystore and the interfaces around it. How an authenticator, an account or a wallet is built is up to its author.

An account in this document is any Ethereum account. The code that checks signatures for it can be its own code, code that it delegates to, or code that the protocol runs for it.

### Overview

1. The account asks the Keystore which of its keys signed a hash, or which of them signed the current transaction. It passes the bytes `auth`.
2. `auth` begins with the address of an authenticator. The Keystore calls it and gets the id of the key that signed. The authenticator finds the signature in `auth` or, on EIP-8141, asks whether a proof frame of the transaction holds one.
3. The Keystore reads the account's row for that id. The id counts only if the row names the same authenticator.
4. The Keystore returns the id and the row's `config`. The `config` is zero for now, and the account rejects every other value.

### Rows and `auth`

```text
row  = id (32 bytes) | config (12 bytes) | authenticator (20 bytes)
auth = authenticator (20 bytes) || data
```

A row is what the Keystore stores for a key. `auth` is what the account passes to `authenticate` and `authenticateTransaction`.

| Part | Meaning |
|---|---|
| `id` | The name of the key, derived from the public key. It is never zero. The Keystore files the row under the account and the id. It never stores the public key. |
| `config` | 12 reserved bytes, which are zero for now. The Keystore stores them and only tells zero from nonzero. |
| `authenticator` | The contract that verifies signatures for the row. It is never the zero address. |
| `data` | What the authenticator expects: the signature and, where the id is a hash of the public key, the key. If the signature is in a proof frame, it is the key alone. |

- An account has at most one row for an id.
- A row with a zero `config` is a **full key**. Its signature authorizes any action of the account, key changes and code changes included.
- Every other value of `config` is reserved. Later EIPs will define them, for things like session keys, limited keys and other innovations.
- The authenticator forms the id and returns it. One id can stand for several keys that must sign together.

### Authenticators

```solidity
interface IAuthenticator {
    function authenticate(bytes32 hash, bytes calldata data) external view returns (bytes32 id);
    function authenticateTransaction(bytes calldata data) external view returns (bytes32 id);
}
```

- **`authenticate(hash, data)`** returns the id of the key that signed `hash`, or zero if there is no valid signature.
- **`authenticateTransaction(data)`** returns the id of the key that signed the current transaction, or zero if there is no valid signature. An authenticator that does not support EIP-8141 can leave this function out.

What `data` holds, how the signature is checked and how the id is formed are up to the authenticator. Anyone can deploy an authenticator, so a new key type needs no change to the Keystore or to the protocol.

#### Proof frames

On EIP-8141 a signature sits in a proof frame, and a verifier checks it. The verifier is one of the protocol's own or a contract. If the check fails, the whole transaction is invalid. Other code cannot read the signature. With the `HASCLAIM` instruction it can ask whether a proof frame of the current transaction proves a claim: a verifier, a key and a message.

`authenticateTransaction` asks for a claim over the transaction itself, which EIP-8141 writes as a message of zero bytes. `authenticate` can ask for a claim over `hash`. It can also check a signature in `data` itself, which works outside of frame transactions too. All ways return the same id for a key, so one row serves them all.

### Keystore

```solidity
interface IKeystore {
    event SignerAdded(address indexed account, bytes32 indexed id, address indexed authenticator, bytes12 config);
    event SignerRemoved(address indexed account, bytes32 indexed id, address indexed authenticator, bytes12 config);

    error InvalidKey(address authenticator, bytes32 id);
    error DuplicateSigner(bytes32 id);
    error UnknownSigner(bytes32 id);
    error NoFullKey();

    function authenticate(address account, bytes32 hash, bytes calldata auth)
        external
        view
        returns (bytes32 id, bytes12 config);
    function authenticateTransaction(address account, bytes calldata auth)
        external
        view
        returns (bytes32 id, bytes12 config);
    function signer(address account, bytes32 id) external view returns (bytes12 config, address authenticator);
    function signerCount(address account) external view returns (uint256 all, uint256 full);

    function addSigner(bytes32 id, bytes12 config, address authenticator) external;
    function removeSigner(bytes32 id) external;
}
```

A signer in the names of the interface is a row. Only `addSigner` and `removeSigner` change rows, and each changes only rows of its caller. The Keystore has no owner, and its code cannot be replaced.

**`authenticate(account, hash, auth)`** answers which key of `account` signed `hash`.

1. If `hash` is zero, or `auth` is shorter than 20 bytes, return zero.
2. Take the first 20 bytes as the authenticator and the rest as `data`.
3. Call `authenticate(hash, data)` on the authenticator by `STATICCALL`. If the call fails, or the answer is not exactly 32 bytes, or the id is zero, return zero.
4. Read the row of `account` for that id. If there is no row, or the row names another authenticator, return zero.
5. Return the id and the row's `config`.

**`authenticateTransaction(account, auth)`** answers which key of `account` signed the current transaction. It takes the same steps without a hash, and in step 3 it calls `authenticateTransaction(data)` on the authenticator.

`authenticate` and `authenticateTransaction` MUST NOT revert for any input. They read no storage except the row in step 4.

**`signer(account, id)`** returns one row, or zeros when the account has no row for that id.

**`signerCount(account)`** returns the number of rows of the account and the number of its full keys. A wallet can compare them with the logs.

**`addSigner(id, config, authenticator)`** writes one row of the caller, which is the account.

- It MUST revert for a zero id, a zero authenticator and an id that the caller already has a row for.
- It MUST revert for a nonzero `config` if the caller has no full key. The first row of an account is therefore a full key.

**`removeSigner(id)`** removes one row of the caller.

- It MUST revert if the caller has no row for that id.
- It MUST revert if the row is the caller's last full key. An account that has rows therefore always has a full key among them, and it cannot remove all of its rows.

The Keystore keeps no list of the rows of an account and checks no signature on a write. To change a row, the account removes it and adds it again. To replace its only full key, it adds the new key before it removes the old one.

#### Events

The Keystore logs every change of a row. Both events are part of this EIP.

| Event | Emitted | Topic 0 |
|---|---|---|
| `SignerAdded(account, id, authenticator, config)` | By `addSigner`, for the row that it writes | `0xb5c381e9f55e4f051c36d69994f24c256a03250e628c5ac0cba2c3550b5c6af0` |
| `SignerRemoved(account, id, authenticator, config)` | By `removeSigner`, for the row that it removes | `0x8efb7c84181672e8c0e7a4d01162cec430eaf19194d23b8d5b2894172f8834f5` |

- `account`, `id` and `authenticator` are indexed. `config` is the data.
- Each event carries the full row. `SignerRemoved` carries the row as it was stored.
- The Keystore MUST emit the event for every row that it writes or removes. It MUST NOT emit either event in any other case.

The logs of one account, taken in order, therefore give its rows: add a row for each `SignerAdded` and drop it for each `SignerRemoved`. `signerCount(account)` says how many rows and how many full keys the result must hold, so a wallet can tell whether it has seen every log.

#### Storage

- A row MUST take one slot, with `config` in the high 12 bytes and `authenticator` in the low 20.
- The canonical instance MUST use the layout below. A node can then read a row from state without running the code of the Keystore.

| What | Slot | Value |
|---|---|---|
| Counts | `keccak256(abi.encode(account, 0))` | The number of full keys in the high 16 bytes, the number of rows in the low 16 bytes |
| Row of `id` | `keccak256(abi.encode(account, keccak256(abi.encode(id, 2))))` | `config (12 bytes) \|\| authenticator (20 bytes)` |

#### Canonical instance

Two wallets can share the keys of an account only if the code of both reads the same Keystore. One canonical instance therefore exists on every chain, at the same address and with the reference code. A network upgrade installs it as a system contract, or a deterministic deployer deploys it. The address is set before this EIP becomes final.

### Key types

Two wallets can share an account only if they write the same row for the same key. Each key type therefore needs one canonical authenticator, at the same address and with the same id for a key on every chain. A wallet can then search every chain for a key with one id and one address.

This EIP assumes that leanSPHINCS and leanPCS each get a canonical authenticator, and it does not define them.

### Accounts

To check a signature, an account calls `authenticate(address(this), hash, auth)` for a hash, or `authenticateTransaction(address(this), auth)` for the current transaction. A full key signed it if the returned id is nonzero and the `config` is zero. The account does not have to parse `auth`, so a key type that it has never seen works without a change to its code. To change its keys, the account calls `addSigner` and `removeSigner`.

How an operation reaches the account decides which function it calls and where `auth` comes from:

- **ERC-4337.** The account calls `authenticate`. The hash is `userOpHash`, and `auth` is `userOp.signature`. If the signature is in a proof frame, `auth` holds only the authenticator and the key, and the bundler sends the bundle as a frame transaction with one proof frame for each such operation, over its `userOpHash`.
- **EIP-8141.** The account calls `authenticateTransaction` in its `VERIFY` frame, and `auth` is the data of that frame:
  1. A proof frame carries the key and the signature. The verifier checks the signature.
  2. The `VERIFY` frame carries the authenticator and the key. The account passes them to the Keystore, which returns the id if the key signed the transaction and has a row.
  3. If the account accepts the key, its code calls `APPROVE`. Without that approval the transaction is invalid.
  4. The `SENDER` frames are the calls of the account. A key change is a `SENDER` frame that calls the Keystore.

An account without code makes its first move in one frame transaction. A `SENDER` frame calls `addSigner`, the next frame gives the account a delegation that switches its secp256k1 key off (EIP-7851), and the two frames form one atomic batch.

An account whose code can change the account's own delegation (EIP-7851) has one more function, so that its user can move to the code of another wallet:

```solidity
interface IDelegatedAccount {
    function setDelegate(address delegate) external;
}
```

`setDelegate` sets the account's delegation to `delegate` and changes nothing in the Keystore. It reverts unless the caller is the account itself. If the secp256k1 key of the account is still on, the instruction of EIP-7851 that does this also switches that key off, and nothing can switch it on again.

### Finding accounts

A user finds every account that a key directly controls from the key and the Keystore's logs alone, with no registry and no service of a wallet. A key directly controls an account when the account's code checks signatures through the Keystore and the account has a full-key row under the key's own id.

The wallet derives the id of the key and filters the `SignerAdded` logs of the canonical instance by that id and by the authenticator of the key type. Each log names one account. The log only shows that the row was written once, and anyone can write a row with any id on an account that they control. Three checks tell whether the account is the user's:

1. **Row.** `signer(account, id)` still returns the row, with a zero `config` and the same authenticator.
2. **Code.** The account's code checks signatures through the canonical instance. An account without code does not read its rows. Under an [EIP-7702](./eip-7702.md) delegation the original secp256k1 key keeps full authority, unless the delegation has switched it off (EIP-7851).
3. **Other rows.** The logs of the account give its other rows, and `signerCount(account)` tells whether any log is missing. Every other full key controls the account as well.

## Rationale

- **Keys live outside the account's code.** Key handling is written once and audited once, and a code change cannot lose or alter the keys. Today the secp256k1 key can repair a lost key, because it can always point the account at new code (EIP-7702). Once that key is switched off (EIP-7851), no such repair exists.
- **The Keystore is minimal.** It has two functions that write, each for one row, no owner and no signature check on a write. The account decides who may change its keys, so the Keystore needs no nonce handling, no signing domain and no rule for relayers. It keeps no list of rows, so two changes of different rows do not overwrite each other, and a device with an old view of the rows cannot bring a removed key back. Everything else stays in the account's code and in authenticators.
- **A check reads one slot that only its account writes.** If the authenticator reads no state, no write anywhere else can change the answer for a given hash, `auth` and transaction. Voiding the pending transactions of 10,000 accounts takes 10,000 paid writes, each authorized by its own account. An account that one secp256k1 key controls has the same property today. Every slot of an account is `keccak256(abi.encode(account, x))` for some `x`, which ERC-7562 calls associated storage of the account.
- **Mempool rules are left to other standards.** Such rules change over time, and the code of the Keystore cannot. ERC-7562 and EIP-8141 decide what a node accepts, and that includes what an authenticator may read during validation.
- **An authenticator returns the id.** The Keystore passes `data` on without parsing it and gets back the 32 bytes that locate the row, so the contract is free in how it forms an id. A key type that recovers the key from the signature does not send the key, and one id can stand for several keys that must sign together. The row names the authenticator, because anyone can deploy a contract that returns any id. The authenticators of EIP-8130 and [EIP-8397](./eip-8397.md) are `authenticate(bytes32, bytes)` with a 32-byte answer as well. EIP-8397 gives an authenticator 50,000 gas and lets it call precompiles only, so an authenticator of this EIP serves there only within those limits.
- **A hash and the transaction are two questions.** Code cannot read the hash of a frame transaction, so there is no hash to pass on. EIP-8141 writes it as a zero message. If a zero hash had that meaning here, every authenticator would have to treat it apart, and one that checks a signature against it could be opened by anyone: an ECDSA signature of the zero hash can be made for any public key without the private key. With two functions the Keystore refuses a zero hash for all authenticators, and an authenticator without support for frames leaves the second function out.
- **A row names an authenticator.** It could name a verifier of EIP-8141 directly, and for one key in a frame transaction that would be enough. An authenticator can do two more things. It can check a signature outside of a frame transaction, and it can combine several claims into one answer. A multi-signature authenticator asks for one claim per member, so the protocol checks every signature in a proof frame of its own and can later aggregate all of them. A verifier cannot ask for claims. A group written as a verifier would check all signatures in its own code, and EIP-8141 keeps those signatures in the transaction.
- **Authenticators read the proof frames.** The Keystore and the account treat every key type and every transport in the same way, and only the authenticator knows where the signature is. The code of the Keystore therefore does not depend on EIP-8141. The signature stays in its proof frame, so the protocol checks it natively and can later aggregate it.
- **Twelve bytes of the row are reserved.** An address takes 20 of the 32 bytes of a slot, so the row carries 12 more bytes at no cost. They are zero for now, so a wallet that finds a row knows that it is a full key. A later EIP can define other values without a change to the Keystore, to its storage layout or to its events. An account that accepts only a zero `config` cannot take such a row for a full key.
- **An account with rows always has a full key.** The Keystore cannot test that a key can sign. It can refuse the two changes that leave an account with rows and no full key. The Keystore's code cannot change, so this guard has to be there from the start. The count of full keys that this takes shares a slot with the count of rows, and the two counts let a wallet tell whether it has seen every log of the account. Rows that no code reads do no harm, because a wallet checks the code of an account before it relies on a row.
- **Accounts are found through events.** A list from a key to its accounts in storage would add state that no validation reads, and anyone who names the key could extend it. All logs come from one address, so a search is one filter. Each event carries the full row, so an index built from the logs alone holds every row of every account.
- **One standard exit.** Once the secp256k1 key of an account is off, only the account's code can change its delegation. If that code offers no way to do it, the user cannot leave the wallet that wrote it. `setDelegate` is the same call in every account.

## Backwards Compatibility

Existing accounts are not affected. An account adopts the Keystore by moving to code that reads it and writing its keys as rows.

An [ERC-7913](./eip-7913.md) verifier, `verify(key, hash, signature)`, answers yes or no for a key that the caller names, so it does not have the authenticator interface. It is used through a wrapper that reads the key from `data`, asks the verifier and returns the hash of the key, at the price of one more call for each signature check.

## Reference Implementation

### Keystore

The contract below implements `IKeystore` in 82 code lines. It has no loop, and it calls no other contract than the authenticator, by `STATICCALL`.

```solidity
contract Keystore is IKeystore {
    /// One slot: the config in the high 12 bytes, the authenticator in the low 20.
    struct Row {
        address authenticator;
        bytes12 config;
    }

    /// One slot: the number of full keys in the high 16 bytes, the number of all rows in the low 16.
    struct Count {
        uint128 all;
        uint128 full;
    }

    /// The account is the last key of every mapping, so every slot is keccak256(account || x).
    /// Validation does not read the counts.
    mapping(address account => Count) private _counts;
    /// Not used. It keeps the rows at mapping slot 2.
    uint256 private _unused;
    mapping(bytes32 id => mapping(address account => Row)) private _rows;

    function authenticate(address account, bytes32 hash, bytes calldata auth)
        external
        view
        returns (bytes32 id, bytes12 config)
    {
        // EIP-8141 reads a zero message as the hash of the current transaction, so a zero hash is refused here.
        if (hash == 0 || auth.length < 20) return (0, 0);
        return _lookUp(account, auth, abi.encodeCall(IAuthenticator.authenticate, (hash, auth[20:])));
    }

    function authenticateTransaction(address account, bytes calldata auth)
        external
        view
        returns (bytes32 id, bytes12 config)
    {
        if (auth.length < 20) return (0, 0);
        return _lookUp(account, auth, abi.encodeCall(IAuthenticator.authenticateTransaction, (auth[20:])));
    }

    function signer(address account, bytes32 id) external view returns (bytes12 config, address authenticator) {
        Row storage row = _rows[id][account];
        return (row.config, row.authenticator);
    }

    function signerCount(address account) external view returns (uint256 all, uint256 full) {
        Count storage count = _counts[account];
        return (count.all, count.full);
    }

    function addSigner(bytes32 id, bytes12 config, address authenticator) external {
        require(id != 0 && authenticator != address(0), InvalidKey(authenticator, id));
        Row storage row = _rows[id][msg.sender];
        require(row.authenticator == address(0), DuplicateSigner(id));
        Count storage count = _counts[msg.sender];
        if (config == 0) {
            ++count.full;
        } else {
            // The first row of an account is a full key.
            require(count.full != 0, NoFullKey());
        }
        ++count.all;
        row.authenticator = authenticator;
        row.config = config;
        emit SignerAdded(msg.sender, id, authenticator, config);
    }

    function removeSigner(bytes32 id) external {
        Row storage row = _rows[id][msg.sender];
        (address authenticator, bytes12 config) = (row.authenticator, row.config);
        require(authenticator != address(0), UnknownSigner(id));
        Count storage count = _counts[msg.sender];
        if (config == 0) {
            // The last full key stays.
            require(count.full > 1, NoFullKey());
            --count.full;
        }
        --count.all;
        delete _rows[id][msg.sender];
        emit SignerRemoved(msg.sender, id, authenticator, config);
    }

    /// Asks the authenticator that `auth` names for the id of the key, and reads the account's row for it.
    function _lookUp(address account, bytes calldata auth, bytes memory question)
        private
        view
        returns (bytes32 id, bytes12 config)
    {
        address authenticator = address(bytes20(auth[:20]));
        id = _word(authenticator, question);
        Row storage row = _rows[id][account];
        // The authenticator vouches only for the rows that name it.
        if (id == 0 || row.authenticator != authenticator) return (0, 0);
        config = row.config;
    }

    /// The one word that a static call answers. Zero if the call fails or answers anything else.
    /// Only the first word of an answer is copied, so a long answer costs the Keystore nothing.
    function _word(address target, bytes memory input) private view returns (bytes32 word) {
        assembly ("memory-safe") {
            // A gas limit above what is left gives the call all but one 64th of the gas.
            let ok := staticcall(not(0), target, add(input, 0x20), mload(input), 0, 0x20)
            if and(ok, eq(returndatasize(), 0x20)) { word := mload(0) }
        }
    }
}
```

### Example: an authenticator for leanSPHINCS

This contract is an example. It is not the canonical authenticator for leanSPHINCS. It works in frame transactions and outside of them, and both ways open the same row. The id of a key is the Keccak-256 hash of its 40 bytes. `data` has one of two forms:

- **The key, 40 bytes.** The signature is in a proof frame, and the protocol's `LEANSPHINCS_VERIFIER` has checked it. `authenticateTransaction` takes only this form.
- **The key and the signature, 6,812 bytes.** The contract has the signature checked in the EVM, by the verifier contract of the `ethereum/lean-sphincs` repository. This works in every transaction and in a call that is only simulated.

leanSPHINCS signs messages of 40 bytes. For a hash the message is the hash followed by 8 zero bytes, in both forms.

```solidity
interface ILeanSphincs {
    function verify(bytes calldata pk, bytes calldata message, bytes calldata sig) external pure returns (bool);
}

contract LeanSphincsAuthenticator is IAuthenticator {
    /// LEANSPHINCS_VERIFIER of EIP-8141.
    address private constant PROTOCOL_VERIFIER = address(0x81a3);
    uint256 private constant KEY_LENGTH = 40;
    uint256 private constant SIGNATURE_LENGTH = 6772;
    /// The gas of one call to the claim reader. In a transaction without frames the call halts and uses all of it.
    uint256 private constant CLAIM_GAS = 2000;

    /// The claim reader.
    address private immutable _claims;
    /// The leanSPHINCS verifier that runs in the EVM.
    ILeanSphincs private immutable _verifier;

    constructor(address claims, ILeanSphincs verifier) {
        _claims = claims;
        _verifier = verifier;
    }

    function authenticate(bytes32 hash, bytes calldata data) external view returns (bytes32 id) {
        if (data.length < KEY_LENGTH) return 0;
        bytes calldata key = data[:KEY_LENGTH];
        bytes memory message = abi.encodePacked(hash, bytes8(0));
        bool signed;
        if (data.length == KEY_LENGTH) {
            // The signature is in a proof frame.
            signed = _proven(key, message);
        } else if (data.length == KEY_LENGTH + SIGNATURE_LENGTH) {
            // The signature is in `data`.
            signed = _verifier.verify(key, message, data[KEY_LENGTH:]);
        }
        if (signed) id = keccak256(key);
    }

    function authenticateTransaction(bytes calldata data) external view returns (bytes32 id) {
        // A message of 40 zero bytes stands for the hash of the transaction.
        if (data.length == KEY_LENGTH && _proven(data, new bytes(40))) id = keccak256(data);
    }

    /// Whether a proof frame of this transaction proves that `key` signed `message`. A call that fails is no claim.
    function _proven(bytes calldata key, bytes memory message) private view returns (bool) {
        (bool ok, bytes memory answer) =
            _claims.staticcall{gas: CLAIM_GAS}(abi.encodePacked(PROTOCOL_VERIFIER, uint8(40), uint8(40), key, message));
        return ok && answer.length == 32 && uint256(bytes32(answer)) == 1;
    }
}
```

### Claim reader

The claim reader holds the `HASCLAIM` instruction for authenticators that are written in Solidity, which cannot emit it. Its input is `verifier (20 bytes) || claim`. Its answer is one word: 1 if a proof frame of the current transaction proves the claim, and 0 otherwise. In a transaction without frames, and on a chain without EIP-8141, the call fails.

```yul
object "ClaimReader" {
    code {
        datacopy(0, dataoffset("runtime"), datasize("runtime"))
        return(0, datasize("runtime"))
    }
    object "runtime" {
        code {
            if lt(calldatasize(), 20) { revert(0, 0) }
            let length := sub(calldatasize(), 20)
            calldatacopy(32, 20, length)
            // HASCLAIM(verifier, offset, length), instruction 0xb4 of EIP-8141.
            mstore(0, verbatim_3i_1o(hex"b4", shr(96, calldataload(0)), 32, length))
            return(0, 32)
        }
    }
}
```

### Example: a multi-signature authenticator

This contract is an example as well. It accepts a group of keys when enough of them have signed. To the Keystore the group is one key with one row. A member of the group is an id and the authenticator for it, and the id of the group is the hash of its threshold and its members. The members can have different key types, and a member can be another group.

`data` is `abi.encode(threshold, members, memberData)`. `memberData` has one entry for each member: the `data` that the member's authenticator expects, or nothing if the member did not sign. Another threshold or another list of members gives another id, and the account has no row for that id.

```solidity
contract MultisigAuthenticator is IAuthenticator {
    /// One key of the group: its id and the authenticator of its key type.
    struct Member {
        address authenticator;
        bytes32 id;
    }

    function authenticate(bytes32 hash, bytes calldata data) external view returns (bytes32 id) {
        return _group(data, false, hash);
    }

    function authenticateTransaction(bytes calldata data) external view returns (bytes32 id) {
        return _group(data, true, 0);
    }

    /// The id of the group in `data` if enough of its members signed, or zero.
    function _group(bytes calldata data, bool ofTransaction, bytes32 hash) private view returns (bytes32) {
        (uint256 threshold, Member[] memory members, bytes[] memory memberData) =
            abi.decode(data, (uint256, Member[], bytes[]));
        if (threshold == 0 || memberData.length != members.length) return 0;
        uint256 signed;
        bytes32 last;
        for (uint256 i; i < members.length; i++) {
            Member memory member = members[i];
            // The ids are in ascending order, so no key is in the list twice and counted twice.
            if (member.id <= last) return 0;
            last = member.id;
            // A member without data did not sign.
            if (memberData[i].length == 0) continue;
            IAuthenticator authenticator = IAuthenticator(member.authenticator);
            bytes32 signer = ofTransaction
                ? authenticator.authenticateTransaction(memberData[i])
                : authenticator.authenticate(hash, memberData[i]);
            if (signer == member.id) signed++;
        }
        return signed >= threshold ? keccak256(abi.encode(threshold, members)) : bytes32(0);
    }
}
```

This is where a row that names an authenticator helps with signature aggregation:

1. In a frame transaction each member signs in a proof frame of its own, and the verifier for its key type checks the signature.
2. The contract reads no signature. It asks the authenticator of each member, and that one asks for a claim with `HASCLAIM`.
3. A proof frame with a protocol verifier is built so that a later EIP can take the signature out of the transaction, once one proof for the whole block covers it. For leanSPHINCS that removes 6,772 bytes for each member that signs. The claim of 82 bytes stays, and the contract works as before.

A verifier contract could not do this. It can call only precompiles and cannot use `HASCLAIM`, so it would take the signatures of all members as its input and check each of them in the EVM. Every validator then needs those signatures to run the contract, so they stay in the transaction. With an authenticator the rule of the group is in a contract of its own, the signatures of all members can be aggregated, and the code of the account does not change.

Outside of a frame transaction the signatures are in `memberData`, each is checked in the EVM, and none of them is aggregated.

## Security Considerations

Needs discussion.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
