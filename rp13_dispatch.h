/* RP-13 fixed 256-slot opcode dispatch table.
 * GCC/Clang designated-range initialization is supported by ESP-IDF toolchains.
 * This removes opcode switch logic; it does NOT promise constant-time handlers.
 */
#ifndef RP13_DISPATCH_H
#define RP13_DISPATCH_H
#include <stddef.h>
#include <stdint.h>

#define RP13_BASE_FRAME_SIZE 13u
#define RP13_MNP_FRAME_SIZE 14u
#define RP13_MNP_BRIDGE_OFFSET 13u

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    RP13_APPLIED = 0,
    RP13_DROP_MALFORMED = 1,
    RP13_DROP_BAD_ID = 2,
    RP13_DROP_AMBIGUOUS_HOST = 3,
    RP13_DROP_PREREQ_MISMATCH = 4,
    RP13_DROP_OUT_OF_BOUNDS = 5,
    RP13_DROP_EXPIRED_LEASE = 6
} rp13_apply_result_t;

typedef struct rp13_state rp13_state_t;

/* Byte 13 is appended after the unchanged 13-byte RP-13 base frame. */
static inline uint8_t rp13_packet_mnp_verb(const uint8_t packet[RP13_MNP_FRAME_SIZE]) {
    return (uint8_t)((packet[RP13_MNP_BRIDGE_OFFSET] >> 4) & 0x0Fu);
}
static inline uint8_t rp13_packet_mnp_polarity(const uint8_t packet[RP13_MNP_FRAME_SIZE]) {
    return (uint8_t)((packet[RP13_MNP_BRIDGE_OFFSET] >> 3) & 0x01u);
}
static inline uint8_t rp13_packet_mnp_context(const uint8_t packet[RP13_MNP_FRAME_SIZE]) {
    return (uint8_t)(packet[RP13_MNP_BRIDGE_OFFSET] & 0x07u);
}
typedef rp13_apply_result_t (*rp13_handler_fn)(
    rp13_state_t *state, const uint8_t frame[13],
    uint64_t now_ms, uint16_t peer_ctx_id);

rp13_apply_result_t rp13_drop_malformed(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_hello(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_keyframe(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_table_ptr(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_fax_delta(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_web_open(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_web_patch(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_web_action(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);
rp13_apply_result_t rp13_op_web_patch_ex(rp13_state_t *, const uint8_t[13], uint64_t, uint16_t);

extern const rp13_handler_fn RP13_DISPATCH[256];
rp13_apply_result_t rp13_apply_frame(
    rp13_state_t *state, const uint8_t *buf, size_t len,
    uint64_t now_ms, uint16_t peer_ctx_id);

static inline uint32_t rp13_valid_node_id(uint16_t id) {
    return (uint32_t)((uint16_t)(id - 1u) < 0xFFFEu);
}

#ifdef __cplusplus
}
#endif
#endif
