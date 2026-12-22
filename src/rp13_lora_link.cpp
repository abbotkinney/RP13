#include <RadioLib.h>
#include "../rp13.h"

// Heltec WiFi LoRa 32 V3 example pinout only. Verify the exact board revision.
#define LORA_NSS 8
#define LORA_DIO1 14
#define LORA_RST 12
#define LORA_BUSY 13
#ifndef RP13_LINK_NODE_ID
#define RP13_LINK_NODE_ID 1
#endif

// Host-side ReliableLoRaSerialEndpoint wire contract:
//   serial: uint16 big-endian packet length, then one RL envelope
//   radio:  one RL envelope (13-byte RP13 DATA + 13-byte RL header/CRC)
// ACK/retry and duplicate suppression remain in the host PeerLink runtime.
static const uint8_t RL_MAGIC_0 = 'R';
static const uint8_t RL_MAGIC_1 = 'L';
static const uint8_t RL_VERSION = 1;
static const uint8_t RL_DATA = 1;
static const uint8_t RL_ACK = 2;
static const uint16_t RL_BROADCAST = 0xFFFF;
static const size_t RP13_FRAME_LEN = RP13_MTU;
static const size_t RP13_MNP_FRAME_LEN = RP13_MNP_MTU;
static const size_t RL_HEADER_LEN = 11;
static const size_t RL_CRC_LEN = 2;
static const size_t RL_MAX_PACKET = RL_HEADER_LEN + RP13_MNP_FRAME_LEN + RL_CRC_LEN;
static const uint32_t SERIAL_FRAME_TIMEOUT_MS = 1500;

SX1262 radio = new Module(LORA_NSS, LORA_DIO1, LORA_RST, LORA_BUSY);
volatile bool rxReady = false;

uint8_t serialPacket[RL_MAX_PACKET];
size_t serialUsed = 0;
uint16_t serialExpected = 0;
uint32_t serialLastByteAt = 0;

void onDio1() { rxReady = true; }

uint16_t readU16(const uint8_t *p) {
  return ((uint16_t)p[0] << 8) | p[1];
}

uint16_t crc16CcittFalse(const uint8_t *data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; ++i) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t bit = 0; bit < 8; ++bit)
      crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
  }
  return crc;
}

bool validRp13V1(const uint8_t *frame, size_t len) {
  if (len != RP13_FRAME_LEN && len != RP13_MNP_FRAME_LEN) return false;
  if (rp13_get_ver(frame[0]) != RP13_VER_V1) return false;
  switch (rp13_get_op(frame[0])) {
    case RP13_OP_HELLO: case RP13_OP_KEYFRAME: case RP13_OP_TABLE_PTR:
    case RP13_OP_FAX_DELTA: case RP13_OP_WEB_OPEN: case RP13_OP_WEB_PATCH:
    case RP13_OP_WEB_ACTION: case RP13_OP_WEB_PATCH_EX: return true;
    default: return false;
  }
}

bool validLinkPacket(const uint8_t *p, size_t len, bool fromSerial) {
  if (len != RL_HEADER_LEN + RP13_FRAME_LEN + RL_CRC_LEN &&
      len != RL_HEADER_LEN + RP13_MNP_FRAME_LEN + RL_CRC_LEN &&
      len != RL_HEADER_LEN + RL_CRC_LEN) return false;
  if (p[0] != RL_MAGIC_0 || p[1] != RL_MAGIC_1 || p[2] != RL_VERSION) return false;
  const uint8_t kind = p[3];
  const uint16_t source = readU16(p + 4);
  const uint16_t destination = readU16(p + 6);
  const uint8_t payloadLen = p[10];
  if (source == 0 || source == RL_BROADCAST || destination == 0) return false;
  if (kind == RL_DATA && payloadLen != RP13_FRAME_LEN && payloadLen != RP13_MNP_FRAME_LEN) return false;
  if (kind == RL_ACK && payloadLen != 0) return false;
  if (kind != RL_DATA && kind != RL_ACK) return false;
  if (len != RL_HEADER_LEN + payloadLen + RL_CRC_LEN) return false;
  if (crc16CcittFalse(p, len - 2) != readU16(p + len - 2)) return false;
  if (kind == RL_DATA && !validRp13V1(p + RL_HEADER_LEN, payloadLen)) return false;
  if (fromSerial) {
    // The host endpoint and radio bridge must use the same configured node ID.
    if (source != RP13_LINK_NODE_ID) return false;
  } else if (destination != RP13_LINK_NODE_ID && destination != RL_BROADCAST) {
    return false;
  }
  return true;
}

void writeSerialRecord(const uint8_t *packet, size_t len) {
  Serial.write((uint8_t)(len >> 8));
  Serial.write((uint8_t)(len & 0xFF));
  Serial.write(packet, len);
}

void processSerialByte(uint8_t value) {
  serialLastByteAt = millis();
  if (serialExpected == 0 && serialUsed < 2) {
    // First two bytes are the uint16 big-endian record length.
    if (serialUsed == 0) {
      serialPacket[0] = value;
      serialUsed = 1;
    } else {
      serialExpected = ((uint16_t)serialPacket[0] << 8) | value;
      serialUsed = 0;
      if (serialExpected < RL_HEADER_LEN + RL_CRC_LEN || serialExpected > RL_MAX_PACKET)
        serialExpected = 0;
    }
    return;
  }
  if (serialExpected > 0 && serialUsed < RL_MAX_PACKET) {
    serialPacket[serialUsed++] = value;
    if (serialUsed == serialExpected) {
      if (validLinkPacket(serialPacket, serialExpected, true)) {
        radio.standby();
        const int state = radio.transmit(serialPacket, serialExpected);
        if (state != RADIOLIB_ERR_NONE)
          Serial.printf("ERR radio_tx %d\n", state);
        radio.startReceive();
      } else {
        Serial.println("ERR invalid_link_packet");
      }
      serialUsed = 0;
      serialExpected = 0;
    }
  }
}

void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < 2000) {}
  int state = radio.begin(915.0, 500.0, 7, 5, 0x12, 10);
  if (state != RADIOLIB_ERR_NONE) {
    Serial.printf("Radio init failed: %d\n", state);
    while (true) delay(1000);
  }
  radio.setDio1Action(onDio1);
  radio.startReceive();
}

void loop() {
  while (Serial.available() > 0) processSerialByte((uint8_t)Serial.read());

  if ((serialExpected > 0 || serialUsed > 0) && millis() - serialLastByteAt > SERIAL_FRAME_TIMEOUT_MS) {
    serialUsed = 0;
    serialExpected = 0;
  }

  if (rxReady) {
    rxReady = false;
    const size_t len = radio.getPacketLength();
    uint8_t received[RL_MAX_PACKET];
    if (len <= RL_MAX_PACKET && len >= RL_HEADER_LEN + RL_CRC_LEN &&
        radio.readData(received, len) == RADIOLIB_ERR_NONE &&
        validLinkPacket(received, len, false)) {
      writeSerialRecord(received, len);
    } else {
      radio.readData(nullptr, 0);
    }
    radio.startReceive();
  }
}
