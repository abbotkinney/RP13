#ifndef RP13_ATOMS_H
#define RP13_ATOMS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RP13_ATOM_HEADER_SIZE 12u
#define RP13_ATOM_INDEX_SIZE 4u
#define RP13_ATOM_SENTINEL 0xFFu
#define RP13_ATOM_MAX_POOL 65535u

typedef enum {
    RP13_ATOM_OK = 0,
    RP13_ATOM_ERR_ARGUMENT,
    RP13_ATOM_ERR_FORMAT,
    RP13_ATOM_ERR_CRC,
    RP13_ATOM_ERR_BOUNDS,
    RP13_ATOM_ERR_UTF8,
    RP13_ATOM_ERR_VERSION,
    RP13_ATOM_ERR_REFERENCE,
    RP13_ATOM_ERR_OUTPUT
} rp13_atom_result_t;

typedef struct {
    const uint8_t *blob;
    size_t blob_len;
    const uint8_t *index;
    const uint8_t *pool;
    size_t pool_len;
    uint16_t count;
    uint8_t version;
    uint32_t crc32;
} rp13_atom_dictionary_t;

/* Validate RPAT header, CRC-32/IEEE, canonical contiguous offsets and UTF-8.
 * The dictionary borrows the caller's immutable blob; it does not allocate.
 */
rp13_atom_result_t rp13_atoms_open(
    rp13_atom_dictionary_t *out, const uint8_t *blob, size_t blob_len);

/* Decode the eight bytes at WEB_PATCH_EX payload offset 5.
 * Output is UTF-8 plus a terminating NUL. Literal payloads remain supported.
 */
rp13_atom_result_t rp13_atoms_decode_slot(
    const rp13_atom_dictionary_t *dict,
    const uint8_t payload[8],
    uint8_t expected_version,
    char *out,
    size_t out_cap,
    size_t *out_len);

uint32_t rp13_atoms_crc32(const uint8_t *data, size_t len);

typedef enum {
    RP13_SLOT_PROFILE_UTF8_LITERAL = 0,
    RP13_SLOT_PROFILE_ATOM_SENTINEL_V1 = 1,
    RP13_SLOT_PROFILE_ATOM_BUNDLE_64X_V1 = 2
} rp13_slot_profile_t;

typedef struct {
    const uint8_t *data;
    size_t len;
} rp13_atom_slice_t;

typedef struct {
    uint8_t slot_id;
    char text[64];
} rp13_atom_staged_write_t;

typedef size_t (*rp13_atoms_expand_64x_fn)(
    uint8_t variant_64,
    const rp13_atom_slice_t tokens[3],
    size_t token_count,
    rp13_atom_staged_write_t *writes,
    size_t max_writes
);

/* Apply a WEB_PATCH_EX 8-byte value according to the locally provisioned
 * slot profile. For 64x, expansion is staged and all destinations are
 * validated before page_slots is modified. */
rp13_atom_result_t rp13_atoms_apply_patch_ex_payload(
    const rp13_atom_dictionary_t *dict,
    const uint8_t payload[8],
    uint8_t slot_id,
    rp13_slot_profile_t profile,
    uint8_t min_dict_version,
    const uint8_t allowed_slot_bitmap[32],
    char page_slots[256][64],
    rp13_atoms_expand_64x_fn expand_fn);

#ifdef __cplusplus
}
#endif
#endif
