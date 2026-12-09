#include "rp13_atoms.h"
#include <string.h>

static uint16_t read_be16(const uint8_t *p) {
    return (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
}
static uint32_t read_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

uint32_t rp13_atoms_crc32(const uint8_t *data, size_t len) {
    uint32_t crc = 0xFFFFFFFFu;
    size_t i;
    unsigned bit;
    if (data == NULL && len != 0u) return 0u;
    for (i = 0; i < len; ++i) {
        crc ^= data[i];
        for (bit = 0; bit < 8u; ++bit)
            crc = (crc >> 1) ^ ((crc & 1u) ? 0xEDB88320u : 0u);
    }
    return crc ^ 0xFFFFFFFFu;
}

/* Strict UTF-8 validation: reject overlong encodings, surrogates and > U+10FFFF. */
static int valid_utf8(const uint8_t *s, size_t n) {
    size_t i = 0;
    while (i < n) {
        uint8_t a = s[i++];
        if (a <= 0x7Fu) continue;
        if (a >= 0xC2u && a <= 0xDFu) {
            if (i >= n || (s[i] & 0xC0u) != 0x80u) return 0;
            ++i;
        } else if (a >= 0xE0u && a <= 0xEFu) {
            uint8_t b, c;
            if (i + 1u >= n) return 0;
            b = s[i]; c = s[i + 1u];
            if ((b & 0xC0u) != 0x80u || (c & 0xC0u) != 0x80u) return 0;
            if ((a == 0xE0u && b < 0xA0u) || (a == 0xEDu && b >= 0xA0u)) return 0;
            i += 2u;
        } else if (a >= 0xF0u && a <= 0xF4u) {
            uint8_t b, c, d;
            if (i + 2u >= n) return 0;
            b = s[i]; c = s[i + 1u]; d = s[i + 2u];
            if ((b & 0xC0u) != 0x80u || (c & 0xC0u) != 0x80u ||
                (d & 0xC0u) != 0x80u) return 0;
            if ((a == 0xF0u && b < 0x90u) || (a == 0xF4u && b >= 0x90u)) return 0;
            i += 3u;
        } else return 0;
    }
    return 1;
}

rp13_atom_result_t rp13_atoms_open(
    rp13_atom_dictionary_t *out, const uint8_t *blob, size_t blob_len) {
    uint16_t count;
    size_t index_len, pool_len, i, expected_offset = 0;
    const uint8_t *index, *pool;
    if (out == NULL || blob == NULL) return RP13_ATOM_ERR_ARGUMENT;
    memset(out, 0, sizeof(*out));
    if (blob_len < RP13_ATOM_HEADER_SIZE) return RP13_ATOM_ERR_FORMAT;
    if (memcmp(blob, "RPAT", 4u) != 0 || blob[4] == 0u || blob[5] != 0u)
        return RP13_ATOM_ERR_FORMAT;
    count = read_be16(blob + 6u);
    index_len = (size_t)count * RP13_ATOM_INDEX_SIZE;
    if (index_len > blob_len - RP13_ATOM_HEADER_SIZE) return RP13_ATOM_ERR_BOUNDS;
    index = blob + RP13_ATOM_HEADER_SIZE;
    pool = index + index_len;
    pool_len = blob_len - RP13_ATOM_HEADER_SIZE - index_len;
    if (pool_len > RP13_ATOM_MAX_POOL) return RP13_ATOM_ERR_BOUNDS;
    if (rp13_atoms_crc32(index, index_len + pool_len) != read_be32(blob + 8u))
        return RP13_ATOM_ERR_CRC;
    for (i = 0; i < count; ++i) {
        uint16_t offset = read_be16(index + i * 4u);
        uint16_t length = read_be16(index + i * 4u + 2u);
        if (length == 0u || offset != expected_offset ||
            (size_t)offset + (size_t)length > pool_len)
            return RP13_ATOM_ERR_BOUNDS;
        if (!valid_utf8(pool + offset, length)) return RP13_ATOM_ERR_UTF8;
        expected_offset += length;
    }
    if (expected_offset != pool_len) return RP13_ATOM_ERR_FORMAT;
    out->blob = blob;
    out->blob_len = blob_len;
    out->index = index;
    out->pool = pool;
    out->pool_len = pool_len;
    out->count = count;
    out->version = blob[4];
    out->crc32 = read_be32(blob + 8u);
    return RP13_ATOM_OK;
}

static rp13_atom_result_t append_bytes(
    char *out, size_t cap, size_t *used, const uint8_t *src, size_t n) {
    if (n > cap || *used > cap - n) return RP13_ATOM_ERR_OUTPUT;
    memcpy(out + *used, src, n);
    *used += n;
    return RP13_ATOM_OK;
}

rp13_atom_result_t rp13_atoms_decode_slot(
    const rp13_atom_dictionary_t *dict, const uint8_t payload[8],
    uint8_t expected_version, char *out, size_t out_cap, size_t *out_len) {
    size_t used = 0, i;
    if (dict == NULL || payload == NULL || out == NULL || out_cap == 0u)
        return RP13_ATOM_ERR_ARGUMENT;
    if (out_len != NULL) *out_len = 0u;
    if (dict->blob == NULL || dict->index == NULL || dict->pool == NULL)
        return RP13_ATOM_ERR_ARGUMENT;
    if (payload[0] == RP13_ATOM_SENTINEL) {
        int saw_padding = 0;
        if (payload[1] != expected_version || payload[1] != dict->version)
            return RP13_ATOM_ERR_VERSION;
        for (i = 0; i < 3u; ++i) {
            uint16_t id = read_be16(payload + 2u + i * 2u);
            uint16_t offset, length;
            rp13_atom_result_t rc;
            if (id == 0u) { saw_padding = 1; continue; }
            if (saw_padding || id > dict->count) return RP13_ATOM_ERR_REFERENCE;
            offset = read_be16(dict->index + ((size_t)id - 1u) * 4u);
            length = read_be16(dict->index + ((size_t)id - 1u) * 4u + 2u);
            if (i != 0u) {
                static const uint8_t space = 0x20u;
                rc = append_bytes(out, out_cap - 1u, &used, &space, 1u);
                if (rc != RP13_ATOM_OK) return rc;
            }
            rc = append_bytes(out, out_cap - 1u, &used, dict->pool + offset, length);
            if (rc != RP13_ATOM_OK) return rc;
        }
        if (used == 0u) return RP13_ATOM_ERR_REFERENCE;
    } else {
        size_t n = 0;
        while (n < 8u && payload[n] != 0u) ++n;
        if (!valid_utf8(payload, n)) return RP13_ATOM_ERR_UTF8;
        if (append_bytes(out, out_cap - 1u, &used, payload, n) != RP13_ATOM_OK)
            return RP13_ATOM_ERR_OUTPUT;
    }
    out[used] = '\0';
    if (out_len != NULL) *out_len = used;
    return RP13_ATOM_OK;
}


#define RP13_ATOM_MAX_14BIT 0x3FFFu
#define RP13_ATOM_MAX_64X_WRITES 16u

static int rp13_slot_allowed(const uint8_t bitmap[32], uint8_t slot) {
    return (bitmap[slot >> 3] & (uint8_t)(1u << (slot & 7u))) != 0u;
}

static uint64_t rp13_read_be48(const uint8_t *p) {
    return ((uint64_t)p[0] << 40) | ((uint64_t)p[1] << 32) |
           ((uint64_t)p[2] << 24) | ((uint64_t)p[3] << 16) |
           ((uint64_t)p[4] << 8) | (uint64_t)p[5];
}

rp13_atom_result_t rp13_atoms_apply_patch_ex_payload(
    const rp13_atom_dictionary_t *dict,
    const uint8_t payload[8],
    uint8_t slot_id,
    rp13_slot_profile_t profile,
    uint8_t min_dict_version,
    const uint8_t allowed_slot_bitmap[32],
    char page_slots[256][64],
    rp13_atoms_expand_64x_fn expand_fn) {
    if (payload == NULL || allowed_slot_bitmap == NULL || page_slots == NULL)
        return RP13_ATOM_ERR_ARGUMENT;
    if (!rp13_slot_allowed(allowed_slot_bitmap, slot_id))
        return RP13_ATOM_ERR_REFERENCE;

    if (profile == RP13_SLOT_PROFILE_UTF8_LITERAL) {
        char staged[64];
        size_t n = 0u;
        if (payload[0] == RP13_ATOM_SENTINEL) return RP13_ATOM_ERR_UTF8;
        while (n < 8u && payload[n] != 0u) ++n;
        if (!valid_utf8(payload, n)) return RP13_ATOM_ERR_UTF8;
        memcpy(staged, payload, n);
        memset(staged + n, 0, sizeof(staged) - n);
        memcpy(page_slots[slot_id], staged, sizeof(staged));
        return RP13_ATOM_OK;
    }

    if (profile == RP13_SLOT_PROFILE_ATOM_SENTINEL_V1) {
        char staged[64];
        size_t out_len = 0u;
        if (dict == NULL || payload[0] != RP13_ATOM_SENTINEL)
            return RP13_ATOM_ERR_REFERENCE;
        rp13_atom_result_t rc = rp13_atoms_decode_slot(
            dict, payload, dict->version, staged, sizeof(staged), &out_len);
        if (rc != RP13_ATOM_OK) return rc;
        (void)out_len;
        memcpy(page_slots[slot_id], staged, sizeof(staged));
        return RP13_ATOM_OK;
    }

    if (profile == RP13_SLOT_PROFILE_ATOM_BUNDLE_64X_V1) {
        uint64_t packed;
        uint16_t ids[3];
        rp13_atom_slice_t tokens[3] = {{NULL,0u},{NULL,0u},{NULL,0u}};
        rp13_atom_staged_write_t staged[RP13_ATOM_MAX_64X_WRITES];
        size_t token_count = 0u, write_count;
        int saw_padding = 0;
        if (dict == NULL || dict->index == NULL || dict->pool == NULL ||
            expand_fn == NULL || payload[0] != RP13_ATOM_SENTINEL ||
            dict->version < 2u || min_dict_version < 2u ||
            payload[1] == 0u || payload[1] < min_dict_version ||
            payload[1] != dict->version || dict->count > RP13_ATOM_MAX_14BIT)
            return RP13_ATOM_ERR_VERSION;

        packed = rp13_read_be48(payload + 2u);
        uint8_t variant = (uint8_t)((packed >> 42) & 0x3Fu);
        ids[0] = (uint16_t)((packed >> 28) & RP13_ATOM_MAX_14BIT);
        ids[1] = (uint16_t)((packed >> 14) & RP13_ATOM_MAX_14BIT);
        ids[2] = (uint16_t)(packed & RP13_ATOM_MAX_14BIT);
        if (ids[0] == 0u) return RP13_ATOM_ERR_REFERENCE;

        for (size_t i = 0; i < 3u; ++i) {
            if (ids[i] == 0u) { saw_padding = 1; continue; }
            if (saw_padding || ids[i] > dict->count)
                return RP13_ATOM_ERR_REFERENCE;
            uint16_t offset = read_be16(dict->index + ((size_t)ids[i] - 1u) * 4u);
            uint16_t length = read_be16(dict->index + ((size_t)ids[i] - 1u) * 4u + 2u);
            if ((size_t)offset + (size_t)length > dict->pool_len ||
                length == 0u || !valid_utf8(dict->pool + offset, length))
                return RP13_ATOM_ERR_BOUNDS;
            tokens[token_count].data = dict->pool + offset;
            tokens[token_count].len = length;
            ++token_count;
        }

        memset(staged, 0, sizeof(staged));
        write_count = expand_fn(variant, tokens, token_count, staged,
                                RP13_ATOM_MAX_64X_WRITES);
        if (write_count == 0u || write_count > RP13_ATOM_MAX_64X_WRITES)
            return RP13_ATOM_ERR_REFERENCE;

        for (size_t i = 0; i < write_count; ++i) {
            if (!rp13_slot_allowed(allowed_slot_bitmap, staged[i].slot_id) ||
                memchr(staged[i].text, '\\0', sizeof(staged[i].text)) == NULL ||
                !valid_utf8((const uint8_t *)staged[i].text, strlen(staged[i].text)))
                return RP13_ATOM_ERR_REFERENCE;
            for (size_t j = 0; j < i; ++j)
                if (staged[i].slot_id == staged[j].slot_id)
                    return RP13_ATOM_ERR_REFERENCE;
        }

        /* All validation has completed; the following fixed-size copies commit. */
        for (size_t i = 0; i < write_count; ++i)
            memcpy(page_slots[staged[i].slot_id], staged[i].text,
                   sizeof(staged[i].text));
        return RP13_ATOM_OK;
    }

    return RP13_ATOM_ERR_ARGUMENT;
}
