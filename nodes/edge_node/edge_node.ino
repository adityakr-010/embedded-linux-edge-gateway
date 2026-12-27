// Classic ESP32 DevKit, Arduino-ESP32. Select ONE mode before flashing.
// 1 = CAN with a separate 3.3 V compatible CAN transceiver.
// 2 = SPI SX1276 point-to-point transmitter with matching antenna.
#define MODE 1
#define RADIO_HZ 0L
#include <Arduino.h>
#if MODE == 1
#include <driver/twai.h>
#elif MODE == 2
#include <LoRa.h>
#include <SPI.h>
#if RADIO_HZ == 0
#error Choose an authorized high-band frequency matching the receiver
#endif
#else
#error Select a supported mode
#endif
uint16_t seq;
void setup() {
  Serial.begin(115200);
#if MODE == 1
  auto g =
      TWAI_GENERAL_CONFIG_DEFAULT(GPIO_NUM_21, GPIO_NUM_22, TWAI_MODE_NORMAL);
  auto t = TWAI_TIMING_CONFIG_500KBITS();
  auto f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  ESP_ERROR_CHECK(twai_driver_install(&g, &t, &f));
  ESP_ERROR_CHECK(twai_start());
#else
  SPI.begin(18, 19, 23, 5);
  LoRa.setPins(5, 14, 26);
  if (!LoRa.begin(RADIO_HZ)) {
    Serial.println("SX1276 not found");
    while (true)
      delay(1000);
  }
  LoRa.setTxPower(2);
  LoRa.setSpreadingFactor(7);
  LoRa.setSignalBandwidth(125000);
  LoRa.setCodingRate4(5);
  LoRa.setSyncWord(0x12);
  LoRa.enableCrc();
  LoRa.setPreambleLength(8);
#endif
}
void loop() {
  uint16_t words[4] = {++seq, 2300, 1000, 230};
  uint8_t b[8];
  for (int i = 0; i < 4; ++i) {
    b[2 * i] = words[i] >> 8;
    b[2 * i + 1] = words[i] & 255;
  }
#if MODE == 1
  twai_message_t msg = {};
  msg.identifier = 0x321;
  msg.data_length_code = 8;
  memcpy(msg.data, b, 8);
  Serial.println(twai_transmit(&msg, pdMS_TO_TICKS(200)) == ESP_OK ? "queued"
                                                                   : "failed");
  delay(1000);
#else
  LoRa.beginPacket();
  LoRa.write(b, 8);
  Serial.println(LoRa.endPacket() ? "sent" : "failed");
  delay(30000);
#endif
}
