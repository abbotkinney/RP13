#include <Arduino.h>
#include <SPI.h>
#include <RadioLib.h>

// CDF v1 USB CDC/UART <-> SX1262 packet bridge.
//
// This sketch deliberately has NO guessed board pinout. Define the four
// module-control pins and regional radio profile in the board build flags.
// Example build flags are documented in CHIRP-SX1262-BRIDGE.md.
//
// Required build defines:
//   CDF_LORA_NSS, CDF_LORA_DIO1, CDF_LORA_RST, CDF_LORA_BUSY
//   CDF_LORA_FREQ_MHZ, CDF_LORA_BW_KHZ, CDF_LORA_SF, CDF_LORA_CR
// Optional:
//   CDF_LORA_POWER_DBM (default 10)
//   CDF_LORA_SYNC_WORD (default 0x12)
//   CDF_LORA_PREAMBLE (default 8)
//
// Serial framing is identical to chirp_data_serial.py:
//   uint16 big-endian packet length, followed by exactly that many bytes.
// The complete CDF packet (header + payload) must fit the radio's 255-byte
// SX1262 packet buffer. This leaves at most 242 CDF payload bytes.
//
// No diagnostic text is written to Serial: it is a binary packet stream.
#if !defined(CDF_LORA_NSS) || !defined(CDF_LORA_DIO1) || \
    !defined(CDF_LORA_RST) || !defined(CDF_LORA_BUSY)
#error "Define the SX1262 NSS, DIO1, RST and BUSY pins for the exact board."
#endif
#if !defined(CDF_LORA_FREQ_MHZ) || !defined(CDF_LORA_BW_KHZ) || \
    !defined(CDF_LORA_SF) || !defined(CDF_LORA_CR)
#error "Define a legally permitted frequency and complete LoRa PHY profile."
#endif

// Receive-only safety profile. RF transmission remains disabled until a
// separate station-identification scheduler is implemented and configured.
#ifndef CDF_ENABLE_RF_TX
#define CDF_ENABLE_RF_TX 0
#endif
#if CDF_ENABLE_RF_TX
#error "CDF RF TX is disabled: implement and verify legal station identification before enabling transmission."
#endif

#ifndef CDF_LORA_POWER_DBM
#define CDF_LORA_POWER_DBM 10
#endif
#ifndef CDF_LORA_SYNC_WORD
#define CDF_LORA_SYNC_WORD 0x12
#endif
#ifndef CDF_LORA_PREAMBLE
#define CDF_LORA_PREAMBLE 8
#endif

static constexpr uint16_t SERIAL_MAX_PACKET = 255;
static constexpr uint16_t RADIO_MAX_PACKET = 255;
static constexpr uint8_t CDF_HEADER_SIZE = 13;
static constexpr uint8_t CDF_MAGIC = 0xC7;
static constexpr uint8_t CDF_VERSION = 0x01;

SX1262 radio = new Module(
    CDF_LORA_NSS, CDF_LORA_DIO1, CDF_LORA_RST, CDF_LORA_BUSY);

static volatile bool rxReady = false;
static uint8_t serialPacket[SERIAL_MAX_PACKET];
static uint16_t serialExpected = 0;
static uint16_t serialUsed = 0;
static uint16_t serialDiscard = 0;
static uint8_t serialLengthBytes[2];
static uint8_t serialLengthUsed = 0;

void onRadioPacket() { rxReady = true; }

static bool isCdfPacket(const uint8_t *packet, uint16_t length) {
  if (length < CDF_HEADER_SIZE + 1 || length > RADIO_MAX_PACKET) return false;
  if (packet[0] != CDF_MAGIC || packet[1] != CDF_VERSION) return false;
  if (packet[3] & 0xFE) return false;  // only receipt-request bit is defined
  if (packet[12] == 0) return false;
  if (length != CDF_HEADER_SIZE + packet[12]) return false;
  if (packet[10] >= packet[11] || packet[11] == 0) return false;
  return true;
}

static void writeSerialPacket(const uint8_t *packet, uint16_t length) {
  uint8_t prefix[2] = {
    static_cast<uint8_t>((length >> 8) & 0xFF),
    static_cast<uint8_t>(length & 0xFF)
  };
  Serial.write(prefix, sizeof(prefix));
  Serial.write(packet, length);
  Serial.flush();
}

static void resumeReceive() {
  rxReady = false;
  radio.startReceive();
}

static void handleSerialPacket() {
  // Fail closed: host-to-radio forwarding is intentionally disabled.
  // This adapter only receives CDF packets and forwards them to USB serial.
  (void)isCdfPacket(serialPacket, serialExpected);
}

static void pollSerial() {
  while (Serial.available() > 0) {
    const uint8_t value = static_cast<uint8_t>(Serial.read());

    if (serialDiscard > 0) {
      --serialDiscard;
      continue;
    }

    if (serialExpected == 0) {
      serialLengthBytes[serialLengthUsed++] = value;
      if (serialLengthUsed < 2) continue;

      serialExpected = (static_cast<uint16_t>(serialLengthBytes[0]) << 8) |
                       serialLengthBytes[1];
      serialLengthUsed = 0;

      if (serialExpected < CDF_HEADER_SIZE + 1 ||
          serialExpected > SERIAL_MAX_PACKET) {
        serialDiscard = serialExpected;
        serialExpected = 0;
      }
      continue;
    }

    serialPacket[serialUsed++] = value;
    if (serialUsed == serialExpected) {
      handleSerialPacket();
      serialExpected = 0;
      serialUsed = 0;
    }
  }
}

static void pollRadio() {
  if (!rxReady) return;
  rxReady = false;

  const size_t length = radio.getPacketLength();
  if (length > 0 && length <= RADIO_MAX_PACKET) {
    uint8_t packet[RADIO_MAX_PACKET];
    const int state = radio.readData(packet, length);
    if (state == RADIOLIB_ERR_NONE &&
        isCdfPacket(packet, static_cast<uint16_t>(length))) {
      writeSerialPacket(packet, static_cast<uint16_t>(length));
    }
  } else {
    // Oversized/empty radio frames are ignored; receive mode is restarted.
    // SX1262 packet length is hardware-bounded to its supported buffer size.
  }

  radio.startReceive();
}

void setup() {
  Serial.begin(115200);
  SPI.begin();

  // SX1262 DIO2 controls the RF switch on the standard reference module.
  // Do not copy this profile to a different carrier board without checking
  // its RF-switch/TCXO wiring and RadioLib board configuration.
  radio.setDio2AsRfSwitch(true);
  int state = radio.begin(
      CDF_LORA_FREQ_MHZ,
      CDF_LORA_BW_KHZ,
      CDF_LORA_SF,
      CDF_LORA_CR,
      CDF_LORA_SYNC_WORD,
      CDF_LORA_POWER_DBM,
      CDF_LORA_PREAMBLE);
  if (state != RADIOLIB_ERR_NONE) {
    // Keep USB serial binary-clean; remain silent and do not transmit.
    while (true) delay(1000);
  }

  radio.setDio1Action(onRadioPacket);
  radio.startReceive();
}

void loop() {
  pollSerial();
  pollRadio();
}
