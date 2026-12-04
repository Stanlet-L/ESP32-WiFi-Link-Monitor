import socket
import time

ESP32_IP = "10.131.38.234"  # 修改成實際 IP
PORT = 3333

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.settimeout(0.8)

    seq = 0

    while True:
        payload = seq.to_bytes(4, "big") + b"Hello ESP32"

        start = time.monotonic()

        try:
            sock.sendto(payload, (ESP32_IP, PORT))
            data, addr = sock.recvfrom(128)

            rtt = (time.monotonic() - start) * 1000
            match = data == payload and addr == (ESP32_IP, PORT)

            print(f"Seq={seq}, RTT={rtt:.2f} ms, Match={match}")

        except socket.timeout:
            print(f"Seq={seq}, Timeout")

        seq += 1
        time.sleep(1)