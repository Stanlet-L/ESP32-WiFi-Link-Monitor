#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

/* Protocol configuration */

#define PROTOCOL_VERSION      1
#define PROTOCOL_PACKET_SIZE  38

#define PROBE_REQUEST         1
#define PROBE_RESPONSE        2

/* Status flags */

#define PROTOCOL_FLAG_AP_INFO_VALID (1U << 0)

/* Packet offsets */

#define OFFSET_VERSION           0
#define OFFSET_TYPE              1
#define OFFSET_FLAGS             2
#define OFFSET_SESSION_ID        4
#define OFFSET_SEQ              12

#define OFFSET_RSSI             16
#define OFFSET_CHANNEL          17
#define OFFSET_RX_TIMESTAMP     18
#define OFFSET_TX_TIMESTAMP     26
#define OFFSET_DISCONNECT_COUNT 34

/* Measurement information */

typedef struct {
    bool     ap_info_valid;
    int8_t   rssi;
    uint8_t  channel;
    uint64_t rx_timestamp;
    uint64_t tx_timestamp;
    uint32_t disconnect_count;
} probe_metrics_t;

/* Public APIs */

bool protocol_validate_request(
    const uint8_t *buffer,
    size_t len
);

bool protocol_make_response(
    uint8_t *buffer,
    size_t len,
    const probe_metrics_t *metrics
);

#endif