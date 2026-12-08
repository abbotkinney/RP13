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
