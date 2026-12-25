
// Connection with the MQTT broker. Everything that can block runs in its own task,
// so the loop can always guard the motors.

#include <WiFi.h>
#include <mqtt_client.h>
#include <esp_mac.h>
#include "secrets.h"

const int KEEPALIVE = 5;                                                  // seconds
const int MAX_QUEUE = 100;

esp_mqtt_client_handle_t mqtt = nullptr;
QueueHandle_t incoming = nullptr;
QueueHandle_t outgoing = nullptr;
volatile bool mqttConnected = false;
char lastWillTopic[48];

const char* feederId() {                                                  // MAC address in lower case, without colons
  static char id[13] = "";
  if (!id[0]) {
    uint8_t mac[6];
    esp_read_mac(mac, ESP_MAC_WIFI_STA);
    snprintf(id, sizeof(id), "%02x%02x%02x%02x%02x%02x", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  }
  return id;
}

void makeTopic(char* result, size_t size, const char* topic) {
  snprintf(result, size, "voederbak/%s/%s", feederId(), topic);
}

char* copyText(const char* text, size_t length) {
  char* copy = (char*)malloc(length + 1);
  if (copy) {
    memcpy(copy, text, length);
    copy[length] = 0;
  }
  return copy;
}

void freeMessage(NetworkMessage& message) {
  free(message.topic);
  free(message.text);
}

void enqueue(QueueHandle_t queue, NetworkMessage message) {               // never wait: when the queue is full the message is dropped
  if (xQueueSend(queue, &message, 0) != pdTRUE) {
    freeMessage(message);
  }
}

void onMqttEvent(void*, esp_event_base_t, int32_t type, void* data) {
  esp_mqtt_event_handle_t event = (esp_mqtt_event_handle_t)data;

  if (type == MQTT_EVENT_CONNECTED) {
    char fullTopic[64];
    for (const char* topic : {"config/set", "command", "event/ack"}) {
      makeTopic(fullTopic, sizeof(fullTopic), topic);
      esp_mqtt_client_subscribe_single(event->client, fullTopic, 1);
    }
    mqttConnected = true;
    enqueue(incoming, {nullptr, nullptr, 0, false, true});

  } else if (type == MQTT_EVENT_DISCONNECTED) {
    mqttConnected = false;
    enqueue(incoming, {nullptr, nullptr, 0, false, false});

  } else if (type == MQTT_EVENT_DATA && event->topic_len > 0) {
    char prefix[32];
    makeTopic(prefix, sizeof(prefix), "");
    size_t length = strlen(prefix);
    if (event->data_len != event->total_data_len || (size_t)event->topic_len <= length) {
      return;                                                             // too large for the protocol
    }
    NetworkMessage message = {
      copyText(event->topic + length, event->topic_len - length),
      copyText(event->data, event->data_len),
      (size_t)event->data_len, (bool)event->retain, true
    };
    if (message.topic && message.text) {
      enqueue(incoming, message);
    } else {
      freeMessage(message);
    }
  }
}

void startMqtt() {
  makeTopic(lastWillTopic, sizeof(lastWillTopic), "availability");
  bool tls = strlen(MQTT_CA) > 0;

  esp_mqtt_client_config_t config = {};
  config.broker.address.hostname = MQTT_SERVER;
  config.broker.address.port = MQTT_PORT;
  config.broker.address.transport = tls ? MQTT_TRANSPORT_OVER_SSL : MQTT_TRANSPORT_OVER_TCP;
  if (tls) {
    config.broker.verification.certificate = MQTT_CA;
  } else {
    Serial.println("Warning: MQTT without TLS, the password is readable on the network");
  }
  config.credentials.username = feederId();
  config.credentials.client_id = feederId();
  config.credentials.authentication.password = MQTT_PASSWORD;
  config.session.last_will.topic = lastWillTopic;                         // the broker reports the feeder offline when the connection is lost
  config.session.last_will.msg = "offline";
  config.session.last_will.qos = 1;
  config.session.last_will.retain = true;
  config.session.keepalive = KEEPALIVE;
  config.network.reconnect_timeout_ms = 5000;
  config.buffer.size = 3072;                                              // large enough for a message of 2048 bytes
  config.task.priority = 1;                                               // same as the loop, so TLS does not hold up the guarding of the motors

  mqtt = esp_mqtt_client_init(&config);
  esp_mqtt_client_register_event(mqtt, MQTT_EVENT_ANY, onMqttEvent, nullptr);
  esp_mqtt_client_start(mqtt);
}

void networkTask(void*) {
  connectWifi();
  setupTime();
  startMqtt();

  while (true) {
    checkWifi();

    NetworkMessage message;
    if (xQueueReceive(outgoing, &message, pdMS_TO_TICKS(1000)) == pdTRUE) {
      if (mqttConnected) {                                                // save nothing without a connection: everything is sent again after connecting
        char topic[64];
        makeTopic(topic, sizeof(topic), message.topic);
        esp_mqtt_client_publish(mqtt, topic, message.text, message.length, 1, message.retained);
      }
      freeMessage(message);
    }
  }
}

void startNetwork() {
  incoming = xQueueCreate(MAX_QUEUE, sizeof(NetworkMessage));
  outgoing = xQueueCreate(MAX_QUEUE, sizeof(NetworkMessage));
  xTaskCreate(networkTask, "network", 8192, nullptr, 1, nullptr);
}

void processNetwork() {                                                   // called from the loop
  NetworkMessage message;
  while (xQueueReceive(incoming, &message, 0) == pdTRUE) {
    if (message.topic) {
      handleMessage(message.topic, message.text, message.length, message.retained);
    } else if (message.connected) {
      Serial.println("Connected to the broker");
      brokerConnected();
    } else if (connected) {
      Serial.println("Connection to the broker lost");
      brokerDisconnected();
    }
    freeMessage(message);
  }
}

void publish(const char* topic, const char* text, bool retain) {
  if (!connected) {
    return;
  }
  NetworkMessage message = {
    copyText(topic, strlen(topic)), copyText(text, strlen(text)), strlen(text), retain, true
  };
  if (message.topic && message.text) {
    enqueue(outgoing, message);
  } else {
    freeMessage(message);
  }
}
