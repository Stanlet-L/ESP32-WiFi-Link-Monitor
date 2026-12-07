import argparse
import secrets
import socket
import struct
import time

WIRE = struct.Struct("!BBHQIbBQQI")
assert WIRE.size == 38
VERSION, REQUEST, RESPONSE = 1, 1, 2
AP_INFO_VALID = 1
INTERVAL = 1.0
TIMEOUT = 0.8


def main():
    parser = argparse.ArgumentParser(description="ESP32-S3 UDP hardware smoke test")
    parser.add_argument("ip", help="ESP32 IPv4 address")
    parser.add_argument("--port", type=int, default=3333)
    parser.add_argument("--count", type=int, default=0, help="0 = run until Ctrl+C")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 0 <= args.count <= 2**32:
        parser.error("Invalid port or count")

    target = (socket.gethostbyname(args.ip), args.port)
    session = secrets.randbits(64)
    seq = 0
    success = timeout = errors = 0
    print(f"Target: {target[0]}:{target[1]} | Packet: {WIRE.size} bytes | Ctrl+C to stop")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            while args.count == 0 or seq < args.count:
                request = WIRE.pack(VERSION, REQUEST, 0, session, seq, 0, 0, 0, 0, 0)
                sock.settimeout(TIMEOUT)
                start = time.monotonic()
                deadline = start + TIMEOUT
                try:
                    sock.sendto(request, target)
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise socket.timeout()
                        sock.settimeout(remaining)
                        data, source = sock.recvfrom(65535)
                        received = time.monotonic()
                        if received > deadline:
                            raise socket.timeout()
                        if source != target or len(data) != WIRE.size:
                            print(f"  Ignored unexpected source/length: {source}, {len(data)} B")
                            continue
                        ver, typ, flags, sid, reply_seq, rssi, ch, rx, tx, disc = WIRE.unpack(data)
                        if (ver, typ, sid, reply_seq) != (VERSION, RESPONSE, session, seq):
                            print(f"  Ignored unexpected header: version={ver}, type={typ}, seq={reply_seq}")
                            continue
                        valid = bool(flags & AP_INFO_VALID)
                        if (flags & ~AP_INFO_VALID or tx < rx or
                            (valid and not 1 <= ch <= 14) or
                            (not valid and (rssi != 0 or ch != 0))):
                            print(f"  Ignored invalid metrics: flags={flags:#06x}, RSSI={rssi}, CH={ch}, RX={rx}, TX={tx}")
                            continue
                        rtt_ms = (received - start) * 1000
                        print(f"Seq={seq:04d} | RTT={rtt_ms:.3f} ms | "
                              f"RSSI={str(rssi) + ' dBm' if valid else 'N/A'} | "
                              f"CH={ch if valid else 'N/A'} | RX={rx} us | TX={tx} us | "
                              f"Processing={tx - rx} us | Disconnects={disc}")
                        success += 1
                        break
                except socket.timeout:
                    timeout += 1
                    print(f"Seq={seq:04d} | TIMEOUT")
                except OSError as exc:
                    errors += 1
                    print(f"Seq={seq:04d} | SOCKET ERROR: {exc}")
                seq = (seq + 1) if args.count else (seq + 1) % (2**32)
                if args.count and seq >= args.count:
                    break
                time.sleep(max(0.0, INTERVAL - (time.monotonic() - start)))
        except KeyboardInterrupt:
            pass
    print(f"\nSuccess={success} | Timeout={timeout} | Socket errors={errors}")


if __name__ == "__main__":
    main()
