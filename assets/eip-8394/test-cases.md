# Test Cases

Implementations are expected to pass all tests in this file.

## Deployment and inhibition lifecycle

| Current `stored_excess` | Caller | Calldata | `msg.value` | Expected result |
| --- | --- | --- | --- | --- |
| `INHIBITOR` | Any non-system address | Empty (`b""`) | `0` | Revert (fee getter inhibited) |
| `INHIBITOR` | Any non-system address | Valid `deposit(...)` | `>= principal + 1` | Revert (deposits inhibited) |
| `INHIBITOR` | `SYSTEM_ADDRESS` | Empty (`b""`) | `0` | `stored_excess` becomes `0`, returns `b""` |
| `0` | Any non-system address | Empty (`b""`) | `0` | Returns `uint256(1)` (32-byte big-endian) |
| `0` | Any non-system address | Empty (`b""`) | `1` | Revert (fee getter is non-payable) |
| Any | `SYSTEM_ADDRESS` | Empty (`b""`) or `0x01` | `1` | Revert (system call is non-payable) |
| Any non-inhibited | `SYSTEM_ADDRESS` | Non-empty (e.g. `0x01`) | `0` | Drains up to `MAX_DEPOSIT_REQUESTS_PER_BLOCK`, sets `stored_excess = INHIBITOR`, resets `count = 0` |
| `INHIBITOR` (queue non-empty) | `SYSTEM_ADDRESS` | Non-empty (e.g. `0x01`) | `0` | Drains up to `MAX_DEPOSIT_REQUESTS_PER_BLOCK`, keeps `stored_excess = INHIBITOR`, resets `count = 0` |
| Any | Non-system address | Unrecognized calldata | `0` | Revert |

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

With `stored_excess != INHIBITOR`, valid field lengths, and current `fee = get_fee()`:

| `amount` (gwei) | `msg.value` (wei) | Expected result |
| --- | --- | --- |
| `MIN_DEPOSIT_AMOUNT - 1` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee` | Revert |
| `MIN_DEPOSIT_AMOUNT` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee - 1` | Revert |
| `MIN_DEPOSIT_AMOUNT` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee` | Accept, enqueue, and emit event |
| `MIN_DEPOSIT_AMOUNT` | `MIN_DEPOSIT_AMOUNT * 1 gwei + fee + 1` | Accept, enqueue with credited `amount`, retain overpayment |
| `2**64 - 1` | `(2**64 - 1) * 1 gwei + fee` | Accept, enqueue, and emit event |

Tests should also verify dynamic fee behavior:

- While `count <= TARGET_DEPOSIT_REQUESTS_PER_BLOCK` and `stored_excess == 0`,
  `get_fee()` returns `MIN_REQUEST_FEE` (`1` wei).
- Within a single block, once `count > TARGET_DEPOSIT_REQUESTS_PER_BLOCK`,
  `get_fee()` reflects `effective_excess = stored_excess + (count - TARGET_DEPOSIT_REQUESTS_PER_BLOCK)`.
- At end-of-block system call with empty calldata, `stored_excess` updates to
  `max(0, stored_excess + count - TARGET_DEPOSIT_REQUESTS_PER_BLOCK)` and
  `count` resets to `0`.
- Empty blocks decay `stored_excess` by `TARGET_DEPOSIT_REQUESTS_PER_BLOCK` per
  block down to `0`.

## Field length caps

With `stored_excess != INHIBITOR` and valid `amount` and `msg.value`:

| `len(pubkey)` | `len(credential_metadata)` | Expected result |
| ---: | ---: | --- |
| `0` | `0` | Accept and enqueue |
| `8192` | `8192` | Accept and enqueue complete fields |
| `8193` | `0` | Revert |
| `0` | `8193` | Revert |

## Queue draining and SSZ encoding

Tests should verify that:

- Dequeuing an empty queue returns `b""` and leaves `queue_head == queue_tail == 0`.
- Each enqueued record matches the canonical SSZ encoding of
  `CredentialDepositRequest` (`uint32(48)` LE || `withdrawal_credentials` ||
  `uint64(amount)` LE || `uint32(48 + len(pubkey))` LE || `pubkey` ||
  `credential_metadata`).
- Dequeuing `k` records (`1 <= k <= MAX_DEPOSIT_REQUESTS_PER_BLOCK`) returns
  the canonical SSZ encoding of `CredentialDepositRequests` (`k` little-endian
  `uint32` offsets followed by the `k` concatenated records in FIFO order),
  matching Python SSZ deserialization round-trips for variable field lengths
  (including non-32-byte-aligned lengths and zero-length fields).
- When more than `MAX_DEPOSIT_REQUESTS_PER_BLOCK` records are queued (e.g., 18
  deposits), the first system call drains the oldest 16 and advances
  `queue_head` to 16 while leaving `queue_tail` at 18; the next system call
  drains the remaining 2 and resets both `queue_head` and `queue_tail` to `0`.
- Draining `MAX_DEPOSIT_REQUESTS_PER_BLOCK` maximum-sized records (`8192`-byte
  `pubkey` and `8192`-byte `credential_metadata` each) from cold storage
  succeeds within `SYSTEM_CALL_GAS_LIMIT` (`30_000_000` gas).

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
- In standalone activation without a scheme EIP,
  `process_credential_deposit_request` leaves `BeaconState` unchanged.
