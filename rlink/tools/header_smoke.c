#include "rlink/transport.h"
#include "rlink/route.h"
#include "rlink/spectrum.h"
#include "rlink/gateway.h"
#include "rlink/compression.h"

int main(void) {
    rlink_transport_caps_t caps = {0};
    rlink_route_record_t route = {0};
    rlink_spectrum_snapshot_t spectrum = {0};
    rlink_gateway_request_v1_t request = {0};
    rlink_compression_candidate_t candidate = {0};
    return (int)(caps.interface_id + route.interface_id + spectrum.interface_id
        + request.service_id + candidate.profile_id);
}
