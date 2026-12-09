#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "../src/rp13_atoms.h"

/* RPAT v1: RAIN, ING, TODAY. Header CRC covers index + pool. */
static const uint8_t dictionary_blob[] = {
    0x52,0x50,0x41,0x54,0x01,0x00,0x00,0x03,0x8C,0x84,0xAC,0xE9,
    0x00,0x00,0x00,0x04, 0x00,0x04,0x00,0x03, 0x00,0x07,0x00,0x05,
    'R','A','I','N','I','N','G','T','O','D','A','Y'
};

static size_t expand_64x_test(uint8_t variant,
    const rp13_atom_slice_t tokens[3], size_t token_count,
    rp13_atom_staged_write_t *writes, size_t max_writes) {
    if (variant != 42u || token_count != 2u || max_writes < 3u ||
        tokens[0].len != 4u || memcmp(tokens[0].data, "RAIN", 4u) != 0 ||
        tokens[1].len != 3u || memcmp(tokens[1].data, "ING", 3u) != 0)
        return 0u;
    writes[0].slot_id = 2u; strcpy(writes[0].text, "RAIN");
    writes[1].slot_id = 3u; strcpy(writes[1].text, "ING");
    writes[2].slot_id = 4u; strcpy(writes[2].text, "VARIANT_42");
    return 3u;
}

int main(void) {
    rp13_atom_dictionary_t dict;
    char out[64];
    size_t out_len = 0;
    const uint8_t three_atoms[8] = {0xFF,0x01,0x00,0x01,0x00,0x02,0x00,0x03};
    const uint8_t literal[8] = {'V','E','N','I','C','E',0,0};
    const uint8_t mismatch[8] = {0xFF,0x02,0x00,0x01,0,0,0,0};
    const uint8_t unknown[8] = {0xFF,0x01,0x00,0x04,0,0,0,0};
    uint8_t damaged[sizeof(dictionary_blob)];

    assert(rp13_atoms_crc32((const uint8_t *)"123456789", 9u) == 0xCBF43926u);
    assert(rp13_atoms_open(&dict, dictionary_blob, sizeof(dictionary_blob)) == RP13_ATOM_OK);
    assert(rp13_atoms_decode_slot(&dict, three_atoms, 1, out, sizeof(out), &out_len) == RP13_ATOM_OK);
    assert(strcmp(out, "RAIN ING TODAY") == 0 && out_len == 14u);
    assert(rp13_atoms_decode_slot(&dict, literal, 1, out, sizeof(out), &out_len) == RP13_ATOM_OK);
    assert(strcmp(out, "VENICE") == 0);
    assert(rp13_atoms_decode_slot(&dict, mismatch, 1, out, sizeof(out), &out_len) == RP13_ATOM_ERR_VERSION);
    assert(rp13_atoms_decode_slot(&dict, unknown, 1, out, sizeof(out), &out_len) == RP13_ATOM_ERR_REFERENCE);
    memcpy(damaged, dictionary_blob, sizeof(damaged));
    damaged[sizeof(damaged)-1] ^= 1u;
    assert(rp13_atoms_open(&dict, damaged, sizeof(damaged)) == RP13_ATOM_ERR_CRC);
    /* Section 12.4: same RPAT body, provisioned at dictionary version 2. */
    {
        uint8_t dict_v2_blob[sizeof(dictionary_blob)];
        rp13_atom_dictionary_t dict_v2;
        uint8_t allowed[32] = {0};
        char page_slots[256][64] = {{0}};
        const uint8_t bundle[8] = {0xFF,0x02,0xA8,0x00,0x10,0x00,0x80,0x00};
        const uint8_t bad_padding[8] = {0xFF,0x02,0x14,0x00,0x10,0x00,0x00,0x02};
        const uint8_t bad_unknown[8] = {0xFF,0x02,0x14,0x00,0x10,0x18,0xC0,0x00};
        memcpy(dict_v2_blob, dictionary_blob, sizeof(dictionary_blob));
        dict_v2_blob[4] = 2u; /* CRC covers body only. */
        assert(rp13_atoms_open(&dict_v2, dict_v2_blob, sizeof(dict_v2_blob)) == RP13_ATOM_OK);
        allowed[0] = (uint8_t)((1u<<2)|(1u<<3)|(1u<<4)|(1u<<5));
        strcpy(page_slots[2], "old-2");
        strcpy(page_slots[3], "old-3");
        strcpy(page_slots[4], "old-4");
        assert(rp13_atoms_apply_patch_ex_payload(&dict_v2, bundle, 2u,
            RP13_SLOT_PROFILE_ATOM_BUNDLE_64X_V1, 2u, allowed, page_slots,
            expand_64x_test) == RP13_ATOM_OK);
        assert(strcmp(page_slots[2], "RAIN") == 0);
        assert(strcmp(page_slots[3], "ING") == 0);
        assert(strcmp(page_slots[4], "VARIANT_42") == 0);

        strcpy(page_slots[2], "keep-2");
        strcpy(page_slots[3], "keep-3");
        strcpy(page_slots[4], "keep-4");
        assert(rp13_atoms_apply_patch_ex_payload(&dict_v2, bad_padding, 2u,
            RP13_SLOT_PROFILE_ATOM_BUNDLE_64X_V1, 2u, allowed, page_slots,
            expand_64x_test) == RP13_ATOM_ERR_REFERENCE);
        assert(strcmp(page_slots[2], "keep-2") == 0 &&
               strcmp(page_slots[3], "keep-3") == 0 &&
               strcmp(page_slots[4], "keep-4") == 0);
        assert(rp13_atoms_apply_patch_ex_payload(&dict_v2, bad_unknown, 2u,
            RP13_SLOT_PROFILE_ATOM_BUNDLE_64X_V1, 2u, allowed, page_slots,
            expand_64x_test) == RP13_ATOM_ERR_REFERENCE);
        assert(strcmp(page_slots[2], "keep-2") == 0 &&
               strcmp(page_slots[3], "keep-3") == 0 &&
               strcmp(page_slots[4], "keep-4") == 0);
        assert(rp13_atoms_apply_patch_ex_payload(&dict_v2, bundle, 2u,
            RP13_SLOT_PROFILE_ATOM_SENTINEL_V1, 2u, allowed, page_slots,
            expand_64x_test) == RP13_ATOM_ERR_REFERENCE);
        assert(rp13_atoms_apply_patch_ex_payload(&dict_v2, bundle, 5u,
            RP13_SLOT_PROFILE_UTF8_LITERAL, 2u, allowed, page_slots,
            expand_64x_test) == RP13_ATOM_ERR_UTF8);
    }
    return 0;
}
