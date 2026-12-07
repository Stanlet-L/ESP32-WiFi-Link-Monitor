
#include "protocol.h"


/* =========================================
 * 1. Serialization helpers
 * ========================================= */

static void write_u16_be(
    uint8_t *buffer,
    uint16_t value)
{
    buffer[0] = (value >> 8) & 0xFF;
    buffer[1] = value & 0xFF;
}


static void write_u32_be(
    uint8_t *buffer,
    uint32_t value)
{
    buffer[0] = (value >> 24) & 0xFF;
    buffer[1] = (value >> 16) & 0xFF;
    buffer[2] = (value >> 8)  & 0xFF;
    buffer[3] =  value        & 0xFF;
}


static void write_u64_be(
    uint8_t *buffer,
    uint64_t value)
{
    for (size_t i = 0; i < 8; i++) {
        buffer[i] = (value >> (56 - 8 * i)) & 0xFF;
    }
}


/* =========================================
 * 2. Request validation
 * ========================================= */

bool protocol_validate_request(
    const uint8_t *buffer,
    size_t len)
{
    if (buffer == NULL ||
        len != PROTOCOL_PACKET_SIZE) {
        return false;
    }

    // TODO 3: Validate version
    if (buffer[OFFSET_VERSION] != PROTOCOL_VERSION) {
        return false;
    }

    // TODO 4: Validate message type
    if (buffer[OFFSET_TYPE] != PROBE_REQUEST) {
        return false;
    }

    // TODO 5: Validate flags and zero-filled data
    if (buffer[OFFSET_FLAGS] != 0 ||
        buffer[OFFSET_FLAGS + 1] != 0) {
        return false;
    }

    for (size_t i = OFFSET_RSSI;
        i < PROTOCOL_PACKET_SIZE; i++) {
        if (buffer[i] != 0) {
            return false;
        }
    }

    return true;
}


/* =========================================
 * 3. Generate response in-place
 * ========================================= */

bool protocol_make_response(
    uint8_t *buffer,
    size_t len,
    const probe_metrics_t *metrics)
{
    if (metrics == NULL ||
        !protocol_validate_request(buffer, len)) {
        return false;
    }

    // TODO 6: Change message type
    buffer[OFFSET_TYPE] = PROBE_RESPONSE;

    // TODO 7: Set flags, RSSI and channel

    uint16_t flags = 0;

    if (metrics->ap_info_valid) {

        // Set AP info validity bit
        flags |= PROTOCOL_FLAG_AP_INFO_VALID;
        // Write RSSI
        buffer[OFFSET_RSSI] = (uint8_t)metrics->rssi;
        // Write channel
        buffer[OFFSET_CHANNEL] = metrics->channel;

    } else {

        // Set RSSI and channel to zero
        buffer[OFFSET_RSSI] = 0;
        buffer[OFFSET_CHANNEL] = 0;

    }
    write_u16_be(buffer + OFFSET_FLAGS, flags);

    // Encode flags
    // TODO 8: Encode timestamps and disconnect count

    write_u64_be(buffer + OFFSET_RX_TIMESTAMP,
                metrics->rx_timestamp);

    write_u64_be(buffer + OFFSET_TX_TIMESTAMP,
                metrics->tx_timestamp);

    write_u32_be(buffer + OFFSET_DISCONNECT_COUNT,
                metrics->disconnect_count);


    return true;
}
