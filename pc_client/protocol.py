"""M2 v1 wire format; exactly matches firmware protocol.h/.c."""
import struct
from dataclasses import dataclass

VERSION = 1
REQUEST = 1
RESPONSE = 2
AP_INFO_VALID = 1
WIRE = struct.Struct('!BBHQIbBQQI')
PACKET_SIZE = WIRE.size
assert PACKET_SIZE == 38


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class Response:
    session_id: int
    seq: int
    flags: int
    rssi: int | None
    channel: int | None
    rx_timestamp_us: int
    tx_timestamp_us: int
    disconnect_count: int


def make_request(session_id: int, seq: int) -> bytes:
    return WIRE.pack(VERSION, REQUEST, 0, session_id, seq, 0, 0, 0, 0, 0)


def decode_response(data: bytes) -> Response:
    if len(data) != PACKET_SIZE:
        raise ProtocolError('bad_length')
    version, kind, flags, session, seq, rssi, channel, rx, tx, count = WIRE.unpack(data)
    if version != VERSION:
        raise ProtocolError('bad_version')
    if kind != RESPONSE:
        raise ProtocolError('bad_type')
    if flags & ~AP_INFO_VALID:
        raise ProtocolError('unknown_flags')
    if tx < rx:
        raise ProtocolError('timestamp_order')
    if flags & AP_INFO_VALID:
        if not 1 <= channel <= 14:
            raise ProtocolError('bad_channel')
    else:
        if rssi != 0 or channel != 0:
            raise ProtocolError('invalid_ap_fields')
        rssi = channel = None
    return Response(session, seq, flags, rssi, channel, rx, tx, count)
