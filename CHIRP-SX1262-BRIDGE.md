# CDF v1 SX1262 receive-only serial bridge

This receive-only adapter joins an SX1262 LoRa receiver to the existing CDF software transport while keeping RP13's original fixed 13-byte protocol unchanged. It does not transmit.

## Data path

peer SX1262 packet → this firmware → 2-byte big-endian length prefix → USB CDC/UART → `SerialPacketTransport` → CDF reassembly → LWeb resource adapter

The serial record format is exactly the one implemented by `chirp_data_serial.py`: a two-byte unsigned big-endian length followed by one complete packet. The bridge accepts only valid CDF v1 packets and preserves their bytes. It does not translate CDF into commands, add ACKs, or require discovery.

## Radio packet budget

The receiver uses a conservative 255-byte complete radio-packet ceiling. CDF has a 13-byte header, so the maximum CDF payload on this bridge is **242 bytes**. The host must configure `SerialPacketTransport(max_packet_size=255)`; `FragmentAssembler` reassembles larger objects.

This is a bridge-side ceiling, not a claim that every carrier board, regulatory profile, or PHY configuration achieves that throughput. Actual airtime, regional duty-cycle rules, and the module's configured PHY remain controlling.

## Board pinouts: do not guess

The sketch is intentionally compile-time configured and refuses to build without explicit `NSS`, `DIO1`, `RST`, and `BUSY` pins plus a complete PHY profile. It uses the MCU's default `SPI` peripheral. It does **not** reuse the Heltec WiFi LoRa 32 V3 pins from `rp13_lora_bridge.ino`.

Seeed sells materially different XIAO + Wio-SX1262 combinations:

- XIAO ESP32-S3 + Wio-SX1262: [Seeed setup guide](https://wiki.seeedstudio.com/xiao_esp32s3_%26_wio_SX1262_kit_for_meshtastic/).
- XIAO nRF52840 + Wio-SX1262: [Seeed setup guide](https://wiki.seeedstudio.com/xiao_nrf52840%26_wio_SX1262_kit_for_meshtastic/).

Seeed explicitly warns that the SX1262 module pin configuration differs between these kits. The nRF52840 and ESP32-S3 kits are not interchangeable at the pin-definition level. The bare Wio-SX1262 module datasheet is not a substitute for the host carrier's MCU-to-module pin map.

Therefore this repository does not publish a guessed ready-to-flash pin profile. Before enabling a board profile, verify its exact kit revision and the MCU-to-module SPI, NSS, DIO1, reset, busy, RF-switch, and TCXO connections against that kit's schematic. The sketch's `setDio2AsRfSwitch(true)` is appropriate only where the carrier/module wiring follows that SX1262 RF-switch arrangement; change the radio initialization for a carrier with a separate RF switch or a different TCXO arrangement.

## Build configuration

Install the Arduino RadioLib library and select the exact XIAO board package. Supply these build definitions through the board's build configuration:

- `CDF_LORA_NSS`
- `CDF_LORA_DIO1`
- `CDF_LORA_RST`
- `CDF_LORA_BUSY`
- `CDF_LORA_FREQ_MHZ`
- `CDF_LORA_BW_KHZ`
- `CDF_LORA_SF`
- `CDF_LORA_CR`

Optional: `CDF_LORA_POWER_DBM` (default 10), `CDF_LORA_SYNC_WORD` (default 0x12), and `CDF_LORA_PREAMBLE` (default 8).

The sketch intentionally has no default frequency. Select a frequency and power that are permitted for the operating region and the exact module/antenna. Do not transmit without the correct antenna attached.

## Serial protocol behavior

- USB serial runs at 115200 baud.
- Each outbound host record is `length:u16be || CDF packet`.
- Each received radio packet is emitted as the same length-prefixed serial record.
- No text diagnostics are printed on the binary serial stream.
- Invalid lengths are discarded; invalid CDF headers are not transmitted or forwarded.
- The radio path is half-duplex: one host packet is transmitted, then receive mode resumes.
- The sketch does not implement queueing, store-and-forward, mesh routing, retransmission, or authenticated identity.

## Safety and trust boundary

CDF v1 is plaintext and unauthenticated. Do not send secrets and do not treat source/destination labels as identity proof. Ghost-SDR remains responsible for authenticated/encrypted messaging, replay protection, identity, authorization, and routing. This bridge is a raw packet adapter only.

RF transmission is deliberately disabled. `CDF_ENABLE_RF_TX` defaults to `0`; setting it to `1` causes a compile-time error. There is no station-identification scheduler in this sketch, so it must not be changed to transmit until a compliant callsign identification mechanism, interval/end-of-communication behavior, permitted emission, and exact band plan have been implemented and reviewed. A callsign field in an application JSON object is not on-air station identification.

No physical radio reception or board-level test is claimed by this source commit. Automated software tests cover the host serial framing and CDF codec; hardware validation must wait until the exact Seeed kit revision and its pin map are confirmed.
