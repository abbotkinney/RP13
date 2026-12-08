#include <RadioLib.h>

// Example pinout for Heltec WiFi LoRa 32 V3 only. Verify against your board revision.
// Never transmit without a suitable 915 MHz antenna attached.
#define LORA_NSS   8
#define LORA_DIO1  14
#define LORA_RST   12
#define LORA_BUSY  13
SX1262 radio = new Module(LORA_NSS, LORA_DIO1, LORA_RST, LORA_BUSY);
static constexpr size_t FRAME_LEN=13;
uint8_t serialFrame[FRAME_LEN];
size_t serialUsed=0;
volatile bool rxReady=false;
void onDio1(){rxReady=true;}

void setup(){
  Serial.begin(115200);
  while(!Serial && millis()<2000){}
  // Example configuration only; confirm legal frequency, bandwidth, power and
  // airtime constraints for your country, module and antenna.
  int state=radio.begin(915.0,500.0,7,5,0x12,10);
  if(state!=RADIOLIB_ERR_NONE){Serial.printf("Radio init failed: %d\n",state);while(true) delay(1000);}
  radio.setDio1Action(onDio1);
  radio.startReceive();
}

void loop(){
  // Half-duplex demonstration: complete one serial frame, transmit, then resume RX.
  while(Serial.available()>0){
    serialFrame[serialUsed++]=(uint8_t)Serial.read();
    if(serialUsed==FRAME_LEN){
      radio.standby();
      int state=radio.transmit(serialFrame,FRAME_LEN);
      if(state!=RADIOLIB_ERR_NONE) Serial.printf("TX error: %d\n",state);
      serialUsed=0;
      radio.startReceive();
    }
  }
  if(rxReady){
    rxReady=false;
    uint8_t rx[FRAME_LEN];
    size_t len=radio.getPacketLength();
    if(len==FRAME_LEN && radio.readData(rx,FRAME_LEN)==RADIOLIB_ERR_NONE){
      Serial.write(rx,FRAME_LEN);
    }else{
      radio.readData(nullptr,0); // clear/consume any non-13-byte packet where supported
    }
    radio.startReceive();
  }
}