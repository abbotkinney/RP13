/* Vector-fed C frame/dispatch conformance.
 * Scope: fixed 13-byte framing and header-to-handler routing only.
 * Stateful admission is covered by the Python/JS engines; these C handlers
 * are deliberate result stubs and MUST NOT be described as state parity.
 */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "rp13_dispatch.h"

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

static int hexval(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    c = (char)tolower((unsigned char)c);
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}
static int parse_hex13(const char *s, uint8_t out[13]) {
    size_t i;
    if (strlen(s) != 26) return 0;
    for (i = 0; i < 13; ++i) {
        int hi = hexval(s[i * 2]), lo = hexval(s[i * 2 + 1]);
        if (hi < 0 || lo < 0) return 0;
        out[i] = (uint8_t)((hi << 4) | lo);
    }
    return 1;
}
int main(void) {
    char line[128];
    unsigned count = 0;
    while (fgets(line, sizeof line, stdin)) {
        char *sep = strchr(line, '|');
        uint8_t frame[13];
        rp13_apply_result_t got;
        const char *want;
        if (!sep) { fprintf(stderr, "line missing separator\n"); return 2; }
        *sep++ = '\0';
        sep[strcspn(sep, "\r\n")] = '\0';
        if (!parse_hex13(line, frame)) {
            fprintf(stderr, "invalid 13-byte hex frame: %s\n", line);
            return 2;
        }
        want = sep;
        got = rp13_apply_frame(NULL, frame, sizeof frame, 0, 0);
        if (strcmp(want, "APPLIED") == 0) {
            if (got != RP13_APPLIED) {
                fprintf(stderr, "vector %u expected APPLIED, got %d\n", count, (int)got);
                return 1;
            }
        } else if (strcmp(want, "DROP_MALFORMED") == 0) {
            if (got != RP13_DROP_MALFORMED) {
                fprintf(stderr, "vector %u expected DROP_MALFORMED, got %d\n", count, (int)got);
                return 1;
            }
        } else {
            fprintf(stderr, "unsupported C dispatch expectation: %s\n", want);
            return 2;
        }
        ++count;
    }
    if (count == 0) { fprintf(stderr, "no vectors received\n"); return 2; }
    printf("C dispatch vectors passed: %u\n", count);
    return 0;
}
