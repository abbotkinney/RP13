#ifndef RLINK_ROUTE_H
#define RLINK_ROUTE_H
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint64_t airtime_us;
    uint32_t latency_ms;
    uint32_t loss_ppm;
    uint16_t hops;
    uint32_t energy_mj;
    uint32_t congestion_ppm;
} rlink_route_metrics_t;

typedef struct {
    uint32_t destination_ref;
    uint32_t next_hop_ref;
    uint16_t transport_id;
    uint32_t interface_id;
    uint32_t observed_at_ms;
    uint32_t expires_at_ms;
    uint16_t mtu_bytes;
    uint32_t dictionary_id;
    bool has_dictionary;
    bool trusted;
    bool revoked;
    rlink_route_metrics_t metrics;
} rlink_route_record_t;

/* A pointer is a lookup hint, never proof of reachability or authorization. */
#ifdef __cplusplus
}
#endif
#endif
