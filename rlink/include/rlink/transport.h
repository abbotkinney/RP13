#ifndef RLINK_TRANSPORT_H
#define RLINK_TRANSPORT_H

/*
 * R-LINK transport adapter contract v0.1.
 *
 * This is an interface boundary, not a radio driver or MAC implementation.
 * Exactly one authority owns channel access for a physical interface. Several
 * R-LINK adapters may delegate to the same external authority (for example,
 * Meshtastic firmware or the OS network stack).
 */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RLINK_TRANSPORT_ABI_V1 1u

typedef enum {
    RLINK_TRANSPORT_UNKNOWN = 0,
    RLINK_TRANSPORT_MESHTASTIC = 1,
    RLINK_TRANSPORT_RETICULUM_RNODE = 2,
    RLINK_TRANSPORT_DIRECT_SX126X = 3,
    RLINK_TRANSPORT_WIFI = 4,
    RLINK_TRANSPORT_ETHERNET = 5,
    RLINK_TRANSPORT_CUSTOM = 255
} rlink_transport_kind_t;

enum {
    RLINK_CAP_OWNS_CHANNEL_ACCESS = 1u << 0,
    RLINK_CAP_LINK_ACK            = 1u << 1,
    RLINK_CAP_LINK_RETRY          = 1u << 2,
    RLINK_CAP_DUPLICATE_FILTER    = 1u << 3,
    RLINK_CAP_FRAGMENTATION       = 1u << 4,
    RLINK_CAP_ROUTE_SELECTION     = 1u << 5,
    RLINK_CAP_BROADCAST           = 1u << 6,
    RLINK_CAP_RSSI_SNR            = 1u << 7
};

typedef struct {
    uint16_t abi_version;
    uint16_t struct_size;
    rlink_transport_kind_t kind;
    uint32_t capabilities;
    uint32_t max_payload_bytes;
    uint32_t nominal_rate_bps;
    uint32_t interface_id;
    /* Stable authority ID shared by every adapter on this physical interface. */
    uint32_t channel_access_authority_id;
} rlink_transport_caps_t;

typedef struct {
    bool valid;
    int16_t rssi_dbm;
    int8_t snr_db;
    uint8_t link_quality_pct; /* 0..100; adapter-defined measurement */
    uint32_t measured_at_ms;
    uint32_t estimated_airtime_us;
    uint32_t queue_depth_packets;
} rlink_link_metrics_t;

typedef enum {
    RLINK_OK = 0,
    RLINK_ERR_INVALID = -1,
    RLINK_ERR_UNAVAILABLE = -2,
    RLINK_ERR_TOO_LARGE = -3,
    RLINK_ERR_BUSY = -4,
    RLINK_ERR_IO = -5,
    RLINK_ERR_POLICY = -6
} rlink_status_t;

/*
 * send() submits one opaque RP13E/application packet to the underlying
 * transport. It does not promise end-to-end delivery. The adapter documents
 * whether link ACK/retry/fragmentation are supplied via capabilities.
 *
 * receive() copies one complete adapter-delivered packet into caller storage.
 * It returns TOO_LARGE without truncating if the supplied buffer is too small.
 */
typedef struct {
    void *context;
    rlink_status_t (*get_capabilities)(
        void *context, rlink_transport_caps_t *out_caps);
    rlink_status_t (*send)(
        void *context, const uint8_t *packet, size_t packet_len);
    rlink_status_t (*receive)(
        void *context, uint8_t *out_packet, size_t out_capacity,
        size_t *out_packet_len);
    rlink_status_t (*get_metrics)(
        void *context, rlink_link_metrics_t *out_metrics);
} rlink_transport_v1_t;

#ifdef __cplusplus
}
#endif

#endif /* RLINK_TRANSPORT_H */
