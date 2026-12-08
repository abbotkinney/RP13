#include <RadioLib.h>
#include "rp13.h"
// Example pinout for Heltec WiFi LoRa 32 V3 only; verify board revision.
#define LORA_NSS 8
#define LORA_DIO1 14
#define LORA_RST 12
#define LORA_BUSY 13
SX1262 radio = new Module(LORA_NSS,LORA_DIO1,LORA_RST,LORA_BUSY);
static const size_t FRAME_LEN=RP13_MTU;
uint8_t serialFrame[FRAME_LEN]; size_t serialUsed=0;
volatile bool rxReady=false;
void onDio1(){rxReady=true;}
bool validV1(const uint8_t *f){
  if(rp13_get_ver(f[0])!=RP13_VER_V1) return false;
  switch(rp13_get_op(f[0])){
    case RP13_OP_HELLO: case RP13_OP_KEYFRAME: case RP13_OP_TABLE_PTR:
    case RP13_OP_FAX_DELTA: case RP13_OP_WEB_OPEN: case RP13_OP_WEB_PATCH:
    case RP13_OP_WEB_ACTION: case RP13_OP_WEB_PATCH_EX: return true;
    default: return false;
  }
}
void setup(){
  Serial.begin(115200); while(!Serial && millis()<2000){}
  // Regional example only. Validate frequency, power, antenna and airtime locally.
  int state=radio.begin(915.0,500.0,7,5,0x12,10);
  if(state!=RADIOLIB_ERR_NONE){Serial.printf("Radio init failed: %d\n",state);while(true)delay(1000);}
  radio.setDio1Action(onDio1); radio.startReceive();
}
void loop(){
  // Serial is a byte stream: this simple demo assumes aligned 13-byte writes.
  // Production serial framing needs sync/resynchronization after byte loss.
  while(Serial.available()>0){
    serialFrame[serialUsed++]=(uint8_t)Serial.read();
    if(serialUsed==FRAME_LEN){
      if(validV1(serialFrame)){
        radio.standby(); int state=radio.transmit(serialFrame,FRAME_LEN);
        if(state!=RADIOLIB_ERR_NONE)Serial.printf("TX error: %d\n",state);
        radio.startReceive();
      }else Serial.println("DROP invalid v1 version/opcode");
      serialUsed=0;
    }
  }
  if(rxReady){
    rxReady=false; uint8_t rx[FRAME_LEN]; size_t len=radio.getPacketLength();
    if(len==FRAME_LEN && radio.readData(rx,FRAME_LEN)==RADIOLIB_ERR_NONE && validV1(rx)){
      Serial.write(rx,FRAME_LEN);
    }else{ radio.readData(nullptr,0); }
    radio.startReceive();
  }
}