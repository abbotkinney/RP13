#ifndef RP13_ATOMS_H
#define RP13_ATOMS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    RP13_ATOM_APPLIED = 0,
    RP13_ATOM_DROP_MALFORMED = 1,
    RP13_ATOM_DROP_PREREQ_MISMATCH = 4
} rp13_atom_result_t;

typedef enum {
    RP13_SLOT_UTF8_LITERAL = 0,
    RP13_SLOT_ATOM_SENTINEL_V1 = 1,
    RP13_SLOT_ATOM_BUNDLE_64X_V1 = 2
} rp13_slot_profile_t;

typedef struct {
    uint8_t dict_version;
    uint16_t entry_count;
    const char *const *entries; /* atom ID n is entries[n - 1] */
} rp13_atom_dict_t;

typedef struct {
    uint8_t slot_id;
    char text[64];
} rp13_staged_write_t;

typedef size_t (*rp13_expand_64x_fn)(
    uint8_t variant_64,
    const char *const tokens[3],
    size_t token_count,
    rp13_staged_write_t *writes,
    size_t max_writes
);

rp13_atom_result_t rp13_apply_patch_ex_payload(
    const rp13_atom_dict_t *dict,
    const uint8_t payload[8],
    uint8_t slot_id,
    rp13_slot_profile_t profile,
    uint8_t min_dict_version,
    const uint8_t allowed_slot_bitmap[32],
    char page_slots[256][64],
    rp13_expand_64x_fn expand_fn
);

#ifdef __cplusplus
}
#endif
#endif
