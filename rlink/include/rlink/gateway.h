#ifndef RLINK_GATEWAY_H
#define RLINK_GATEWAY_H
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RLINK_GATEWAY_INLINE_MAX 256u

typedef struct {
    uint64_t request_id;
    uint32_t origin_identity_ref;
    uint16_t service_id;
    uint16_t operation_id;
    uint16_t schema_id;
    uint16_t schema_version;
    uint32_t expires_at_ms;
    uint8_t priority;
    uint8_t payload_is_reference;
    uint16_t payload_length;
    uint8_t payload[RLINK_GATEWAY_INLINE_MAX];
} rlink_gateway_request_v1_t;

/* Gateway handlers must authenticate, authorize and bound every operation. */
/* A custody receipt means stored by a relay; only a final receipt means delivered. */

#ifdef __cplusplus
}
#endif
#endif
