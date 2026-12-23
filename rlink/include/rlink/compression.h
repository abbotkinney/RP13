#ifndef RLINK_COMPRESSION_H
#define RLINK_COMPRESSION_H
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint16_t profile_id;
    uint32_t dictionary_id;
    uint32_t input_bytes;
    uint32_t estimated_output_bytes;
    bool dictionary_compatible;
    bool deterministic_cpu_available;
    bool advisory_accelerator_used;
} rlink_compression_candidate_t;

/* The CPU path is authoritative. GPU/WebGPU may rank candidates, never define wire bytes. */
typedef struct {
    void *context;
    int (*choose_profile)(
        void *context,
        const rlink_compression_candidate_t *candidates,
        uint16_t candidate_count,
        uint32_t transport_mtu_bytes,
        uint16_t *selected_profile_id);
} rlink_compression_provider_v1_t;

#ifdef __cplusplus
}
#endif
#endif
