#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "../src/rp13_atoms.h"

/* RPAT v1: RAIN, ING, TODAY. Header CRC covers index + pool. */
static const uint8_t dictionary_blob[] = {
    0x52,0x50,0x41,0x54,0x01,0x00,0x00,0x03,0xD7,0x7C,0xD9,0x8D,
    0x00,0x00,0x00,0x04, 0x00,0x04,0x00,0x03, 0x00,0x07,0x00,0x05,
    'R','A','I','N','I','N','G','T','O','D','A','Y'
};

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
    return 0;
}
