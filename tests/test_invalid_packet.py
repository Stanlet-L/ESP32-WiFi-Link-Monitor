
import socket
import struct
import secrets
import sys

IP = sys.argv[1]
PORT = 3333
ADDRESS = (IP, PORT)

WIRE = struct.Struct("!BBHQIbBQQI")
SESSION_ID = secrets.randbits(64)


def make_request(seq=0):
    return WIRE.pack(
        1, 1, 0, SESSION_ID, seq,
        0, 0, 0, 0, 0
    )


def modify_packet(offset, value):
    packet = bytearray(make_request())
    packet[offset] = value
    return bytes(packet)


def test_packet(name, packet, expect_response):

    # Use a fresh socket for each test.
    with socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as sock:

        sock.settimeout(1.0)

        sock.sendto(packet, ADDRESS)

        try:
            data, source = sock.recvfrom(65535)

            valid = (
                expect_response
                and source == ADDRESS
                and len(data) == 38
                and data[0] == 1
                and data[1] == 2
                and data[4:16] == packet[4:16]
            )

            passed = valid

        except socket.timeout:
            passed = not expect_response

        except OSError as error:
            print(f"[ERROR] {name}: {error}")
            return False

    print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    return passed


tests = [
    (
        "Valid request",
        make_request(),
        True
    ),
    (
        "Text packet",
        b"Hello ESP32",
        False
    ),
    (
        "Empty packet",
        b"",
        False
    ),
    (
        "Length = 37",
        make_request()[:-1],
        False
    ),
    (
        "Length = 39",
        make_request() + b"\x00",
        False
    ),
    (
        "Length = 200",
        make_request() + bytes(162),
        False
    ),
    (
        "Invalid version",
        modify_packet(0, 2),
        False
    ),
    (
        "Invalid message type",
        modify_packet(1, 2),
        False
    ),
    (
        "Invalid flags",
        modify_packet(3, 1),
        False
    ),
    (
        "Nonzero RSSI",
        modify_packet(16, 100),
        False
    ),
    (
        "Nonzero channel",
        modify_packet(17, 6),
        False
    ),
    (
        "Nonzero RX timestamp",
        modify_packet(25, 1),
        False
    ),
    (
        "Nonzero TX timestamp",
        modify_packet(33, 1),
        False
    ),
    (
        "Nonzero disconnect count",
        modify_packet(37, 1),
        False
    ),
    (
        "Valid request after invalid packets",
        make_request(seq=1),
        True
    )
]


passed_count = 0

for name, packet, expect_response in tests:

    passed_count += test_packet(
        name, packet, expect_response
    )

print()
print(f"Passed: {passed_count}/{len(tests)}")

sys.exit(0 if passed_count == len(tests) else 1)
