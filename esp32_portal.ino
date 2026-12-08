/*
 * RP-13 / LWeb13 ESP32 captive portal + LoRa bridge
 * Target: Heltec WiFi LoRa 32 V3 (SX1262) pinout; verify exact board revision.
 * Experimental example only. No FCC/regulatory compliance is implied.
 *
 * Dependencies: Arduino-ESP32, RadioLib, ESPAsyncWebServer, AsyncTCP,
 * DNSServer, WiFiUdp. This file is a bring-up skeleton, not hardware-verified.
 */
#include <Arduino.h>
#include <WiFi.h>
#include <DNSServer.h>
#include <WiFiUdp.h>
#include <ESPAsyncWebServer.h>
#include <RadioLib.h>
#include <SPI.h>
#include <string.h>
#include "rp13.h"
#include "src/rp13_atoms.h"
#include "src/rp13_atoms_default.h"

#ifndef RP13_OP_WEB_PATCH_EX
#define RP13_OP_WEB_PATCH_EX 0x23u
#endif

// Board selection is supplied by platformio.ini. Per-pin fallbacks keep the
// sketch usable in Arduino IDE for the Heltec WiFi LoRa 32 V3.
#if defined(BOARD_XIAO_S3_B2B)
  #ifndef LORA_NSS
    #define LORA_NSS 41
  #endif
  #ifndef LORA_DIO1
    #define LORA_DIO1 39
  #endif
  #ifndef LORA_RST
    #define LORA_RST 42
  #endif
  #ifndef LORA_BUSY
    #define LORA_BUSY 40
  #endif
  #ifndef LORA_SCK
    #define LORA_SCK 7
  #endif
  #ifndef LORA_MISO
    #define LORA_MISO 8
  #endif
  #ifndef LORA_MOSI
    #define LORA_MOSI 9
  #endif
  #define RP13_XIAO_EXTERNAL_RF_SWITCH 1
#elif defined(BOARD_HELTEC_V3)
  #ifndef LORA_NSS
    #define LORA_NSS 8
  #endif
  #ifndef LORA_DIO1
    #define LORA_DIO1 14
  #endif
  #ifndef LORA_RST
    #define LORA_RST 12
  #endif
  #ifndef LORA_BUSY
    #define LORA_BUSY 13
  #endif
  #ifndef LORA_SCK
    #define LORA_SCK 9
  #endif
  #ifndef LORA_MISO
    #define LORA_MISO 11
  #endif
  #ifndef LORA_MOSI
    #define LORA_MOSI 10
  #endif
  #define RP13_HELTEC_DIO2_RF_SWITCH 1
#else
  // Arduino IDE fallback: Heltec WiFi LoRa 32 V3 pinout.
  #ifndef LORA_NSS
    #define LORA_NSS 8
  #endif
  #ifndef LORA_DIO1
    #define LORA_DIO1 14
  #endif
  #ifndef LORA_RST
    #define LORA_RST 12
  #endif
  #ifndef LORA_BUSY
    #define LORA_BUSY 13
  #endif
  #ifndef LORA_SCK
    #define LORA_SCK 9
  #endif
  #ifndef LORA_MISO
    #define LORA_MISO 11
  #endif
  #ifndef LORA_MOSI
    #define LORA_MOSI 10
  #endif
  #define RP13_HELTEC_DIO2_RF_SWITCH 1
#endif

#if defined(RP13_XIAO_EXTERNAL_RF_SWITCH)
// Wio-SX1262 B2B RF_SW is a single external input: HIGH in RX, LOW in TX.
static const uint32_t xiaoRfSwitchPins[Module::RFSWITCH_MAX_PINS] = {
  38, RADIOLIB_NC, RADIOLIB_NC, RADIOLIB_NC, RADIOLIB_NC
};
static const Module::RfSwitchMode_t xiaoRfSwitchTable[] = {
  {Module::MODE_IDLE, {LOW, LOW, LOW, LOW, LOW}},
  {Module::MODE_RX,   {HIGH, LOW, LOW, LOW, LOW}},
  {Module::MODE_TX,   {LOW, LOW, LOW, LOW, LOW}},
  Module::END_OF_MODE_TABLE
};
#endif

constexpr float PHY_FREQ_MHZ = 915.0f;
constexpr float PHY_BW_KHZ = 500.0f;
constexpr uint8_t PHY_SF = 7;
constexpr uint8_t PHY_CR = 5;
constexpr uint8_t PHY_SYNC_WORD = 0x12;
constexpr int8_t PHY_POWER_DBM = 10;

constexpr uint16_t UDP_PORT = 9150;
constexpr bool RELAY_ENABLED = true;
constexpr uint32_t SITE_LEASE_MS = 60000;
constexpr uint32_t TX_BUDGET_MS = 150; // Application guardrail, not a regulatory safe harbor.
constexpr uint32_t BUDGET_WINDOW_MS = 10000;
constexpr size_t DEDUP_SLOTS = 24;
constexpr size_t MAX_SITES = 8;
constexpr size_t TX_Q_SIZE = 16;

const char *AP_SSID = "RP13-Mesh";
const IPAddress AP_IP(192, 168, 4, 1);

SX1262 radio = new Module(LORA_NSS, LORA_DIO1, LORA_RST, LORA_BUSY);
DNSServer dnsServer;
AsyncWebServer server(80);
AsyncWebSocket ws("/ws");
WiFiUDP udp;

enum RadioIrq : uint8_t { IRQ_NONE = 0, IRQ_RX = 1, IRQ_TX = 2, IRQ_CAD = 4 };
volatile uint8_t radioIrq = IRQ_NONE;
void IRAM_ATTR onDio1() {
  // DIO1 is shared by RX-done, TX-done and CAD-done; serviceRadio interprets
  // the event according to the active radio state.
  radioIrq = (uint8_t)(radioIrq | 1u);
}

struct DedupEntry { bool valid; uint32_t hash; uint8_t frame[RP13_MTU]; };
DedupEntry dedupRing[DEDUP_SLOTS] = {};
size_t dedupHead = 0;

uint32_t fnv1a13(const uint8_t *p) {
  uint32_t h = 2166136261u;
  for (size_t i = 0; i < RP13_MTU; ++i) { h ^= p[i]; h *= 16777619u; }
  return h;
}
bool seenOrRecord13(const uint8_t *p) {
  const uint32_t h = fnv1a13(p);
  for (size_t i = 0; i < DEDUP_SLOTS; ++i) {
    if (dedupRing[i].valid && dedupRing[i].hash == h &&
        memcmp(dedupRing[i].frame, p, RP13_MTU) == 0) return true;
  }
  dedupRing[dedupHead].valid = true;
  dedupRing[dedupHead].hash = h;
  memcpy(dedupRing[dedupHead].frame, p, RP13_MTU);
  dedupHead = (dedupHead + 1) % DEDUP_SLOTS;
  return false;
}

struct LWebSite {
  bool active;
  uint16_t node_id;
  uint8_t page_id;
  uint8_t template_id;
  char slug[7];
  char slot1[64];
  char slot2[64];
  uint32_t last_seen_ms;
};
LWebSite siteDir[MAX_SITES] = {};
rp13_atom_dictionary_t atomDictionary = {};

void expireStaleSites(uint32_t now) {
  for (size_t i = 0; i < MAX_SITES; ++i)
    if (siteDir[i].active && (uint32_t)(now - siteDir[i].last_seen_ms) > SITE_LEASE_MS)
      siteDir[i].active = false;
}
LWebSite *findSite(uint16_t node, uint8_t page) {
  for (size_t i = 0; i < MAX_SITES; ++i)
    if (siteDir[i].active && siteDir[i].node_id == node && siteDir[i].page_id == page)
      return &siteDir[i];
  return nullptr;
}
LWebSite *upsertSite(uint16_t node, uint8_t page, uint8_t templateId, uint32_t now) {
  if (LWebSite *s = findSite(node, page)) { s->last_seen_ms = now; return s; }
  int target = -1;
  uint32_t oldestAge = 0;
  for (size_t i = 0; i < MAX_SITES; ++i) {
    if (!siteDir[i].active) { target = (int)i; break; }
    uint32_t age = now - siteDir[i].last_seen_ms;
    if (target < 0 || age > oldestAge) { target = (int)i; oldestAge = age; }
  }
  if (target < 0) return nullptr;
  memset(&siteDir[target], 0, sizeof(siteDir[target]));
  LWebSite *s = &siteDir[target];
  s->active = true; s->node_id = node; s->page_id = page; s->template_id = templateId;
  memcpy(s->slug, "home", 5); s->last_seen_ms = now;
  return s;
}
void copySafeAscii(char *dst, size_t cap, const uint8_t *src, size_t n) {
  if (!cap) return;
  size_t out = 0;
  for (size_t i = 0; i < n && out + 1 < cap && src[i] != 0; ++i) {
    uint8_t c = src[i];
    dst[out++] = (c >= 0x20 && c <= 0x7e) ? (char)c : '?';
  }
  dst[out] = '\0';
}
void indexWebFrame(const uint8_t *p, uint32_t now) {
  const uint8_t op = rp13_get_op(p[0]);
  if (op == RP13_OP_WEB_OPEN) {
    const uint8_t page = p[1];
    const uint16_t node = ((uint16_t)p[3] << 8) | p[4];
    if (node == 0 || node == 0xffff) return;
    const uint8_t templateId = p[2];
    LWebSite *s = upsertSite(node, page, templateId, now);
    if (!s) return;
    copySafeAscii(s->slug, sizeof(s->slug), p + 7, 6);
    if (!s->slug[0]) memcpy(s->slug, "home", 5);
  } else if (op == RP13_OP_WEB_PATCH_EX) {
    const uint16_t node = ((uint16_t)p[1] << 8) | p[2];
    const uint8_t page = p[3], slot = p[4];
    if (node == 0 || node == 0xffff) return;
    // 0x23 updates only an already advertised exact host/page pair.
    LWebSite *s = findSite(node, page);
    if (!s) return;
    s->last_seen_ms = now;
    char decoded[64]; size_t decodedLen = 0;
    // Template 1 explicitly declares slots 1 and 2 as atom-sentinel-v1.
    // Other templates retain bounded literal UTF-8 behavior.
    const bool atomSlot = (s->template_id == 1u && (slot == 1u || slot == 2u));
    if (slot == 1 || slot == 2) {
      if (atomSlot && p[5] == RP13_ATOM_SENTINEL) {
        if (rp13_atoms_decode_slot(&atomDictionary, p + 5,
            RP13_ATOMS_DEFAULT_VERSION, decoded, sizeof(decoded), &decodedLen) != RP13_ATOM_OK)
          return;
        if (slot == 1) memcpy(s->slot1, decoded, decodedLen + 1u);
        if (slot == 2) memcpy(s->slot2, decoded, decodedLen + 1u);
      } else {
        if (p[5] == RP13_ATOM_SENTINEL) return; // undeclared encoding: fail closed
        if (slot == 1) copySafeAscii(s->slot1, sizeof(s->slot1), p + 5, 8);
        if (slot == 2) copySafeAscii(s->slot2, sizeof(s->slot2), p + 5, 8);
      }
    }
  } else if (op == RP13_OP_WEB_PATCH) {
    const uint8_t page = p[1], slot = p[2];
    LWebSite *match = nullptr;
    size_t matches = 0;
    for (size_t i = 0; i < MAX_SITES; ++i)
      if (siteDir[i].active && siteDir[i].page_id == page) { match = &siteDir[i]; ++matches; }
    if (matches != 1 || !match) return;
    match->last_seen_ms = now;
    if (slot == 1) copySafeAscii(match->slot1, sizeof(match->slot1), p + 4, 9);
    if (slot == 2) copySafeAscii(match->slot2, sizeof(match->slot2), p + 4, 9);
  }
}

String jsonEscape(const char *s) {
  String out; out.reserve(strlen(s) + 8);
  for (size_t i = 0; s[i]; ++i) {
    const uint8_t c = (uint8_t)s[i];
    if (c == '\\') out += "\\\\";
    else if (c == '"') out += "\\\"";
    else if (c < 0x20) out += ' ';
    else out += (char)c;
  }
  return out;
}

struct TxItem { bool used; bool high; uint8_t frame[RP13_MTU]; };
TxItem txQueue[TX_Q_SIZE] = {};
TxItem activeTx = {};
bool activeTxValid = false;
uint32_t statRxOk = 0, statTxOk = 0, statCadBusy = 0, statDrops = 0;
uint32_t budgetStart = 0, airtimeUsedMs = 0, txStartMs = 0;
uint32_t backoffUntil = 0;
uint8_t cadAttempts = 0;

enum class RadioState : uint8_t { RX, CAD, BACKOFF, TX };
RadioState radioState = RadioState::RX;
bool radioReady = false;

bool isHighPriorityOp(uint8_t op) {
  return op == RP13_OP_HELLO || op == RP13_OP_KEYFRAME ||
         op == RP13_OP_TABLE_PTR || op == RP13_OP_WEB_OPEN ||
         op == RP13_OP_WEB_ACTION || op == RP13_OP_WEB_PATCH_EX;
}
bool shouldRelayOp(uint8_t op) {
  return op == RP13_OP_HELLO || op == RP13_OP_KEYFRAME ||
         op == RP13_OP_TABLE_PTR || op == RP13_OP_WEB_OPEN ||
         op == RP13_OP_WEB_ACTION || op == RP13_OP_WEB_PATCH_EX;
}
bool validFrame(const uint8_t *p) {
  if (rp13_get_ver(p[0]) != RP13_VER_V1) return false;
  switch (rp13_get_op(p[0])) {
    case RP13_OP_HELLO: case RP13_OP_KEYFRAME: case RP13_OP_TABLE_PTR:
    case RP13_OP_FAX_DELTA: case RP13_OP_WEB_OPEN: case RP13_OP_WEB_PATCH:
    case RP13_OP_WEB_ACTION: case RP13_OP_WEB_PATCH_EX: return true;
    default: return false;
  }
}
bool enqueueTx(const uint8_t *p) {
  if (!validFrame(p)) { ++statDrops; return false; }
  const bool high = isHighPriorityOp(rp13_get_op(p[0]));
  for (size_t i = 0; i < TX_Q_SIZE; ++i) if (!txQueue[i].used) {
    txQueue[i].used = true; txQueue[i].high = high;
    memcpy(txQueue[i].frame, p, RP13_MTU); return true;
  }
  if (high) for (size_t i = 0; i < TX_Q_SIZE; ++i) if (txQueue[i].used && !txQueue[i].high) {
    txQueue[i].high = true; memcpy(txQueue[i].frame, p, RP13_MTU); ++statDrops; return true;
  }
  ++statDrops; return false;
}
bool dequeueTx(TxItem &out) {
  for (int pass = 0; pass < 2; ++pass)
    for (size_t i = 0; i < TX_Q_SIZE; ++i)
      if (txQueue[i].used && (pass == 1 || txQueue[i].high)) {
        out = txQueue[i]; txQueue[i].used = false; return true;
      }
  return false;
}
void startRx() {
  radioState = RadioState::RX;
  radioIrq = IRQ_NONE;
  if (radioReady) radio.startReceive();
}
void publishFrame(const uint8_t *p) {
  ws.binaryAll(p, RP13_MTU);
  udp.beginPacket(IPAddress(192,168,4,255), UDP_PORT);
  udp.write(p, RP13_MTU);
  udp.endPacket();
  Serial.write(p, RP13_MTU);
}
void acceptFrame(const uint8_t *p, uint32_t now, bool fromRf) {
  if (!validFrame(p) || seenOrRecord13(p)) return;
  if (fromRf) ++statRxOk;
  indexWebFrame(p, now);
  publishFrame(p);
  if (RELAY_ENABLED && fromRf && shouldRelayOp(rp13_get_op(p[0]))) enqueueTx(p);
}

void serviceRadio(uint32_t now) {
  if (!radioReady) return;
  if ((uint32_t)(now - budgetStart) >= BUDGET_WINDOW_MS) {
    budgetStart = now; airtimeUsedMs = 0;
  }
  const bool irq = radioIrq != IRQ_NONE;
  switch (radioState) {
    case RadioState::RX:
      if (irq) {
        radioIrq = IRQ_NONE;
        const size_t len = radio.getPacketLength();
        uint8_t rx[RP13_MTU];
        if (len == RP13_MTU && radio.readData(rx, RP13_MTU) == RADIOLIB_ERR_NONE)
          acceptFrame(rx, now, true);

        radio.startReceive();
      } else if (airtimeUsedMs < TX_BUDGET_MS && dequeueTx(activeTx)) {
        activeTxValid = true; cadAttempts = 0;
        radioIrq = IRQ_NONE;
        if (radio.startChannelScan() == RADIOLIB_ERR_NONE) radioState = RadioState::CAD;
        else { ++statDrops; activeTxValid = false; startRx(); }
      }
      break;
    case RadioState::CAD:
      if (!irq) break;
      radioIrq = IRQ_NONE;
      if (radio.getChannelScanResult() == RADIOLIB_CHANNEL_FREE) {
        txStartMs = now;
        if (radio.startTransmit(activeTx.frame, RP13_MTU) == RADIOLIB_ERR_NONE)
          radioState = RadioState::TX;
        else { ++statDrops; activeTxValid = false; startRx(); }
      } else {
        ++statCadBusy;
        if (++cadAttempts > 4) { ++statDrops; activeTxValid = false; startRx(); }
        else {
          const uint32_t maxWait = 12u * (1u << (cadAttempts - 1));
          backoffUntil = now + (uint32_t)random(4, maxWait + 1);
          radio.startReceive();
          radioState = RadioState::BACKOFF;
        }
      }
      break;
    case RadioState::BACKOFF:
      if (irq) {
        radioIrq = IRQ_NONE;
        const size_t len = radio.getPacketLength();
        uint8_t rx[RP13_MTU];
        if (len == RP13_MTU && radio.readData(rx, RP13_MTU) == RADIOLIB_ERR_NONE)
          acceptFrame(rx, now, true);

        radio.startReceive();
        // Resume CAD only after the backoff deadline; retain queued active frame.
      }
      if ((int32_t)(now - backoffUntil) >= 0) {
        radioIrq = IRQ_NONE;
        if (radio.startChannelScan() == RADIOLIB_ERR_NONE) radioState = RadioState::CAD;
        else { ++statDrops; activeTxValid = false; startRx(); }
      }
      break;
    case RadioState::TX: {
      if (!irq) break;
      radioIrq = IRQ_NONE;
      radio.finishTransmit();
      // RadioLib's packet time-on-air estimate is preferable to wall-clock
      // elapsed time. This conservative guard charges at least 1 ms.
      const uint32_t toaMs = (uint32_t)radio.getTimeOnAir(RP13_MTU);
      airtimeUsedMs += toaMs ? ((toaMs + 999u) / 1000u) : 1u;
      ++statTxOk; activeTxValid = false;
      startRx();
      break;
    }
  }
}

const char PORTAL_HTML[] PROGMEM = R"rawliteral(
<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RP-13 LoRa Web Portal</title><style>
body{background:#0d1117;color:#c9d1d9;font-family:monospace;margin:14px}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:12px;margin-bottom:12px}
.slot,.dir-item{background:#010409;border:1px solid #30363d;border-radius:4px;padding:8px;margin:6px 0}
.dir-item{display:block;color:#7ee787;text-decoration:none}.active{border-color:#58a6ff}
button{background:#238636;color:#fff;border:0;padding:10px;width:100%}
.muted{color:#8b949e;font-size:12px}canvas{width:100%;max-width:360px;background:#000}
</style></head><body>
<div class="card"><b>RP-13 Mesh Portal</b><p id="st">Starting...</p><div id="curUrl">lora://directory</div></div>
<div class="card"><b>Live host directory</b><div id="dirList">Waiting for WEB_OPEN...</div></div>
<div class="card"><b id="activeTag">No site selected</b><div class="slot" id="s_1">[1] --</div><div class="slot" id="s_2">[2] --</div>
<button id="checkin">Check-in (13-byte WEB_ACTION)</button></div>
<div class="card"><b>RP-13 telemetry</b><p>GPS: <span id="gps">--</span></p><p>Packets: <span id="cnt">0</span></p><p>Last frame: <span id="hx">--</span></p></div>
<script>
const MIN_LAT=339500000,MIN_LON=-1185000000,STEP_LAT=44915,STEP_LON=54167,COLS=53;
let sock=null,sites=[],activeNode=0,activePage=0,count=0;
function renderDir(){
 const box=document.getElementById('dirList');box.textContent='';
 if(!sites.length){box.textContent='No RF sites cached yet';return;}
 sites.forEach(s=>{const a=document.createElement('a');a.href='#';
 a.className='dir-item'+(s.node===activeNode&&s.page===activePage?' active':'');
 a.textContent='lora://'+s.node+'/'+s.slug+' ('+[s.s1,s.s2].filter(Boolean).join(' | ')+')';
 a.onclick=e=>{e.preventDefault();activeNode=s.node;activePage=s.page;
 document.getElementById('curUrl').textContent='lora://'+s.node+'/'+s.slug;
 document.getElementById('activeTag').textContent='Node '+s.node+' / Page '+s.page;
 document.getElementById('s_1').textContent='[1] '+(s.s1||'--');
 document.getElementById('s_2').textContent='[2] '+(s.s2||'--');renderDir();};box.appendChild(a);});
}
async function pollDir(){try{const r=await fetch('/directory.json');if(r.ok){sites=await r.json();renderDir();}}catch(e){}}
function onPkt(buf){
 if(buf.byteLength!==13)return;const u=new Uint8Array(buf),d=new DataView(u.buffer,u.byteOffset,13);
 if((u[0]>>6)!==0)return;const op=u[0]&63;count++;
 document.getElementById('cnt').textContent=count;
 document.getElementById('hx').textContent=Array.from(u).map(x=>x.toString(16).padStart(2,'0')).join('');
 if(op===0x10)document.getElementById('gps').textContent=(d.getInt32(3,false)/1e7).toFixed(5)+', '+(d.getInt32(7,false)/1e7).toFixed(5);
 if(op===0x11){const idx=d.getUint16(1,false),dx=d.getInt16(3,false),dy=d.getInt16(5,false);
 const lat=(MIN_LAT+Math.floor(idx/COLS)*STEP_LAT+dy)/1e7,lon=(MIN_LON+(idx%COLS)*STEP_LON+dx)/1e7;
 document.getElementById('gps').textContent=lat.toFixed(5)+', '+lon.toFixed(5)+' (#'+idx+')';}
 if(op===0x20||op===0x23||op===0x21)pollDir();
}
function connect(){sock=new WebSocket('ws://'+location.host+'/ws');sock.binaryType='arraybuffer';
 sock.onopen=()=>document.getElementById('st').textContent='Connected to ESP32 portal';
 sock.onmessage=e=>onPkt(e.data);sock.onclose=()=>setTimeout(connect,1500);}
document.getElementById('checkin').onclick=()=>{if(!sock||sock.readyState!==1||!activeNode)return;
 const p=new Uint8Array(13),d=new DataView(p.buffer);p[0]=0x22;p[1]=activePage;p[2]=1;
 d.setUint16(3,1,false);sock.send(p);};
setInterval(pollDir,3000);pollDir();connect();
</script></body></html>
)rawliteral";

void onWsEvent(AsyncWebSocket *serverPtr, AsyncWebSocketClient *client,
               AwsEventType type, void *arg, uint8_t *data, size_t len) {
  if (type != WS_EVT_DATA) return;
  AwsFrameInfo *info = (AwsFrameInfo *)arg;
  if (!info || !info->final || info->index != 0 || info->len != len ||
      info->opcode != WS_BINARY || len != RP13_MTU || !validFrame(data)) return;
  const uint32_t now = millis();
  if (seenOrRecord13(data)) return;
  indexWebFrame(data, now);
  enqueueTx(data);
  ws.binaryAll(data, RP13_MTU);
}

void initLoRaRadio() {
  SPI.begin(LORA_SCK, LORA_MISO, LORA_MOSI, LORA_NSS);
#if defined(RP13_XIAO_EXTERNAL_RF_SWITCH)
  radio.setRfSwitchTable(xiaoRfSwitchPins, xiaoRfSwitchTable);
#endif
  const int state = radio.begin(
    PHY_FREQ_MHZ, PHY_BW_KHZ, PHY_SF, PHY_CR, PHY_SYNC_WORD, PHY_POWER_DBM
  );
  if (state == RADIOLIB_ERR_NONE) {
#if defined(RP13_HELTEC_DIO2_RF_SWITCH)
    const int rfState = radio.setDio2AsRfSwitch(true);
    if (rfState != RADIOLIB_ERR_NONE) {
      Serial.printf("DIO2 RF switch setup failed: %d\n", rfState);
      return;
    }
#endif
    radio.setDio1Action(onDio1);
    radioReady = true;
    startRx();
  } else {
    Serial.printf("Radio init failed: %d\n", state);
  }
}

void setup() {
  Serial.begin(115200);
  randomSeed((uint32_t)esp_random());
  const rp13_atom_result_t atomStatus = rp13_atoms_open(
      &atomDictionary, RP13_ATOMS_DEFAULT_BIN, RP13_ATOMS_DEFAULT_SIZE);
  if (atomStatus != RP13_ATOM_OK) Serial.printf("RP13 atom dictionary invalid: %u\\n", (unsigned)atomStatus);
  budgetStart = millis();
  WiFi.mode(WIFI_AP);
  WiFi.softAPConfig(AP_IP, AP_IP, IPAddress(255,255,255,0));
  WiFi.softAP(AP_SSID);
  dnsServer.start(53, "*", AP_IP);
  udp.begin(UDP_PORT);
  ws.onEvent(onWsEvent); server.addHandler(&ws);
  server.on("/", HTTP_GET, [](AsyncWebServerRequest *r){ r->send_P(200,"text/html",PORTAL_HTML); });
  server.on("/directory.json", HTTP_GET, [](AsyncWebServerRequest *r){
    expireStaleSites(millis()); String j="["; bool first=true;
    for(size_t i=0;i<MAX_SITES;++i){if(!siteDir[i].active)continue;if(!first)j+=',';first=false;
      j+="{\"node\":"+String(siteDir[i].node_id)+",\"page\":"+String(siteDir[i].page_id)+
         ",\"slug\":\""+jsonEscape(siteDir[i].slug)+"\",\"s1\":\""+
         jsonEscape(siteDir[i].slot1)+"\",\"s2\":\""+jsonEscape(siteDir[i].slot2)+"\"}";
    } j+="]"; r->send(200,"application/json",j);
  });
  server.on("/diag.json", HTTP_GET, [](AsyncWebServerRequest *r){
    String j="{\"freq_mhz\":"+String(PHY_FREQ_MHZ,1)+",\"bw_khz\":"+String(PHY_BW_KHZ,1)+
      ",\"sf\":"+String(PHY_SF)+",\"power_dbm\":"+String(PHY_POWER_DBM)+
      ",\"rx_ok\":"+String(statRxOk)+",\"tx_ok\":"+String(statTxOk)+
      ",\"cad_busy\":"+String(statCadBusy)+",\"drops\":"+String(statDrops)+
      ",\"airtime_ms\":"+String(airtimeUsedMs)+"}";
    r->send(200,"application/json",j);
  });
  server.onNotFound([](AsyncWebServerRequest *r){r->redirect("http://192.168.4.1/");});
  server.begin();
  initLoRaRadio();
}

void loop() {
  const uint32_t now=millis();
  dnsServer.processNextRequest();
  ws.cleanupClients();
  expireStaleSites(now);
  const int packetLen=udp.parsePacket();
  if(packetLen>0){
    if(packetLen==RP13_MTU){uint8_t p[RP13_MTU];const int got=udp.read(p,RP13_MTU);
      if(got==RP13_MTU&&validFrame(p)&&!seenOrRecord13(p)){
        indexWebFrame(p,now);enqueueTx(p);ws.binaryAll(p,RP13_MTU);
      }
    } else { while(udp.available()) udp.read(); }
  }
  serviceRadio(now);
}
