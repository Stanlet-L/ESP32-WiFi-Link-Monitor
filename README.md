# ESP32 Wi-Fi Link Monitor

An embedded Wi-Fi measurement platform built with ESP32-S3 (C/ESP-IDF) and a Python UDP client. It records AP signal strength, round-trip latency, deadline-based probe failures, and observed Wi-Fi disconnections for reproducible wireless link characterization.

## Features

- Event-driven Wi-Fi station management with automatic reconnection.
- FreeRTOS UDP server using non-blocking sockets, `select()` and `eventfd` for disconnect notifications.
- Versioned, fixed-size binary protocol shared by C and Python.
- Fixed-interval UDP probing with session/sequence matching and explicit response deadlines.
- Separate classification of timeouts, local errors, skipped slots, late, duplicate and invalid responses.
- Per-probe CSV logging, experiment metadata, offline summaries and plots.

## System architecture

```mermaid
flowchart LR
    subgraph PC[PC - Python]
        C[client.py]
        P[protocol.py]
        L[CSV / JSON]
        A[analysis.py]
        C <--> P
        C --> L --> A
    end
    AP[Wi-Fi Access Point]
    subgraph ESP[ESP32-S3 - ESP-IDF]
        M[main.c]
        W[wifi_manager.c]
        U[udp_server.c]
        B[protocol.c]
        M --> W
        M --> U
        W -->|IP-ready state and disconnect count| U
        U <--> B
    end
    C <-->|UDP over IP| AP
    AP <-->|2.4 GHz Wi-Fi| U
```

The ESP32 runs in station mode. The PC must have IP reachability to the ESP32; a wired PC connection is preferred for experiments to reduce the contribution of a second wireless link.

## Repository layout

```text
ESP32-WiFi-Link-Monitor/
├── firmware/
│   ├── CMakeLists.txt
│   └── main/
│       ├── CMakeLists.txt
│       ├── Kconfig.projbuild
│       ├── main.c
│       ├── wifi_manager.c / .h
│       ├── udp_server.c / .h
│       └── protocol.c / .h
├── pc_client/
│   ├── client.py
│   ├── protocol.py
│   ├── analysis.py
│   ├── requirements.txt
│   └── test_client.py
└── README.md
```

`results/raw/` is generated locally and ignored by Git, as are generated firmware build files and `sdkconfig`.

## Firmware design

| Module | Responsibility |
| --- | --- |
| `main.c` | Initialize NVS, ESP-NETIF and the default event loop; start Wi-Fi management and UDP service. |
| `wifi_manager.c/.h` | Configure STA mode, process Wi-Fi/IP events, manage reconnect attempts and expose IP-ready state and disconnect count. |
| `udp_server.c/.h` | Own the UDP task and socket lifecycle, receive probes, collect AP metrics, encode and send responses. |
| `protocol.c/.h` | Define wire offsets, validate requests and serialize responses explicitly in network byte order. |
| `Kconfig.projbuild` | Configure SSID, password, retry count and UDP port through `menuconfig`. |
| `CMakeLists.txt` | Register sources and ESP-IDF dependencies (`esp_wifi`, `esp_event`, `esp_netif`, `nvs_flash`, `lwip`, `vfs`, `esp_timer`). |

### Wi-Fi connection management

The default ESP-IDF event loop handles station start, association, disconnection and IPv4 acquisition. `IP_EVENT_STA_GOT_IP` sets a FreeRTOS event-group bit; disconnection clears it. The UDP task waits for this bit rather than continuously polling for network readiness.

The manager attempts immediate reconnection up to the configured retry count (default 5), then uses a one-shot FreeRTOS timer with a 10-second delay. The timer posts a custom event back to the default event loop; the retry cycle can repeat. A critical section protects the cumulative disconnect counter, which increments only when a previously associated station disconnects, not for each failed connection attempt.

### UDP socket lifecycle

A persistent FreeRTOS task (stack 4096 bytes, priority 5) waits for IP readiness, clears stale disconnect notifications, rechecks connectivity, and creates a non-blocking IPv4 UDP socket bound to the configured port. `select()` waits on the socket and a disconnect `eventfd`; a disconnect notification takes precedence over pending datagrams. The task closes the socket and repeats its connection-aware lifecycle, with a 200 ms delay after a socket lifecycle ends or a notification-clearing failure.

For a valid probe, the server timestamps the receive operation, retrieves AP information with `esp_wifi_sta_get_ap_info()`, reads the disconnect count, rechecks connectivity, timestamps the response preparation and encodes the reply in the receive buffer. The 128-byte receive buffer is larger than the 38-byte protocol packet, allowing oversized datagrams to be rejected by the exact-length check. Transient socket errors are handled separately from errors that require reopening the socket.

### Binary protocol (version 1)

Both requests and responses contain exactly **38 bytes of UDP application payload**. Multibyte fields use big-endian byte order. Python uses `struct.Struct('!BBHQIbBQQI')`; C writes fields at explicit offsets rather than copying a native C structure, avoiding padding and endianness dependencies.

| Offset | Bytes | Field | Type / meaning |
| ---: | ---: | --- | --- |
| 0 | 1 | Version | uint8, `1` |
| 1 | 1 | Type | uint8, request `1`, response `2` |
| 2 | 2 | Flags | uint16, bit 0 = AP information valid |
| 4 | 8 | Session ID | uint64, generated by PC and echoed |
| 12 | 4 | Sequence | uint32, echoed |
| 16 | 1 | RSSI | int8, dBm |
| 17 | 1 | Channel | uint8, AP primary channel |
| 18 | 8 | RX timestamp | uint64, ESP32 microseconds |
| 26 | 8 | TX timestamp | uint64, ESP32 microseconds |
| 34 | 4 | Disconnect count | uint32, cumulative since boot |

Requests must have zero flags and zero bytes at offsets 16–37. The server rejects malformed requests without a response. The response preserves the session and sequence; if AP information is unavailable, it clears the validity flag and writes zero to RSSI/channel. The Python decoder represents those fields as missing (`None`), not as 0 dBm. The client checks length, version, type, flags, timestamp order, channel validity, source, session and sequence. This protocol provides correlation and format validation, not authentication, encryption or application-level retransmission.

## Getting started

### Requirements

- ESP32-S3 development board and USB data connection.
- ESP-IDF configured for ESP32-S3, with its environment activated.
- Python 3.10+; Matplotlib 3.7+ for plots.
- A Wi-Fi AP and a PC with network reachability to the ESP32 (no client isolation or firewall blocking the selected UDP port).

### Build and flash

```bash
git clone https://github.com/Stanlet-L/ESP32-WiFi-Link-Monitor.git
cd ESP32-WiFi-Link-Monitor/firmware
idf.py set-target esp32s3
idf.py menuconfig
idf.py build
idf.py -p /dev/ttyACM0 flash monitor
```

In `menuconfig`, open **Wi-Fi Link Monitor Configuration** and enter the SSID and password, retry count and UDP port (default 3333). Replace `/dev/ttyACM0` with the actual serial device (e.g. `/dev/ttyUSB0` or a Windows COM port). Record the IPv4 address printed after `Got IP`. Do not commit credentials or generated `sdkconfig`.

**Power saving:** the call to `esp_wifi_set_ps(WIFI_PS_NONE)` is currently commented out in `wifi_manager.c`. The firmware does not explicitly disable Wi-Fi power saving. Verify and document the actual setting before controlled latency experiments.

### Run the PC client

From the repository root (Linux shell):

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r pc_client/requirements.txt
python3 pc_client/client.py <ESP32_IP>
```

Example measurement (replace the IP and environmental details):

```bash
python3 pc_client/client.py 192.168.1.100 \
    --count 300 --interval 1.0 --timeout 0.8 \
    --environment indoor_los --distance 4.2 --trial 1 \
    --pc-link ethernet --notes "site=S01; position=P05; AP=AP01"
```

| Option | Default | Description |
| --- | --- | --- |
| `--port` | 3333 | UDP destination port |
| `--count` | 120 | Number of scheduled probe slots |
| `--interval` | 1.0 s | Probe scheduling interval |
| `--timeout` | 0.8 s | Deadline measured from before `sendto()` |
| `--drain` | 1.0 s | Extra observation after the final deadline |
| `--environment`, `--distance`, `--trial`, `--pc-link`, `--notes` | Various | Experiment metadata |
| `--output` | Generated directory | New output directory (must not exist) |
| `--no-plots` | Off | Skip plot generation |

The client requires `0 < timeout < interval`. It uses `time.monotonic_ns()` and an absolute schedule with one outstanding probe. Missed slots are skipped rather than transmitted in bursts. Incoming packets are also observed while idle and during the final drain. A late response does not retroactively change a timeout into a success.

## Measurement definitions and outputs

For a successful probe, let `t1` and `t4` be the PC timestamps before sending and after receiving; let `t2` and `t3` be ESP32 timestamps after `recvfrom()` and before final encoding/`sendto()`.

- **RTT:** `t4 - t1` (PC clock), including network and application/OS effects.
- **Measured ESP32 processing interval:** `t3 - t2` (ESP32 clock); excludes final response encoding and sending.
- **Remaining time:** `RTT - processing interval` after unit conversion; a diagnostic residual, not pure RF propagation time. Clock synchronization is not needed for these same-clock differences.
- **Effective PLR / timeout rate:** `timeouts / (successes + timeouts)`. Local send/receive errors, skipped slots and interruptions are tracked separately; this is not a one-way loss rate or PHY error rate.
- **RSSI:** AP information reported by the ESP-IDF API, not per-probe RF power. Missing AP information and timeouts produce no accepted RSSI sample.

Each run creates `results/raw/<UTC_timestamp>_<session_id>/` by default:

| Output | Contents |
| --- | --- |
| `probes.csv` | Per-slot status, timing, RTT, flags, RSSI, channel, ESP timestamps, processing/residual times, disconnect count and errors |
| `events.csv` | Reception events with source, length, session/sequence when decoded, classification and reason |
| `metadata.json` | Probe configuration, experiment notes, run status, UTC start/end |
| `summary.json` | Counts, timeout rate, RTT statistics, nearest-rank P95, adjacent-success RTT variation, timeout bursts, RSSI and disconnect observations |
| `rtt.png`, `rssi.png`, `processing.png`, `outcomes.png` | Time-series and outcome plots (when enabled) |

Recompute summaries and plots without communicating with the ESP32:

```bash
python3 pc_client/analysis.py results/raw/<run_directory>
```

## Testing

Run the host-side tests (no ESP32 required):

```bash
python3 -m unittest discover -s pc_client -p 'test_client.py' -v
```

The mock UDP test exercises on-time replies, timeouts, duplicates, late and invalid responses, missing AP information, disconnect observations and offline analysis. For a hardware smoke test:

```bash
python3 tests/test_esp32.py <ESP32_IP> --count 20
```

`tests/test_invalid_packet.py` exercises malformed requests; review its hard-coded target settings before running. `tests/test_echo.py` is a legacy echo-stage test and is not compatible with the current binary protocol. The presence of these tests does not imply a fresh successful hardware or CI run.

## Research direction and limitations

The measurement platform supports two planned research stages:

1. **Statistical propagation modeling:** optional open-space path-loss baseline; real-world spatial/temporal RSSI sampling; comparison of physics-based and data-driven models with held-out locations.
2. **Packet-level link modeling:** run-level RSSI features and their relationship to successful RTT distributions, effective PLR and deadline success probability.

Record AP/BSSID, site and location IDs, actual distance, relative coordinates, obstacle/LOS condition, device heights/orientation, PC link, trial and software revision in a separate experiment manifest when needed. The current client does not automatically collect all these fields.

RSSI is only available for accepted responses with valid AP information, so high-loss runs may suffer selection bias. Packet-level loss conditioned on instantaneous RSSI cannot be identified directly with this measurement design. RTT includes both directions, and a wireless PC adds another wireless leg. Disconnect counters are observed only on received responses; resets may be missed because version 1 has no boot ID. Formal statistical conclusions and generalization to unseen environments remain to be validated.
