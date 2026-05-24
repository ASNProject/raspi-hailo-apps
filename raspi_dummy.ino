#include "esp_system.h"
#include <SPI.h>
#include <LoRa.h>
#include <ModbusMaster.h>
#include "SparkFun_AS7265X.h"

AS7265X sensor;

// ==================== PIN DEFINITIONS ====================

#define SOIL_RXD  17
#define SOIL_TXD  16

#define LORA_SCK  18
#define LORA_MISO 19
#define LORA_MOSI 23
#define LORA_SS   5
#define LORA_RST  4
#define LORA_DIO0 15
#define LORA_BAND 915E6

#define VOLTAGE_PIN 34

#define LED_PIN 2
#define BUZ_PIN 13

ModbusMaster node;

// ==================== UART ====================

HardwareSerial SoilSerial(2);
HardwareSerial RaspiSerial(1);

// ==================== TIMING ====================

const unsigned long RASPI_SEND_INTERVAL = 2000;

unsigned long lastRaspiSend = 0;

int packetCounter = 0;

// ==================== SETUP ====================

void setup() {

  Serial.begin(115200);

  delay(1000);

  Serial.println();
  Serial.println("========================================");
  Serial.println("ESP32 Soil Monitor UART TEST");
  Serial.println("========================================");

  // =========================
  // SOIL UART
  // =========================

  SoilSerial.begin(
    4800,
    SERIAL_8N1,
    SOIL_RXD,
    SOIL_TXD
  );

  node.begin(1, SoilSerial);

  Serial.println("[OK] Soil Sensor UART2 initialized");

  // =========================
  // RASPBERRY UART
  // RX = GPIO33
  // TX = GPIO25
  // =========================

  RaspiSerial.begin(
    115200,
    SERIAL_8N1,
    33,
    25
  );

  delay(100);

  Serial.println("[OK] Raspberry UART initialized");

  // =========================
  // LED
  // =========================

  pinMode(LED_PIN, OUTPUT);

  pinMode(BUZ_PIN, OUTPUT);

  digitalWrite(BUZ_PIN, HIGH);

  delay(200);

  digitalWrite(BUZ_PIN, LOW);

  Serial.println("[READY] UART TEST START");
}

// ==================== LOOP ====================

void loop() {

  unsigned long currentMillis = millis();

  // =========================
  // SEND UART TO RASPBERRY
  // =========================

  if (currentMillis - lastRaspiSend >= RASPI_SEND_INTERVAL) {

    lastRaspiSend = currentMillis;

    sendToRaspberryPi();

    digitalWrite(
      LED_PIN,
      !digitalRead(LED_PIN)
    );
  }

  // =========================
  // READ FROM RASPBERRY
  // =========================

  readRaspberryData();
}

// ==================== SEND DATA ====================

void sendToRaspberryPi() {

  String packet = createDataPacket();

  // DEBUG USB SERIAL
  Serial.println(packet);

  // SEND TO RASPBERRY UART
  RaspiSerial.println(packet);

  Serial.println("[UART SENT]");
}

// ==================== RANDOM PACKET ====================

String createDataPacket() {

  float temp = random(200, 350) / 10.0;

  float hum = random(500, 900) / 10.0;

  int adc = random(1000, 3000);

  int nitrogen = random(10, 200);

  int phosphorus = random(10, 200);

  int potassium = random(10, 200);

  String packet =
    "<PKT>"
    "TYPE:SOIL|"
    "SEQ:" + String(packetCounter++) + "|"
    "TIME:" + String(millis()) + "|"

    "SOIL["

    "HUM:" + String(hum, 1) +
    "|TEMP:" + String(temp, 1) +
    "|N:" + String(nitrogen) +
    "|P:" + String(phosphorus) +
    "|K:" + String(potassium) +

    "]|"

    "ADC[" + String(adc) + "]|"

    "<END>";

  return packet;
}

// ==================== READ FROM RASPBERRY ====================

void readRaspberryData() {

  if (RaspiSerial.available()) {

    String incoming =
      RaspiSerial.readStringUntil('\n');

    incoming.trim();

    Serial.print("[FROM RASPBERRY] ");
    Serial.println(incoming);

    if (incoming == "LED_ON") {

      digitalWrite(LED_PIN, HIGH);

      Serial.println("LED ON");
    }

    else if (incoming == "LED_OFF") {

      digitalWrite(LED_PIN, LOW);

      Serial.println("LED OFF");
    }

    else if (incoming == "<RESET>") {

      Serial.println("RESTARTING...");

      esp_restart();
    }
  }
}

