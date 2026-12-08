#include "rp13_dispatch.h"

/* Every unassigned header byte maps to DROP_MALFORMED. */
const rp13_handler_fn RP13_DISPATCH[256] = {
    [0x00 ... 0xFF] = rp13_drop_malformed,
    [0x01] = rp13_op_hello,
    [0x10] = rp13_op_keyframe,
    [0x11] = rp13_op_table_ptr,
    [0x12] = rp13_op_fax_delta,
    [0x20] = rp13_op_web_open,
    [0x21] = rp13_op_web_patch,
    [0x22] = rp13_op_web_action,
    [0x23] = rp13_op_web_patch_ex
};

rp13_apply_result_t rp13_apply_frame(
    rp13_state_t *state, const uint8_t *buf, size_t len,
    uint64_t now_ms, uint16_t peer_ctx_id) {
    /* Length and null validation must precede dereferencing the frame. */
    if (buf == NULL || len != 13u) {
        return RP13_DROP_MALFORMED;
    }
    return RP13_DISPATCH[buf[0]](state, buf, now_ms, peer_ctx_id);
}
