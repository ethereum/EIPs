// SPDX-License-Identifier: CC0-1.0
pragma solidity ^0.8.0;

contract CredentialDepositContract {
    address internal constant SYSTEM_ADDRESS =
        0xffffFFFfFFffffffffffffffFfFFFfffFFFfFFfE;

    uint256 internal constant MAX_DEPOSIT_REQUESTS_PER_BLOCK = 16;
    uint256 internal constant TARGET_DEPOSIT_REQUESTS_PER_BLOCK = 2;
    uint256 internal constant MIN_REQUEST_FEE = 1;
    uint256 internal constant REQUEST_FEE_UPDATE_FRACTION = 17;
    uint256 internal constant INHIBITOR = type(uint256).max;

    uint256 internal constant MIN_DEPOSIT_AMOUNT = 1_000_000_000;
    uint256 internal constant MAX_PUBKEY_LENGTH = 8192;
    uint256 internal constant MAX_CREDENTIAL_METADATA_LENGTH = 8192;

    // Storage layout matches EIP-7002 / EIP-7251 / EIP-8282 for slots 0..3:
    // slot 0: storedExcess
    // slot 1: count
    // slot 2: queueHead
    // slot 3: queueTail
    // slot 4: queue mapping base slot
    uint256 private storedExcess;
    uint256 private count;
    uint256 private queueHead;
    uint256 private queueTail;
    mapping(uint256 => bytes) private queue;

    event CredentialDepositEvent(
        bytes pubkey,
        bytes32 withdrawal_credentials,
        uint64 amount,
        bytes credential_metadata
    );

    error DepositsInhibited();
    error InvalidAmount();
    error InvalidLength();
    error InvalidCall();

    constructor() {
        storedExcess = INHIBITOR;
    }

    function deposit(
        bytes calldata pubkey,
        bytes32 withdrawal_credentials,
        uint64 amount,
        bytes calldata credential_metadata
    ) external payable {
        if (msg.sender == SYSTEM_ADDRESS) {
            revert InvalidCall();
        }

        if (storedExcess == INHIBITOR) {
            revert DepositsInhibited();
        }

        if (
            pubkey.length > MAX_PUBKEY_LENGTH
                || credential_metadata.length
                    > MAX_CREDENTIAL_METADATA_LENGTH
        ) {
            revert InvalidLength();
        }

        if (amount < MIN_DEPOSIT_AMOUNT) {
            revert InvalidAmount();
        }

        uint256 fee = _getFee();
        uint256 principal = uint256(amount) * 1 gwei;
        if (msg.value < fee || msg.value - fee < principal) {
            revert InvalidAmount();
        }

        uint32 metadataOffset = uint32(48 + pubkey.length);
        bytes memory record = abi.encodePacked(
            _toLittleEndian32(48),
            withdrawal_credentials,
            _toLittleEndian64(amount),
            _toLittleEndian32(metadataOffset),
            pubkey,
            credential_metadata
        );

        uint256 tail = queueTail;
        queue[tail] = record;
        queueTail = tail + 1;
        count += 1;

        emit CredentialDepositEvent(
            pubkey, withdrawal_credentials, amount, credential_metadata
        );
    }

    fallback(bytes calldata input) external returns (bytes memory) {
        if (msg.sender == SYSTEM_ADDRESS) {
            return _systemCall(input.length != 0);
        }

        if (input.length == 0) {
            if (storedExcess == INHIBITOR) {
                revert DepositsInhibited();
            }
            return abi.encode(_getFee());
        }

        revert InvalidCall();
    }

    function _getFee() internal view returns (uint256) {
        uint256 effectiveExcess = storedExcess;
        uint256 currentCount = count;
        if (currentCount > TARGET_DEPOSIT_REQUESTS_PER_BLOCK) {
            effectiveExcess += currentCount - TARGET_DEPOSIT_REQUESTS_PER_BLOCK;
        }
        return _fakeExponential(
            MIN_REQUEST_FEE, effectiveExcess, REQUEST_FEE_UPDATE_FRACTION
        );
    }

    function _systemCall(bool inhibit) internal returns (bytes memory) {
        uint256 head = queueHead;
        uint256 tail = queueTail;
        uint256 available = tail - head;
        uint256 drainCount = available < MAX_DEPOSIT_REQUESTS_PER_BLOCK
            ? available
            : MAX_DEPOSIT_REQUESTS_PER_BLOCK;

        bytes memory output;
        if (drainCount > 0) {
            bytes[] memory records = new bytes[](drainCount);
            uint256 totalPayloadLen = 0;

            for (uint256 i = 0; i < drainCount; i++) {
                bytes memory rec = queue[head + i];
                records[i] = rec;
                totalPayloadLen += rec.length;
            }

            uint256 headerLen = drainCount * 4;
            output = new bytes(headerLen + totalPayloadLen);

            uint32 currentOffset = uint32(headerLen);
            for (uint256 i = 0; i < drainCount; i++) {
                bytes4 offsetLe = _toLittleEndian32(currentOffset);
                uint256 headerPos = i * 4;
                assembly {
                    let dst := add(add(output, 32), headerPos)
                    mstore8(dst, byte(0, offsetLe))
                    mstore8(add(dst, 1), byte(1, offsetLe))
                    mstore8(add(dst, 2), byte(2, offsetLe))
                    mstore8(add(dst, 3), byte(3, offsetLe))
                }

                bytes memory rec = records[i];
                uint256 recLen = rec.length;
                uint256 bodyPos = currentOffset;
                assembly {
                    let src := add(rec, 32)
                    let dst := add(add(output, 32), bodyPos)
                    let fullWords := and(recLen, not(31))
                    for { let j := 0 } lt(j, fullWords) { j := add(j, 32) } {
                        mstore(add(dst, j), mload(add(src, j)))
                    }
                    for { let j := fullWords } lt(j, recLen) { j := add(j, 1) } {
                        mstore8(add(dst, j), byte(0, mload(add(src, j))))
                    }
                }
                currentOffset += uint32(recLen);
            }

            if (head + drainCount == tail) {
                queueHead = 0;
                queueTail = 0;
            } else {
                queueHead = head + drainCount;
            }
        }

        if (inhibit) {
            storedExcess = INHIBITOR;
        } else if (storedExcess == INHIBITOR) {
            storedExcess = 0;
        } else {
            uint256 newExcess = storedExcess + count;
            if (newExcess > TARGET_DEPOSIT_REQUESTS_PER_BLOCK) {
                storedExcess = newExcess - TARGET_DEPOSIT_REQUESTS_PER_BLOCK;
            } else {
                storedExcess = 0;
            }
        }

        count = 0;
        return output;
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

    function _toLittleEndian32(uint32 x) internal pure returns (bytes4) {
        return bytes4(
            ((x & 0x000000ff) << 24) | ((x & 0x0000ff00) << 8)
                | ((x & 0x00ff0000) >> 8) | ((x & 0xff000000) >> 24)
        );
    }

    function _toLittleEndian64(uint64 x) internal pure returns (bytes8) {
        uint64 v = ((x & 0x00000000ffffffff) << 32)
            | ((x & 0xffffffff00000000) >> 32);
        v = ((v & 0x0000ffff0000ffff) << 16)
            | ((v & 0xffff0000ffff0000) >> 16);
        v = ((v & 0x00ff00ff00ff00ff) << 8) | ((v & 0xff00ff00ff00ff00) >> 8);
        return bytes8(v);
    }
}
