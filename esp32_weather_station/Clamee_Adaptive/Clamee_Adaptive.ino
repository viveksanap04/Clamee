
#include <WiFi.h>
#include <time.h>
#include <math.h>
#include <stdio.h>

#include <DHT.h>
#include <Firebase_ESP_Client.h>

// Local credentials and database paths are kept outside the source release.
#include "secrets.h"
#include "sampling_lease.h"
#define LIVE_PATH "/01_live_sensor"
#define HISTORY_PATH "/02_history"
#define CONTROL_PATH "/03_sampling_control"
// Start false. Enable only after testing the fixed-rate sketch.
const bool ENABLE_ADAPTIVE_CONTROL = true;

// =================================================
// 3. DHT22 CONFIGURATION
// =================================================

#define DHT_PIN 4
#define DHT_TYPE DHT22

DHT dht(DHT_PIN, DHT_TYPE);

// =================================================
// 4. FIREBASE OBJECTS
// =================================================

FirebaseData fbdo;
FirebaseAuth auth;
FirebaseConfig config;

// =================================================
// 5. TIMING CONFIGURATION
// =================================================

const unsigned long CONTROL_POLL_INTERVAL = 10000;
SamplingLease samplingLease;
unsigned long lastControlPoll = 0;
unsigned long currentInterval = 2000;
unsigned long long lastSampleTimestamp = 0;
const unsigned long WIFI_RETRY_INTERVAL = 5000;

unsigned long lastHistorySave = 0;
unsigned long lastWiFiRetry = 0;

// =================================================
// 6. SENSOR DATA
// =================================================

float temperature = 0.0;
float humidity = 0.0;

bool sensorStatus = false;
bool timeSynced = false;

// =================================================
// 7. OFFLINE QUEUE
// =================================================

#define OFFLINE_QUEUE_SIZE 100

struct SensorRecord {
  float temperature;
  float humidity;
  bool status;
  unsigned long long timestamp;
};

SensorRecord offlineQueue[OFFLINE_QUEUE_SIZE];

int offlineCount = 0;

// =================================================
// 8. WIFI CONNECTION
// =================================================

void connectWiFi() {

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  Serial.println("Connecting to WiFi...");

  unsigned long start = millis();

  while (
    WiFi.status() != WL_CONNECTED &&
    millis() - start < 15000
  ) {

    delay(500);
    Serial.print(".");
  }

  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {

    Serial.println("WiFi connected");

    Serial.print("IP Address: ");
    Serial.println(WiFi.localIP());

  } else {

    Serial.println("WiFi connection failed");
  }
}

// =================================================
// 9. TIME SYNCHRONIZATION
// =================================================

bool initTime() {

  configTime(
    0,
    0,
    "pool.ntp.org",
    "time.google.com"
  );

  Serial.println("Synchronizing time...");

  time_t now = time(nullptr);

  for (
    int i = 0;
    now < 1700000000 && i < 30;
    i++
  ) {

    delay(500);
    now = time(nullptr);
  }

  if (now >= 1700000000) {

    Serial.println("Time synchronized");

    timeSynced = true;

    return true;
  }

  Serial.println("Time synchronization failed");

  return false;
}

// =================================================
// 10. GET REAL TIMESTAMP
// =================================================

unsigned long long getTimestampMs() {

  time_t now = time(nullptr);

  if (now < 1700000000) {
    return 0;
  }

  return (unsigned long long)now * 1000ULL;
}

// =================================================
// 11. FIREBASE INITIALIZATION
// =================================================

void initFirebase() {

  config.database_url = DATABASE_URL;

  config.signer.tokens.legacy_token =
    DATABASE_SECRET;

  Firebase.begin(&config, &auth);

  Firebase.reconnectWiFi(true);

  Serial.println("Firebase initialized");
}

// =================================================
// 12. READ PHYSICAL DHT22 SENSOR
// =================================================

bool readSensor() {

  float temp = dht.readTemperature();
  float hum = dht.readHumidity();

  if (
    isnan(temp) ||
    isnan(hum)
  ) {

    Serial.println("DHT22 reading failed");

    sensorStatus = false;

    return false;
  }

  if (
    temp < -40 ||
    temp > 80 ||
    hum < 0 ||
    hum > 100
  ) {

    Serial.println("Invalid sensor values");

    sensorStatus = false;

    return false;
  }

  temperature = temp;
  humidity = hum;

  sensorStatus = true;

  return true;
}

// =================================================
// 13. UPDATE LIVE SENSOR DATA
// =================================================

bool updateLive(
  float temp,
  float hum,
  bool status
) {

  char payload[180];

  if (status) {

    snprintf(
      payload,
      sizeof(payload),
      "{\"device\":\"dht22-esp32\","
      "\"temperature\":%.2f,"
      "\"humidity\":%.2f,"
      "\"status\":true}",
      temp,
      hum
    );

  } else {

    snprintf(
      payload,
      sizeof(payload),
      "{\"device\":\"dht22-esp32\","
      "\"temperature\":null,"
      "\"humidity\":null,"
      "\"status\":false}"
    );
  }

  FirebaseJson json;

  if (!json.setJsonData(payload)) {

    Serial.println("Live JSON creation failed");

    return false;
  }

  if (
    Firebase.RTDB.setJSON(
      &fbdo,
      LIVE_PATH,
      &json
    )
  ) {

    Serial.println("Live data updated");

    return true;
  }

  Serial.print("Live update failed: ");
  Serial.println(fbdo.errorReason());

  return false;
}

// =================================================
// 14. SAVE HISTORY
// =================================================

bool saveHistory(
  float temp,
  float hum,
  bool status,
  unsigned long long timestamp
) {

  if (timestamp == 0) {
    return false;
  }

  char payload[180];

  if (status) {

    snprintf(
      payload,
      sizeof(payload),
      "{\"temperature\":%.2f,"
      "\"humidity\":%.2f,"
      "\"status\":true,"
      "\"timestamp\":%llu}",
      temp,
      hum,
      timestamp
    );

  } else {

    snprintf(
      payload,
      sizeof(payload),
      "{\"temperature\":null,"
      "\"humidity\":null,"
      "\"status\":false,"
      "\"timestamp\":%llu}",
      timestamp
    );
  }

  FirebaseJson json;

  if (!json.setJsonData(payload)) {

    Serial.println("History JSON creation failed");

    return false;
  }

  if (
    Firebase.RTDB.pushJSON(
      &fbdo,
      HISTORY_PATH,
      &json
    )
  ) {

    Serial.print("History saved: ");
    Serial.println(fbdo.pushName());

    return true;
  }

  Serial.print("History error: ");
  Serial.println(fbdo.errorReason());

  return false;
}

// =================================================
// 15. ADD RECORD TO OFFLINE QUEUE
// =================================================

bool queueRecord(
  float temp,
  float hum,
  bool status,
  unsigned long long timestamp
) {

  if (timestamp == 0) {

    Serial.println("Invalid timestamp");

    return false;
  }

  if (offlineCount >= OFFLINE_QUEUE_SIZE) {

    Serial.println("Offline queue full!");

    return false;
  }

  offlineQueue[offlineCount] = {
    temp,
    hum,
    status,
    timestamp
  };

  offlineCount++;

  Serial.print("Offline record queued. Total: ");
  Serial.println(offlineCount);

  return true;
}

// =================================================
// 16. UPLOAD OFFLINE HISTORY
// =================================================

void uploadOfflineRecords() {

  while (
    WiFi.status() == WL_CONNECTED &&
    Firebase.ready() &&
    offlineCount > 0
  ) {

    SensorRecord record = offlineQueue[0];

    bool uploaded = saveHistory(
      record.temperature,
      record.humidity,
      record.status,
      record.timestamp
    );

    if (!uploaded) {

      Serial.println("Upload failed. Will retry.");

      return;
    }

    // Remove only after successful Firebase upload

    for (int i = 0; i < offlineCount - 1; i++) {

      offlineQueue[i] = offlineQueue[i + 1];
    }

    offlineCount--;

    Serial.print("Remaining offline records: ");
    Serial.println(offlineCount);
  }
}

// =================================================
// 17. COLLECT AND UPLOAD SENSOR DATA
// =================================================

void collectReading(unsigned long long timestamp) {

  if (timestamp == 0) {

    Serial.println("Timestamp unavailable. Skipping.");

    return;
  }

  // Read DHT22 directly

  bool valid = readSensor();

  // ===============================================
  // WIFI DISCONNECTED
  // ===============================================

  if (WiFi.status() != WL_CONNECTED) {

    sensorStatus = false;

    // Save NULL values while WiFi is disconnected

    queueRecord(
      0,
      0,
      false,
      timestamp
    );

    Serial.println("WiFi offline: record queued");

    return;
  }

  // ===============================================
  // FIREBASE NOT READY
  // ===============================================

  if (!Firebase.ready()) {

    // Preserve actual reading if available

    if (valid) {

      queueRecord(
        temperature,
        humidity,
        true,
        timestamp
      );

    } else {

      queueRecord(
        0,
        0,
        false,
        timestamp
      );
    }

    Serial.println("Firebase unavailable: record queued");

    return;
  }

  // ===============================================
  // UPLOAD OLD OFFLINE RECORDS FIRST
  // ===============================================

  uploadOfflineRecords();

  // ===============================================
  // VALID SENSOR READING
  // ===============================================

  if (valid) {

    Serial.println("--------------------------");

    Serial.print("Temperature: ");
    Serial.print(temperature);
    Serial.println(" C");

    Serial.print("Humidity: ");
    Serial.print(humidity);
    Serial.println(" %");

    Serial.println("Status: true");

    // Update live data

    updateLive(
      temperature,
      humidity,
      true
    );

    // Append history

    if (
      !saveHistory(
        temperature,
        humidity,
        true,
        timestamp
      )
    ) {

      queueRecord(
        temperature,
        humidity,
        true,
        timestamp
      );
    }
  }

  // ===============================================
  // INVALID SENSOR READING
  // ===============================================

  else {

    sensorStatus = false;

    Serial.println("Sensor error");

    // Update live data with null values

    updateLive(
      0,
      0,
      false
    );

    // Save failed reading in history

    if (
      !saveHistory(
        0,
        0,
        false,
        timestamp
      )
    ) {

      queueRecord(
        0,
        0,
        false,
        timestamp
      );
    }
  }

  Serial.print("Offline queue: ");
  Serial.println(offlineCount);

  Serial.println("--------------------------");
}

// =================================================
// 18. SETUP
// =================================================

void setup() {

  Serial.begin(115200);

  delay(1000);

  // Initialize DHT22

  dht.begin();

  delay(2000);

  Serial.println("DHT22 initialized");

  // Connect WiFi

  connectWiFi();

  // Synchronize time

  if (WiFi.status() == WL_CONNECTED) {

    initTime();
  }

  // Initialize Firebase

  initFirebase();

  lastHistorySave = millis();

  lastWiFiRetry = millis();

  Serial.println("System ready");
}

// Read only the dedicated control node. Never alter the sensor history.
void refreshSamplingControl() {
  if (!ENABLE_ADAPTIVE_CONTROL || WiFi.status() != WL_CONNECTED ||
      !timeSynced || !Firebase.ready()) {
    samplingLease.reset();
    return;
  }
  if (millis() - lastControlPoll < CONTROL_POLL_INTERVAL) return;
  lastControlPoll = millis();
  if (!Firebase.RTDB.getJSON(&fbdo, CONTROL_PATH)) {
    samplingLease.reset();
    Serial.println("No valid control response; using 2 seconds");
    return;
  }
  FirebaseJson *command = fbdo.jsonObjectPtr();
  FirebaseJsonData intervalData, expiresData;
  if (command == nullptr) { samplingLease.reset(); return; }
  command->get(intervalData, "interval_ms");
  command->get(expiresData, "expires_ms");
  if (!intervalData.success || !expiresData.success) {
    samplingLease.reset(); return;
  }
  double interval = intervalData.to<double>();
  double expires = expiresData.to<double>();
  // Epoch milliseconds need double or 64-bit precision, not a 32-bit int.
  if ((interval != 2000 && interval != 4000 && interval != 8000) ||
      !isfinite(expires) || expires < 1700000000000.0 ||
      expires > 4102444800000.0 || floor(expires) != expires) {
    samplingLease.reset(); return;
  }
  samplingLease.accept(static_cast<uint32_t>(interval),
                       static_cast<uint64_t>(expires), getTimestampMs(), millis());
}

// =================================================
// 19. MAIN LOOP
// =================================================

void loop() {

  // WiFi reconnection every 5 seconds

  if (
    WiFi.status() != WL_CONNECTED &&
    millis() - lastWiFiRetry >= WIFI_RETRY_INTERVAL
  ) {

    lastWiFiRetry = millis();

    Serial.println("Reconnecting WiFi...");

    WiFi.reconnect();
  }

  // Synchronize time after WiFi reconnects

  if (
    WiFi.status() == WL_CONNECTED &&
    !timeSynced
  ) {

    initTime();
  }

  // Check expiry on every loop; sample on UTC-aligned slots so 4s and 8s
  // observations can match the grids used in the trained model experiments.
  unsigned long long nowMs = getTimestampMs();
  if (!ENABLE_ADAPTIVE_CONTROL || WiFi.status() != WL_CONNECTED || !timeSynced)
    samplingLease.reset();
  unsigned long interval = samplingLease.active(nowMs, millis());
  if (interval != currentInterval) {
    currentInterval = interval;
    Serial.print("Sampling interval (ms): ");
    Serial.println(currentInterval);
  }
  // Do not take catch-up bursts or poll DHT22 faster than every 2 seconds.
  if (nowMs != 0 && nowMs > lastSampleTimestamp &&
      nowMs % currentInterval == 0 &&
      millis() - lastHistorySave >= 2000) {
    lastSampleTimestamp = nowMs;
    lastHistorySave = millis();
    collectReading(nowMs);
  }

  if (ENABLE_ADAPTIVE_CONTROL) refreshSamplingControl();
  delay(20);
}
