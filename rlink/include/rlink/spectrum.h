#ifndef RLINK_SPECTRUM_H
#define RLINK_SPECTRUM_H
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint32_t interface_id;
    uint32_t hardware_id_hash;
    uint32_t supported_mode_mask;
    bool tx_enabled_by_policy;
    bool channel_busy_known;
    bool channel_busy;
    int16_t rssi_dbm;
    int16_t noise_floor_dbm;
    int16_t snr_db;
    uint32_t observed_at_ms;
    uint16_t confidence_permille;
    uint32_t airtime_budget_remaining_us;
    uint32_t max_single_tx_airtime_us;
} rlink_spectrum_snapshot_t;

typedef enum {
    RLINK_SPECTRUM_UNKNOWN = 0,
    RLINK_SPECTRUM_RECEIVE_ONLY = 1,
    RLINK_SPECTRUM_POLICY_AUTHORIZED = 2
} rlink_spectrum_state_t;

/*
 * This API reports hardware and policy state. It does not itself scan,
 * select frequencies, or enable transmission. Unknown policy fails closed.
 */
typedef struct {
    void *context;
    int (*get_snapshot)(void *context, rlink_spectrum_snapshot_t *out);
    rlink_spectrum_state_t (*get_state)(void *context, uint32_t interface_id);
} rlink_spectrum_provider_v1_t;

#ifdef __cplusplus
}
#endif
#endif
