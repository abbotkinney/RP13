#include "rp13_atoms.h"
#include <assert.h>
#include <string.h>

static const char *const entries[] = {"CACHE_NEAR", "NORTH_RIDGE", "ACTIVE"};
static size_t expand(uint8_t variant, const char *const tokens[3],
                     size_t token_count, rp13_staged_write_t *out,
                     size_t max_writes) {
    if (variant != 42u || token_count != 2u || max_writes < 3u ||
        strcmp(tokens[0], "CACHE_NEAR") || strcmp(tokens[1], "NORTH_RIDGE"))
        return 0u;
    out[0].slot_id = 2u; strcpy(out[0].text, tokens[0]);
    out[1].slot_id = 3u; strcpy(out[1].text, tokens[1]);
    out[2].slot_id = 4u; strcpy(out[2].text, "VARIANT_42");
    return 3u;
}
int main(void) {
    const rp13_atom_dict_t dict = {2u, 3u, entries};
    uint8_t allowed[32] = {0};
    char slots[256][64] = {{0}};
    const uint8_t valid[8] = {0xff,0x02,0xa8,0x00,0x10,0x00,0x80,0x00};
    const uint8_t padding[8] = {0xff,0x02,0x14,0x00,0x10,0x00,0x00,0x02};
    const uint8_t unknown[8] = {0xff,0x02,0x14,0x00,0x10,0x18,0xc0,0x00};
    const uint8_t old_profile[8] = {0xff,0x02,0xa8,0x00,0x10,0x00,0x80,0x00};
    const uint8_t literal_ff[8] = {0xff,0x02,0xa8,0x00,0x10,0x00,0x80,0x00};
    allowed[0] = (uint8_t)((1u<<2)|(1u<<3)|(1u<<4)|(1u<<5));
    strcpy(slots[2], "old-2"); strcpy(slots[3], "old-3"); strcpy(slots[4], "old-4");
    assert(rp13_apply_patch_ex_payload(&dict, valid, 2u, RP13_SLOT_ATOM_BUNDLE_64X_V1,
        2u, allowed, slots, expand) == RP13_ATOM_APPLIED);
    assert(strcmp(slots[2], "CACHE_NEAR") == 0);
    assert(strcmp(slots[3], "NORTH_RIDGE") == 0);
    assert(strcmp(slots[4], "VARIANT_42") == 0);

    strcpy(slots[2], "keep-2"); strcpy(slots[3], "keep-3"); strcpy(slots[4], "keep-4");
    assert(rp13_apply_patch_ex_payload(&dict, padding, 2u, RP13_SLOT_ATOM_BUNDLE_64X_V1,
        2u, allowed, slots, expand) == RP13_ATOM_DROP_PREREQ_MISMATCH);
    assert(strcmp(slots[2], "keep-2") == 0 && strcmp(slots[3], "keep-3") == 0 &&
           strcmp(slots[4], "keep-4") == 0);
    assert(rp13_apply_patch_ex_payload(&dict, unknown, 2u, RP13_SLOT_ATOM_BUNDLE_64X_V1,
        2u, allowed, slots, expand) == RP13_ATOM_DROP_PREREQ_MISMATCH);
    assert(strcmp(slots[2], "keep-2") == 0 && strcmp(slots[3], "keep-3") == 0 &&
           strcmp(slots[4], "keep-4") == 0);
    assert(rp13_apply_patch_ex_payload(&dict, old_profile, 2u, RP13_SLOT_ATOM_SENTINEL_V1,
        2u, allowed, slots, expand) == RP13_ATOM_DROP_PREREQ_MISMATCH);
    assert(rp13_apply_patch_ex_payload(&dict, literal_ff, 5u, RP13_SLOT_UTF8_LITERAL,
        2u, allowed, slots, expand) == RP13_ATOM_DROP_MALFORMED);
    assert(strcmp(slots[2], "keep-2") == 0);
    return 0;
}
