// SPDX-License-Identifier: CC0-1.0
pragma solidity ^0.8.0;

/// @notice Reference implementation of the EIP-8394 fixed-size post-quantum
///         validator deposit request contract.
///         Uses raw calldata dispatch (no Solidity ABI) matching EIP-7002,
///         EIP-7251, EIP-8282, and EIP-8483.
contract CredentialDepositContract {
    address internal constant SYSTEM_ADDRESS =
        0xffffFFFfFFffffffffffffffFfFFFfffFFFfFFfE;

    uint256 internal constant EXCESS_STORAGE_SLOT = 0;
    uint256 internal constant COUNT_STORAGE_SLOT = 1;
    uint256 internal constant QUEUE_HEAD_STORAGE_SLOT = 2;
    uint256 internal constant QUEUE_TAIL_STORAGE_SLOT = 3;
    uint256 internal constant QUEUE_STORAGE_OFFSET = 4;

    uint256 internal constant MAX_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK = 64;
    uint256 internal constant TARGET_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK = 8;
    uint256 internal constant MIN_REQUEST_FEE = 1;
    uint256 internal constant REQUEST_FEE_UPDATE_FRACTION = 17;
    uint256 internal constant INHIBITOR =
        0xffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff;

    uint256 internal constant MIN_CREDENTIAL_DEPOSIT_AMOUNT = 1_000_000_000; // 1 ETH in gwei

    // Calldata layouts:
    //   1) PoP-verified deposit (2006 bytes, is_topup = 0x00):
    //        [0:36]     pubkey (36-byte leanXMSS public key: root[0:18] || param[18:36])
    //        [36:72]    credential_metadata (36 bytes, e.g., VRF data)
    //        [72:104]   withdrawal_credentials (32 bytes)
    //        [104:112]  amount (big-endian uint64, in gwei)
    //        [112:2006] signature (1894-byte leanXMSS proof of possession at any leaf)
    //   2) Signature-less top-up (44 bytes, is_topup = 0x01):
    //        [0:36]     pubkey (36-byte leanXMSS public key)
    //        [36:44]    amount (big-endian uint64, in gwei)
    //
    // Queued & dequeued record size: 113 bytes (4 storage slots):
    //   [0:36]   pubkey
    //   [36:72]  credential_metadata (zeroed for top-ups)
    //   [72:104] withdrawal_credentials (zeroed for top-ups)
    //   [104:112] amount (big-endian in storage & LOG0; little-endian in system output)
    //   [112]    is_topup (0x00 = PoP-verified deposit, 0x01 = signature-less top-up)
    uint256 internal constant RECORD_SIZE = 113;
    uint256 internal constant SLOTS_PER_RECORD = 4;
    uint256 internal constant SIGNATURE_SIZE = 1894;
    uint256 internal constant DEPOSIT_CALLDATA_SIZE = 112 + SIGNATURE_SIZE; // 2006
    uint256 internal constant TOPUP_CALLDATA_SIZE = 44;

    bytes32 internal constant POP_DOMAIN =
        keccak256("leanXMSS deposit proof of possession v1");

    // leanXMSS:n18:h32:w4v72T147 parameters (matching EIP-8483)
    uint256 internal constant XMSS_N = 18;
    uint256 internal constant XMSS_H = 32;
    uint256 internal constant XMSS_V = 72;
    uint256 internal constant XMSS_T = 147;
    uint256 internal constant XMSS_DOMAIN_PREFIX =
        0x001a6c65616e584d53533a6e31383a6833323a773476373254313437; // \x00\x1aleanXMSS:n18:h32:w4v72T147 (28 bytes)

    constructor() {
        assembly {
            sstore(EXCESS_STORAGE_SLOT, INHIBITOR)
        }
    }

    // Intentionally omits receive() (triggering solc warning 3628) so empty-calldata
    // calls from SYSTEM_ADDRESS and fee queries route through fallback().
    fallback() external payable {
        if (msg.sender == SYSTEM_ADDRESS) {
            if (msg.value != 0) {
                revert();
            }
            bytes memory out = _systemCall(msg.data.length != 0);
            assembly {
                return(add(out, 32), mload(out))
            }
        }

        uint256 excess;
        assembly {
            excess := sload(EXCESS_STORAGE_SLOT)
        }
        if (excess == INHIBITOR) {
            revert();
        }

        if (msg.data.length == 0) {
            if (msg.value != 0) {
                revert();
            }
            uint256 fee = _getFee(excess);
            assembly {
                mstore(0, fee)
                return(0, 32)
            }
        }

        if (msg.data.length == DEPOSIT_CALLDATA_SIZE) {
            _addDeposit(excess);
            return;
        }

        if (msg.data.length == TOPUP_CALLDATA_SIZE) {
            _addTopUp(excess);
            return;
        }

        revert();
    }

    function _getFee(uint256 excess) internal view returns (uint256) {
        uint256 currentCount;
        assembly {
            currentCount := sload(COUNT_STORAGE_SLOT)
        }
        uint256 effectiveExcess = excess;
        if (currentCount > TARGET_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK) {
            effectiveExcess +=
                currentCount - TARGET_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK;
        }
        return _fakeExponential(
            MIN_REQUEST_FEE, effectiveExcess, REQUEST_FEE_UPDATE_FRACTION
        );
    }

    function _addDeposit(uint256 excess) internal {
        uint64 amount;
        assembly {
            amount := shr(192, calldataload(104))
        }
        if (amount < MIN_CREDENTIAL_DEPOSIT_AMOUNT) {
            revert();
        }

        uint256 fee = _getFee(excess);
        uint256 principal = uint256(amount) * 1 gwei;
        if (msg.value < fee || msg.value - fee < principal) {
            revert();
        }

        if (!_verifyProofOfPossession()) {
            revert();
        }

        assembly {
            let currentCount := sload(COUNT_STORAGE_SLOT)
            sstore(COUNT_STORAGE_SLOT, add(currentCount, 1))

            let tail := sload(QUEUE_TAIL_STORAGE_SLOT)
            let slot := add(QUEUE_STORAGE_OFFSET, mul(tail, SLOTS_PER_RECORD))

            // Store the 113-byte record across 4 storage slots (big-endian amount, is_topup = 0x00)
            sstore(slot, calldataload(0))
            sstore(add(slot, 1), calldataload(32))
            sstore(add(slot, 2), calldataload(64))
            // Bytes [96:112] left-aligned; byte [112] (is_topup = 0x00) and trailing 15 bytes are zero
            sstore(add(slot, 3), shl(128, shr(128, calldataload(96))))

            // Emit the exact 113-byte record as an anonymous log (LOG0)
            let ptr := mload(0x40)
            calldatacopy(ptr, 0, 112)
            mstore8(add(ptr, 112), 0)
            log0(ptr, RECORD_SIZE)

            sstore(QUEUE_TAIL_STORAGE_SLOT, add(tail, 1))
        }
    }

    function _addTopUp(uint256 excess) internal {
        uint64 amount;
        assembly {
            amount := shr(192, calldataload(36))
        }
        if (amount < MIN_CREDENTIAL_DEPOSIT_AMOUNT) {
            revert();
        }

        uint256 fee = _getFee(excess);
        uint256 principal = uint256(amount) * 1 gwei;
        if (msg.value < fee || msg.value - fee < principal) {
            revert();
        }

        assembly {
            let currentCount := sload(COUNT_STORAGE_SLOT)
            sstore(COUNT_STORAGE_SLOT, add(currentCount, 1))

            let tail := sload(QUEUE_TAIL_STORAGE_SLOT)
            let slot := add(QUEUE_STORAGE_OFFSET, mul(tail, SLOTS_PER_RECORD))

            // Store the 113-byte top-up record across 4 storage slots:
            //   [0:36]   pubkey
            //   [36:104] zeros (credential_metadata and withdrawal_credentials)
            //   [104:112] amount_be
            //   [112]    is_topup = 0x01
            let w0 := calldataload(0)
            let w1 := shl(224, shr(224, calldataload(32)))
            let w3 := or(shl(128, amount), shl(120, 1))

            sstore(slot, w0)
            sstore(add(slot, 1), w1)
            sstore(add(slot, 2), 0)
            sstore(add(slot, 3), w3)

            // Emit the exact 113-byte record as an anonymous log (LOG0)
            let ptr := mload(0x40)
            mstore(ptr, w0)
            mstore(add(ptr, 32), w1)
            mstore(add(ptr, 64), 0)
            mstore(add(ptr, 96), w3)
            log0(ptr, RECORD_SIZE)

            sstore(QUEUE_TAIL_STORAGE_SLOT, add(tail, 1))
        }
    }

    /// @dev Verifies a leanXMSS:n18:h32:w4v72T147 proof of possession at any leaf index
    ///      over message = keccak256(POP_DOMAIN || chain_id_be32 || calldata[0:104]) || 0x00000000.
    function _verifyProofOfPossession() internal view returns (bool) {
        // Signature sits at calldata[112:2006]:
        //   [112:116]   leaf_index (uint32 little-endian)
        //   [116:134]   rho (18 bytes)
        //   [134:1430]  72 chain values * 18 bytes = 1296 bytes
        //   [1430:2006] 32 Merkle siblings * 18 bytes = 576 bytes
        uint32 leafIndex;
        assembly {
            let raw := calldataload(112)
            leafIndex := or(
                or(shl(24, byte(3, raw)), shl(16, byte(2, raw))),
                or(shl(8, byte(1, raw)), byte(0, raw))
            )
        }

        // Compute 32-byte message hash (padded with 4 zero bytes to 36 bytes in encoding)
        bytes32 popDomain = POP_DOMAIN;
        bytes32 msgHash;
        assembly {
            let ptr := mload(0x40)
            mstore(ptr, popDomain)
            mstore(add(ptr, 32), chainid())
            calldatacopy(add(ptr, 64), 0, 104) // pubkey (36) || credential_metadata (36) || withdrawal_credentials (32)
            msgHash := keccak256(ptr, 168)
        }

        // Extract pubkey = root (18 bytes at [0:18]) || param (18 bytes at [18:36])
        // Left-aligned in 32-byte words with low 14 bytes zeroed.
        bytes32 root;
        bytes32 param;
        bytes32 rho;
        assembly {
            let mask18 := shl(112, sub(shl(144, 1), 1))
            root := and(calldataload(0), mask18)
            param := and(calldataload(18), mask18)
            rho := and(calldataload(116), mask18)
        }

        // Encode message to 72 base-4 digits:
        // keccak256(rho[18] || param[18] || root[18] || 0x00 || 0x1a || "leanXMSS:n18:h32:w4v72T147" || msgHash[32] || 0x00000000 || leaf_index_be[4])
        // Total length: 18 + 18 + 18 + 28 + 32 + 4 + 4 = 122 bytes (0x7a).
        bytes32 digest;
        assembly {
            let ptr := mload(0x40)
            mstore(ptr, rho)
            mstore(add(ptr, 18), param)
            mstore(add(ptr, 36), root)
            // Store 28-byte prefix left-aligned at ptr + 54
            mstore(add(ptr, 54), shl(32, XMSS_DOMAIN_PREFIX))
            mstore(add(ptr, 82), msgHash)
            // 4 zero bytes of message padding followed by 4-byte big-endian leafIndex
            mstore(add(ptr, 114), shl(192, leafIndex))
            digest := keccak256(ptr, 122)
        }

        // Verify target sum of the 72 base-4 digits in the top 18 bytes of digest equals T = 147
        uint256 digitSum = 0;
        for (uint256 i = 0; i < XMSS_V; i++) {
            uint256 b = uint8(digest[i >> 2]);
            uint256 shift = (3 - (i & 3)) * 2;
            digitSum += (b >> shift) & 3;
        }
        if (digitSum != XMSS_T) {
            return false;
        }

        // Evaluate all 72 hash chains to their tips and compute leaf hash.
        // Leaf hash input (1336 bytes = 40-byte tweak + 72 * 18 bytes):
        //   tweak: param[18] || 0x00[9] || 0x01 || leaf_index_be[4] || 0x00[8]
        bytes32 node;
        assembly {
            let leafBuf := mload(0x40)
            let chainBuf := add(leafBuf, 1376) // scratch buffer of 58 bytes (past leafBuf + 1350)
            let mask18 := shl(112, sub(shl(144, 1), 1))
            let paramWithLeaf := or(param, leafIndex)

            // Initialize leaf tweak (domain = 1 at byte 27, leaf_index_be at bytes 28..31)
            mstore(leafBuf, or(paramWithLeaf, 0x0100000000))
            mstore(add(leafBuf, 32), 0)

            // Initialize chain tweak prefix: param[18] || 0x00[10] || leaf_index_be[4]
            mstore(chainBuf, paramWithLeaf)
            mstore(add(chainBuf, 32), 0)

            for { let i := 0 } lt(i, XMSS_V) { i := add(i, 1) } {
                let dByte := byte(shr(2, i), digest)
                let shift := mul(sub(3, and(i, 3)), 2)
                let digit := and(shr(shift, dByte), 3)

                let val := and(calldataload(add(134, mul(i, XMSS_N))), mask18)
                for { let step := digit } lt(step, 3) { step := add(step, 1) } {
                    mstore8(add(chainBuf, 35), i)
                    mstore8(add(chainBuf, 39), step)
                    mstore(add(chainBuf, 40), val)
                    val := and(keccak256(chainBuf, 58), mask18)
                }
                mstore(add(add(leafBuf, 40), mul(i, XMSS_N)), val)
            }

            // Leaf hash over 40 + 72 * 18 = 1336 bytes
            node := and(keccak256(leafBuf, 1336), mask18)

            // Walk Merkle auth path for h = 32 levels
            // Tree node input (76 bytes):
            //   param[18] || 0x00[9] || 0x02 || 0x00[4] || level_be[4] || pos_be[4] || left[18] || right[18]
            let treeBuf := leafBuf
            mstore(treeBuf, or(param, 0x0200000000))

            let idx := leafIndex
            for { let level := 1 } lt(level, 33) { level := add(level, 1) } {
                let pos := shr(1, idx)
                mstore(add(treeBuf, 32), or(shl(224, level), shl(192, pos)))
                let sibOffset := add(1430, mul(sub(level, 1), XMSS_N))
                switch and(idx, 1)
                case 0 {
                    // node is left child [40..58), sibling is right child [58..76)
                    mstore(add(treeBuf, 40), node)
                    calldatacopy(add(treeBuf, 58), sibOffset, XMSS_N)
                }
                default {
                    // sibling is left child [40..58), node is right child [58..76)
                    mstore(add(treeBuf, 58), node)
                    calldatacopy(add(treeBuf, 40), sibOffset, XMSS_N)
                }
                node := and(keccak256(treeBuf, 76), mask18)
                idx := pos
            }
        }

        return node == root;
    }

    function _systemCall(bool inhibit) internal returns (bytes memory output) {
        uint256 head;
        uint256 tail;
        uint256 excess;
        uint256 currentCount;
        assembly {
            head := sload(QUEUE_HEAD_STORAGE_SLOT)
            tail := sload(QUEUE_TAIL_STORAGE_SLOT)
            excess := sload(EXCESS_STORAGE_SLOT)
            currentCount := sload(COUNT_STORAGE_SLOT)
        }

        uint256 available = tail - head;
        uint256 drainCount = available
            < MAX_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK
            ? available
            : MAX_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK;

        output = new bytes(drainCount * RECORD_SIZE);

        if (drainCount > 0) {
            assembly {
                let dst := add(output, 32)
                for { let i := 0 } lt(i, drainCount) { i := add(i, 1) } {
                    let slot := add(
                        QUEUE_STORAGE_OFFSET, mul(add(head, i), SLOTS_PER_RECORD)
                    )
                    mstore(dst, sload(slot))
                    mstore(add(dst, 32), sload(add(slot, 1)))
                    let w2 := sload(add(slot, 2))
                    mstore(add(dst, 64), w2)

                    let w3 := sload(add(slot, 3))
                    // Bytes [0:8] of w3 are withdrawal_credentials[24:32];
                    // bytes [8:16] (bits 128..191) are big-endian uint64 amount;
                    // byte [16] (bits 120..127) is is_topup (0x00 or 0x01).
                    let amtBe := and(shr(128, w3), 0xffffffffffffffff)
                    let amtLe := or(
                        shl(56, and(amtBe, 0xff)),
                        or(
                            shl(40, and(amtBe, 0xff00)),
                            or(
                                shl(24, and(amtBe, 0xff0000)),
                                or(
                                    shl(8, and(amtBe, 0xff000000)),
                                    or(
                                        shr(8, and(amtBe, 0xff00000000)),
                                        or(
                                            shr(24, and(amtBe, 0xff0000000000)),
                                            or(
                                                shr(
                                                    40,
                                                    and(
                                                        amtBe, 0xff000000000000
                                                    )
                                                ),
                                                shr(56, amtBe)
                                            )
                                        )
                                    )
                                )
                            )
                        )
                    )
                    // Write [dst+80, dst+112) and [dst+112] without exceeding RECORD_SIZE (113)
                    let outW3 := or(
                        and(w3, 0xffffffffffffffff000000000000000000000000000000000000000000000000),
                        shl(128, amtLe)
                    )
                    mstore(add(dst, 80), or(shl(128, w2), shr(128, outW3)))
                    mstore8(add(dst, 112), byte(16, w3))
                    dst := add(dst, RECORD_SIZE)
                }
            }

            uint256 newHead = head + drainCount;
            assembly {
                if eq(newHead, tail) {
                    sstore(QUEUE_HEAD_STORAGE_SLOT, 0)
                    sstore(QUEUE_TAIL_STORAGE_SLOT, 0)
                }
                if iszero(eq(newHead, tail)) {
                    sstore(QUEUE_HEAD_STORAGE_SLOT, newHead)
                }
            }
        }

        uint256 newExcess;
        if (inhibit) {
            newExcess = INHIBITOR;
        } else if (excess == INHIBITOR) {
            newExcess = 0;
        } else {
            uint256 total = excess + currentCount;
            if (total > TARGET_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK) {
                newExcess =
                    total - TARGET_CREDENTIAL_DEPOSIT_REQUESTS_PER_BLOCK;
            } else {
                newExcess = 0;
            }
        }

        assembly {
            sstore(EXCESS_STORAGE_SLOT, newExcess)
            sstore(COUNT_STORAGE_SLOT, 0)
        }
    }

    function _fakeExponential(
        uint256 factor,
        uint256 numerator,
        uint256 denominator
    ) internal pure returns (uint256) {
        uint256 i = 1;
        uint256 output = 0;
        uint256 numeratorAccum = factor * denominator;
        while (numeratorAccum > 0) {
            output += numeratorAccum;
            numeratorAccum = (numeratorAccum * numerator) / (denominator * i);
            i += 1;
        }
        return output / denominator;
    }
}
