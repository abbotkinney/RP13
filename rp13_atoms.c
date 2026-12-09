#include "rp13_atoms.h"

#include <string.h>

#define RP13_ATOM_SENTINEL 0xFFu
#define RP13_MAX_ATOM_14 0x3FFFu
#define RP13_MAX_STAGED_WRITES 16u

static bool slot_allowed(const uint8_t bitmap[32], uint8_t slot) {
    return (bitmap[slot >> 3] & (uint8_t)(1u << (slot & 7u))) != 0u;
}

static uint16_t read_be16(const uint8_t *p) {
    return (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
}

static uint64_t read_be48(const uint8_t *p) {
    return ((uint64_t)p[0] << 40) | ((uint64_t)p[1] << 32) |
           ((uint64_t)p[2] << 24) | ((uint64_t)p[3] << 16) |
           ((uint64_t)p[4] << 8) | (uint64_t)p[5];
}

/* Strict UTF-8 validator; rejects overlong forms, surrogates and > U+10FFFF. */
static bool valid_utf8(const uint8_t *s, size_t n) {
    size_t i = 0;
    while (i < n) {
        uint8_t a = s[i++];
        if (a <= 0x7Fu) continue;
        if (a >= 0xC2u && a <= 0xDFu) {
            if (i >= n || (s[i++] & 0xC0u) != 0x80u) return false;
        } else if (a == 0xE0u) {
            if (i + 1 >= n || s[i] < 0xA0u || s[i] > 0xBFu ||
                (s[i + 1] & 0xC0u) != 0x80u) return false;
            i += 2;
        } else if ((a >= 0xE1u && a <= 0xECu) || (a >= 0xEEu && a <= 0xEFu)) {
            if (i + 1 >= n || (s[i] & 0xC0u) != 0x80u ||
                (s[i + 1] & 0xC0u) != 0x80u) return false;
            i += 2;
        } else if (a == 0xEDu) {
            if (i + 1 >= n || s[i] < 0x80u || s[i] > 0x9Fu ||
                (s[i + 1] & 0xC0u) != 0x80u) return false;
            i += 2;
        } else if (a == 0xF0u) {
            if (i + 2 >= n || s[i] < 0x90u || s[i] > 0xBFu ||
                (s[i + 1] & 0xC0u) != 0x80u ||
                (s[i + 2] & 0xC0u) != 0x80u) return false;
            i += 3;
        } else if (a >= 0xF1u && a <= 0xF3u) {
            if (i + 2 >= n || (s[i] & 0xC0u) != 0x80u ||
                (s[i + 1] & 0xC0u) != 0x80u ||
                (s[i + 2] & 0xC0u) != 0x80u) return false;
            i += 3;
        } else if (a == 0xF4u) {
            if (i + 2 >= n || s[i] < 0x80u || s[i] > 0x8Fu ||
                (s[i + 1] & 0xC0u) != 0x80u ||
                (s[i + 2] & 0xC0u) != 0x80u) return false;
            i += 3;
        } else {
            return false;
        }
    }
    return true;
}

static bool dictionary_entry(const rp13_atom_dict_t *dict, uint16_t id,
                             const char **out) {
    if (!dict || !dict->entries || id == 0u || id > dict->entry_count) return false;
    const char *value = dict->entries[id - 1u];
    if (!value) return false;
    size_t len = strlen(value);
    if (len == 0u || !valid_utf8((const uint8_t *)value, len)) return false;
    *out = value;
    return true;
}

rp13_atom_result_t rp13_apply_patch_ex_payload(
    const rp13_atom_dict_t *dict,
    const uint8_t payload[8],
    uint8_t slot_id,
    rp13_slot_profile_t profile,
    uint8_t min_dict_version,
    const uint8_t allowed_slot_bitmap[32],
    char page_slots[256][64],
    rp13_expand_64x_fn expand_fn
) {
    if (!payload || !allowed_slot_bitmap || !page_slots)
        return RP13_ATOM_DROP_MALFORMED;
    if (!slot_allowed(allowed_slot_bitmap, slot_id))
        return RP13_ATOM_DROP_PREREQ_MISMATCH;

    if (profile == RP13_SLOT_UTF8_LITERAL) {
        if (payload[0] == RP13_ATOM_SENTINEL) return RP13_ATOM_DROP_MALFORMED;
        size_t len = 0;
        while (len < 8u && payload[len] != 0u) ++len;
        if (!valid_utf8(payload, len)) return RP13_ATOM_DROP_MALFORMED;
        char staged[64] = {0};
        memcpy(staged, payload, len);
        memcpy(page_slots[slot_id], staged, sizeof(staged));
        return RP13_ATOM_APPLIED;
    }

    if (profile == RP13_SLOT_ATOM_SENTINEL_V1) {
        if (!dict || !dict->entries || payload[0] != RP13_ATOM_SENTINEL ||
            payload[1] == 0u || payload[1] != dict->dict_version)
            return RP13_ATOM_DROP_PREREQ_MISMATCH;
        uint16_t ids[3] = {
            read_be16(&payload[2]), read_be16(&payload[4]), read_be16(&payload[6])
        };
        if (ids[0] == 0u) return RP13_ATOM_DROP_PREREQ_MISMATCH;
        bool padding = false;
        const char *parts[3] = {NULL, NULL, NULL};
        size_t count = 0;
        for (size_t i = 0; i < 3u; ++i) {
            if (ids[i] == 0u) { padding = true; continue; }
            if (padding || !dictionary_entry(dict, ids[i], &parts[count]))
                return RP13_ATOM_DROP_PREREQ_MISMATCH;
            ++count;
        }
        char staged[64] = {0};
        size_t used = 0;
        for (size_t i = 0; i < count; ++i) {
            size_t len = strlen(parts[i]);
            if (i && used < sizeof(staged) - 1u) staged[used++] = ' ';
            if (len > sizeof(staged) - 1u - used)
                return RP13_ATOM_DROP_PREREQ_MISMATCH;
            memcpy(&staged[used], parts[i], len);
            used += len;
        }
        memcpy(page_slots[slot_id], staged, sizeof(staged));
        return RP13_ATOM_APPLIED;
    }

    if (profile == RP13_SLOT_ATOM_BUNDLE_64X_V1) {
        if (!dict || !dict->entries || !expand_fn ||
            payload[0] != RP13_ATOM_SENTINEL || dict->dict_version < 2u ||
            min_dict_version < 2u || payload[1] == 0u ||
            payload[1] < min_dict_version || payload[1] != dict->dict_version ||
            dict->entry_count > RP13_MAX_ATOM_14)
            return RP13_ATOM_DROP_PREREQ_MISMATCH;

        uint64_t packed = read_be48(&payload[2]);
        uint8_t variant = (uint8_t)((packed >> 42) & 0x3Fu);
        uint16_t ids[3] = {
            (uint16_t)((packed >> 28) & RP13_MAX_ATOM_14),
            (uint16_t)((packed >> 14) & RP13_MAX_ATOM_14),
            (uint16_t)(packed & RP13_MAX_ATOM_14)
        };
        if (ids[0] == 0u) return RP13_ATOM_DROP_PREREQ_MISMATCH;

        bool padding = false;
        const char *tokens[3] = {NULL, NULL, NULL};
        size_t token_count = 0;
        for (size_t i = 0; i < 3u; ++i) {
            if (ids[i] == 0u) { padding = true; continue; }
            if (padding || !dictionary_entry(dict, ids[i], &tokens[token_count]))
                return RP13_ATOM_DROP_PREREQ_MISMATCH;
            ++token_count;
        }

        rp13_staged_write_t staged[RP13_MAX_STAGED_WRITES];
        memset(staged, 0, sizeof(staged));
        size_t count = expand_fn(variant, tokens, token_count,
                                 staged, RP13_MAX_STAGED_WRITES);
        if (count == 0u || count > RP13_MAX_STAGED_WRITES)
            return RP13_ATOM_DROP_PREREQ_MISMATCH;

        for (size_t i = 0; i < count; ++i) {
            if (!slot_allowed(allowed_slot_bitmap, staged[i].slot_id) ||
                !memchr(staged[i].text, '\0', sizeof(staged[i].text)) ||
                !valid_utf8((const uint8_t *)staged[i].text,
                            strlen(staged[i].text)))
                return RP13_ATOM_DROP_PREREQ_MISMATCH;
            for (size_t j = 0; j < i; ++j)
                if (staged[i].slot_id == staged[j].slot_id)
                    return RP13_ATOM_DROP_PREREQ_MISMATCH;
        }

        /* No fallible validation remains: commit the staged set together. */
        for (size_t i = 0; i < count; ++i)
            memcpy(page_slots[staged[i].slot_id], staged[i].text,
                   sizeof(staged[i].text));
        return RP13_ATOM_APPLIED;
    }

    return RP13_ATOM_DROP_PREREQ_MISMATCH;
}
