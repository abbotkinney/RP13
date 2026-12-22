#ifndef RP13_H
#define RP13_H
#include <stdint.h>
#include <stddef.h>
#define RP13_MTU 13u /* original RP-13 bytes */
#define RP13_MNP_MTU 14u /* RP-13 bytes plus trailing MNP bridge */
#define RP13_MNP_BRIDGE_OFFSET 13u
#define RP13_VER_V1 0u
#define RP13_VER_V2_ENC 1u /* reserved; 19-byte profile not specified */
#define RP13_VER_SHIFT 6u
#define RP13_VER_MASK 0xC0u
#define RP13_OP_MASK 0x3Fu
#define RP13_OP_HELLO 0x01u
#define RP13_OP_KEYFRAME 0x10u
#define RP13_OP_TABLE_PTR 0x11u
#define RP13_OP_FAX_DELTA 0x12u
#define RP13_OP_WEB_OPEN 0x20u
#define RP13_OP_WEB_PATCH 0x21u
#define RP13_OP_WEB_ACTION 0x22u
#define RP13_OP_WEB_PATCH_EX 0x23u /* Host-attributed LWeb13 DOM patch */
#define RP13_CAP_GPS 0x0001u
#define RP13_CAP_TABLE 0x0002u
#define RP13_CAP_FAX 0x0004u
#define RP13_CAP_WEB 0x0008u
#define RP13_CAP_RELAY 0x0010u
#pragma pack(push,1)
typedef struct { uint8_t ver_op; uint8_t body[12]; } rp13_frame_t;
typedef struct { uint8_t ver_op; uint8_t node_id_be[2]; uint8_t caps_be[2]; uint8_t table_hash_be[4]; uint8_t uptime_be[4]; } rp13_hello_t;
typedef struct { uint8_t ver_op; uint8_t node_id_be[2]; uint8_t lat_e7_be[4]; uint8_t lon_e7_be[4]; uint8_t tick_be[2]; } rp13_keyframe_t;
typedef struct { uint8_t ver_op; uint8_t anchor_idx_be[2]; uint8_t dx_be[2]; uint8_t dy_be[2]; uint8_t state_id_be[2]; uint8_t aux[4]; } rp13_table_ptr_t;
typedef struct { uint8_t ver_op; uint8_t row_y_be[2]; uint8_t xor_mask[10]; } rp13_fax_delta_t;
typedef struct { uint8_t ver_op; uint8_t page_id; uint8_t tpl_id; uint8_t node_id_be[2]; uint8_t theme; uint8_t flags; uint8_t slug_short[6]; } rp13_web_open_t;
typedef struct { uint8_t ver_op; uint8_t page_id; uint8_t slot_id; uint8_t chunk_idx; uint8_t utf8_bytes[9]; } rp13_web_patch_t;
typedef struct { uint8_t ver_op; uint8_t page_id; uint8_t btn_id; uint8_t sender_id_be[2]; uint8_t arg_bytes[8]; } rp13_web_action_t;
typedef struct { uint8_t ver_op; uint8_t node_id_be[2]; uint8_t page_id; uint8_t slot_id; uint8_t utf8_bytes[8]; } rp13_web_patch_ex_t;
#pragma pack(pop)
#pragma pack(push,1)
typedef struct { rp13_frame_t rp13; uint8_t mnp_bridge; } rp13_mnp_frame_t;
#pragma pack(pop)
#if defined(__cplusplus)
static_assert(sizeof(rp13_mnp_frame_t)==14,"RP-13 plus MNP bridge size");
static_assert(sizeof(rp13_frame_t)==13,"frame size");
static_assert(sizeof(rp13_hello_t)==13,"hello size");
static_assert(sizeof(rp13_keyframe_t)==13,"keyframe size");
static_assert(sizeof(rp13_table_ptr_t)==13,"table ptr size");
static_assert(sizeof(rp13_fax_delta_t)==13,"fax size");
static_assert(sizeof(rp13_web_open_t)==13,"web open size");
static_assert(sizeof(rp13_web_patch_t)==13,"web patch size");
static_assert(sizeof(rp13_web_action_t)==13,"web action size");
static_assert(sizeof(rp13_web_patch_ex_t)==13,"web patch ex size");
#endif
static inline uint8_t rp13_mnp_pack_bridge(uint8_t verb,uint8_t polarity,uint8_t context){
  return (uint8_t)(((verb & 0x0fu) << 4) | ((polarity & 0x01u) << 3) | (context & 0x07u));
}
static inline uint8_t rp13_mnp_verb(uint8_t bridge){return (uint8_t)((bridge>>4)&0x0fu);}
static inline uint8_t rp13_mnp_polarity(uint8_t bridge){return (uint8_t)((bridge>>3)&0x01u);}
static inline uint8_t rp13_mnp_context(uint8_t bridge){return (uint8_t)(bridge&0x07u);}
static inline uint8_t rp13_make_ver_op(uint8_t ver,uint8_t op){return (uint8_t)(((ver&3u)<<6)|(op&0x3fu));}
static inline uint8_t rp13_get_ver(uint8_t b){return (uint8_t)((b&RP13_VER_MASK)>>6);}
static inline uint8_t rp13_get_op(uint8_t b){return (uint8_t)(b&RP13_OP_MASK);}
#endif
