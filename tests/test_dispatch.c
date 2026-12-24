#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "rp13_dispatch.h"
#include "rp13.h"

#define STUB(name, result_code) \
rp13_apply_result_t name(rp13_state_t *s, const uint8_t f[13], uint64_t n, uint16_t c) { \
    (void)s; (void)f; (void)n; (void)c; return result_code; \
}
STUB(rp13_drop_malformed, RP13_DROP_MALFORMED)
STUB(rp13_op_hello, RP13_APPLIED)
STUB(rp13_op_keyframe, RP13_APPLIED)
STUB(rp13_op_table_ptr, RP13_APPLIED)
STUB(rp13_op_fax_delta, RP13_APPLIED)
STUB(rp13_op_web_open, RP13_APPLIED)
STUB(rp13_op_web_patch, RP13_APPLIED)
STUB(rp13_op_web_action, RP13_APPLIED)
STUB(rp13_op_web_patch_ex, RP13_APPLIED)

int main(void) {
    uint8_t frame[14] = {0};
    /* ABI compatibility: legacy frames stay 13 bytes; MNP is a suffix. */
    assert(sizeof(rp13_frame_t) == RP13_MTU);
    assert(sizeof(rp13_hello_t) == RP13_MTU);
    assert(sizeof(rp13_keyframe_t) == RP13_MTU);
    assert(sizeof(rp13_table_ptr_t) == RP13_MTU);
    assert(sizeof(rp13_fax_delta_t) == RP13_MTU);
    assert(sizeof(rp13_web_open_t) == RP13_MTU);
    assert(sizeof(rp13_web_patch_t) == RP13_MTU);
    assert(sizeof(rp13_web_action_t) == RP13_MTU);
    assert(sizeof(rp13_web_patch_ex_t) == RP13_MTU);
    assert(sizeof(rp13_mnp_frame_t) == RP13_MNP_MTU);
    assert(offsetof(rp13_mnp_frame_t, mnp_bridge) == RP13_MNP_BRIDGE_OFFSET);
    assert(rp13_apply_frame(0, frame, 13, 0, 0) == RP13_DROP_MALFORMED);
    frame[0] = 0x40;
    assert(rp13_apply_frame(0, frame, 13, 0, 0) == RP13_DROP_MALFORMED);
    frame[0] = 0xFF;
    assert(rp13_apply_frame(0, frame, 13, 0, 0) == RP13_DROP_MALFORMED);
    frame[0] = 0x01;
    assert(rp13_apply_frame(0, frame, 13, 0, 0) == RP13_APPLIED);
    assert(rp13_apply_frame(0, frame, 12, 0, 0) == RP13_DROP_MALFORMED);
    {\n        uint8_t legacy[RP13_MTU];\n        memcpy(legacy, frame, sizeof legacy);\n        frame[13] = rp13_mnp_pack_bridge(1, 1, 2);\n        assert(memcmp(frame, legacy, sizeof legacy) == 0);\n    }
    assert(frame[13] == 0x1A);
    assert(rp13_apply_frame(0, frame, 14, 0, 0) == RP13_APPLIED);
    assert(rp13_packet_mnp_verb(frame) == 1);
    assert(rp13_packet_mnp_polarity(frame) == 1);
    assert(rp13_packet_mnp_context(frame) == 2);
    assert(rp13_apply_frame(0, frame, 15, 0, 0) == RP13_DROP_MALFORMED);
    assert(rp13_apply_frame(0, 0, 13, 0, 0) == RP13_DROP_MALFORMED);
    assert(rp13_valid_node_id(1) == 1);
    assert(rp13_valid_node_id(0xFFFE) == 1);
    assert(rp13_valid_node_id(0) == 0);
    assert(rp13_valid_node_id(0xFFFF) == 0);
    return 0;
}
