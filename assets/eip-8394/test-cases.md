# Test Cases

Implementations are expected to pass all tests in this file.

## Deployment and inhibition lifecycle

| Current `stored_excess` | Caller | Calldata | `msg.value` | Expected result |
| --- | --- | --- | --- | --- |
| `INHIBITOR` | Any non-system address | Empty (`b""`) | `0` | Revert (fee getter inhibited) |
| `INHIBITOR` | Any non-system address | Valid 2006-byte deposit | `>= principal + 1` | Revert (deposits inhibited) |
| `INHIBITOR` | `SYSTEM_ADDRESS` | Empty (`b""`) | `0` | `stored_excess` becomes `0`, returns `b""` |
| `0` | Any non-system address | Empty (`b""`) | `0` | Returns `uint256(1)` (32-byte big-endian) |
| `0` | Any non-system address | Empty (`b""`) | `1` | Revert (fee getter is non-payable) |
| Any | `SYSTEM_ADDRESS` | Empty (`b""`) or `0x01` | `1` | Revert (system call is non-payable) |
| Any non-inhibited | `SYSTEM_ADDRESS` | Non-empty (e.g. `0x01`) | `0` | Drains up to `MAX_DEPOSIT_REQUESTS_PER_BLOCK` (`64`), sets `stored_excess = INHIBITOR`, resets `count = 0` |
| `INHIBITOR` (queue non-empty) | `SYSTEM_ADDRESS` | Non-empty (e.g. `0x01`) | `0` | Drains up to `64` records, keeps `stored_excess = INHIBITOR`, resets `count = 0` |
| Any | Non-system address | Any length other than `0` or `2006` | `0` or `> 0` | Revert |

Tests should verify that:

- Immediately after deployment via the EIP-7997 factory, slot `0`
  (`stored_excess`) equals `INHIBITOR` and slots `1..3` equal `0`.
- During the activation block, user deposits and fee queries revert until the
  end-of-block system call clears `INHIBITOR` to `0`.
- User deposits succeed starting in the block immediately following activation.
- After an inhibiting system call (non-empty calldata), new user deposits and
  fee queries revert while repeated inhibiting system calls continue draining
  remaining queued records until `queue_head == queue_tail == 0`.

## Deposit amounts and fees

With `stored_excess != INHIBITOR`, a valid 2006-byte deposit with a valid
leanXMSS proof of possession, and current `fee = get_fee()`:

| `amount` (gwei) | `msg.value` (wei) | Expected result |
| --- | --- | --- |
| `MIN_DEPOSIT_AMOUNT - 1` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee` | Revert |
| `MIN_DEPOSIT_AMOUNT` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee - 1` | Revert |
| `MIN_DEPOSIT_AMOUNT` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee` | Accept, enqueue, emit 112-byte `LOG0` |
| `MIN_DEPOSIT_AMOUNT` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee + 1` | Accept, enqueue with credited `amount`, retain overpayment |
| `2**64 - 1` | `(2**64 - 1) * 1 gwei + fee` | Accept, enqueue, emit 112-byte `LOG0` |

Tests should also verify dynamic fee behavior:

- While `count <= TARGET_DEPOSIT_REQUESTS_PER_BLOCK` (`8`) and
  `stored_excess == 0`, `get_fee()` returns `MIN_REQUEST_FEE` (`1` wei).
- Within a single block, once `count > TARGET_DEPOSIT_REQUESTS_PER_BLOCK`,
  `get_fee()` reflects
  `effective_excess = stored_excess + (count - TARGET_DEPOSIT_REQUESTS_PER_BLOCK)`.
- At end-of-block system call with empty calldata, `stored_excess` updates to
  `max(0, stored_excess + count - TARGET_DEPOSIT_REQUESTS_PER_BLOCK)` and
  `count` resets to `0`.
- Empty blocks decay `stored_excess` by `TARGET_DEPOSIT_REQUESTS_PER_BLOCK` per
  block down to `0`.

## Proof-of-possession verification

With `stored_excess != INHIBITOR` and valid `amount` and `msg.value`:

| Case | Expected result |
| --- | --- |
| Valid `leanXMSS:n18:h32:w4v72T147` signature at leaf `0` over `(POP_DOMAIN, chain_id, pubkey, credential_metadata, withdrawal_credentials)` | Accept and enqueue |
| Same valid signature replayed with a different `amount >= MIN_DEPOSIT_AMOUNT` (top-up) | Accept and enqueue |
| Single bit flipped in `pubkey` | Revert |
| Single bit flipped in `credential_metadata` | Revert |
| Single bit flipped in `withdrawal_credentials` | Revert |
| Single bit flipped in `signature` (`rho`, any chain value, or any Merkle sibling) | Revert |
| Signature with non-zero `leaf_index` (e.g. `1`) | Revert |
| Signature generated for a different `chain_id` | Revert |
| Signature whose message-encoding digit sum `!= 147` | Revert |

## Queue draining and SSZ encoding

Tests should verify that:

- Dequeuing an empty queue returns `b""` and leaves `queue_head == queue_tail == 0`.
- Each enqueued record occupies four consecutive storage slots starting at
  `4 + queue_index * 4` with `amount` stored in big-endian and the trailing 16
  bytes of the fourth slot zeroed, and emits the exact 112-byte big-endian
  record via `LOG0`.
- Dequeuing `k` records (`1 <= k <= 64`) returns `112 * k` bytes matching the
  concatenation of SSZ-serialized `CredentialDepositRequest` containers in FIFO
  order, with `amount` converted to little-endian.
- When more than `MAX_DEPOSIT_REQUESTS_PER_BLOCK` records are queued (e.g., 66
  deposits), the first system call drains the oldest 64 and advances
  `queue_head` to 64 while leaving `queue_tail` at 66; the next system call
  drains the remaining 2 and resets both `queue_head` and `queue_tail` to `0`.
- Draining `64` records from cold storage succeeds comfortably within
  `SYSTEM_CALL_GAS_LIMIT` (`30_000_000` gas).

## Cross-layer behavior

Tests should also verify that:

- When the system call returns `b""`, the execution layer omits
  `CREDENTIAL_DEPOSIT_REQUEST_TYPE` from the block's EIP-7685 requests list.
- When the system call returns non-empty `request_data`, the execution layer
  includes `CREDENTIAL_DEPOSIT_REQUEST_TYPE + request_data` in strictly
  ascending `request_type` order alongside existing EIP-6110, EIP-7002, and
  EIP-7251 requests.
- Legacy EIP-6110 deposit contract transactions continue producing
  `DEPOSIT_REQUEST_TYPE` (`0x00`) requests and `ExecutionRequests.deposits`
  unchanged.
- A block is invalid if the contract is absent, has mismatched runtime bytecode,
  or if the end-of-block system call fails.
- In standalone activation without a consensus-layer scheme EIP,
  `process_credential_deposit_request` leaves `BeaconState` unchanged.
