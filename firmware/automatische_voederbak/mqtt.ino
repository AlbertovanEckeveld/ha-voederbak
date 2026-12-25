
// Verbinding met de MQTT broker. Alles wat kan blokkeren draait in een eigen taak,
// zodat de loop de motoren altijd kan bewaken.

#include <WiFi.h>
#include <mqtt_client.h>
#include <esp_mac.h>
#include "secrets.h"

const int KEEPALIVE = 5;                                                  // seconden
const int MAX_WACHTRIJ = 100;

esp_mqtt_client_handle_t mqtt = nullptr;
QueueHandle_t inkomend = nullptr;
QueueHandle_t uitgaand = nullptr;
volatile bool mqttVerbonden = false;
char lastWillTopic[48];

const char* voederbakId() {                                               // MAC-adres in kleine letters, zonder dubbele punten
  static char id[13] = "";
  if (!id[0]) {
    uint8_t mac[6];
    esp_read_mac(mac, ESP_MAC_WIFI_STA);
    snprintf(id, sizeof(id), "%02x%02x%02x%02x%02x%02x", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  };
  return id;
};

void topicVan(char* topic, size_t grootte, const char* onderwerp) {
  snprintf(topic, grootte, "voederbak/%s/%s", voederbakId(), onderwerp);
};

char* kopie(const char* tekst, size_t lengte) {
  char* nieuw = (char*)malloc(lengte + 1);
  if (nieuw) {
    memcpy(nieuw, tekst, lengte);
    nieuw[lengte] = 0;
  };
  return nieuw;
};

void vergeet(NetwerkBericht& bericht) {
  free(bericht.onderwerp);
  free(bericht.tekst);
};

void inWachtrij(QueueHandle_t wachtrij, NetwerkBericht bericht) {         // nooit wachten: bij een volle wachtrij vervalt het bericht
  if (xQueueSend(wachtrij, &bericht, 0) != pdTRUE) {
    vergeet(bericht);
  };
};

void mqttGebeurtenis(void*, esp_event_base_t, int32_t soort, void* data) {
  esp_mqtt_event_handle_t event = (esp_mqtt_event_handle_t)data;

  if (soort == MQTT_EVENT_CONNECTED) {
    char topic[64];
    for (const char* onderwerp : {"config/set", "command", "event/ack"}) {
      topicVan(topic, sizeof(topic), onderwerp);
      esp_mqtt_client_subscribe_single(event->client, topic, 1);
    };
    mqttVerbonden = true;
    inWachtrij(inkomend, {nullptr, nullptr, 0, false, true});

  } else if (soort == MQTT_EVENT_DISCONNECTED) {
    mqttVerbonden = false;
    inWachtrij(inkomend, {nullptr, nullptr, 0, false, false});

  } else if (soort == MQTT_EVENT_DATA && event->topic_len > 0) {
    char begin[32];
    topicVan(begin, sizeof(begin), "");
    size_t lengte = strlen(begin);
    if (event->data_len != event->total_data_len || (size_t)event->topic_len <= lengte) {
      return;                                                             // te groot voor het protocol
    };
    NetwerkBericht bericht = {
      kopie(event->topic + lengte, event->topic_len - lengte),
      kopie(event->data, event->data_len),
      (size_t)event->data_len, (bool)event->retain, true
    };
    if (bericht.onderwerp && bericht.tekst) {
      inWachtrij(inkomend, bericht);
    } else {
      vergeet(bericht);
    };
  };
};

void startMqtt() {
  topicVan(lastWillTopic, sizeof(lastWillTopic), "availability");
  bool tls = strlen(MQTT_CA) > 0;

  esp_mqtt_client_config_t config = {};
  config.broker.address.hostname = MQTT_SERVER;
  config.broker.address.port = MQTT_POORT;
  config.broker.address.transport = tls ? MQTT_TRANSPORT_OVER_SSL : MQTT_TRANSPORT_OVER_TCP;
  if (tls) {
    config.broker.verification.certificate = MQTT_CA;
  } else {
    Serial.println("Let op: MQTT zonder TLS, het wachtwoord gaat leesbaar over het netwerk");
  };
  config.credentials.username = voederbakId();
  config.credentials.client_id = voederbakId();
  config.credentials.authentication.password = MQTT_WACHTWOORD;
  config.session.last_will.topic = lastWillTopic;                         // de broker meldt de voederbak offline als de verbinding wegvalt
  config.session.last_will.msg = "offline";
  config.session.last_will.qos = 1;
  config.session.last_will.retain = true;
  config.session.keepalive = KEEPALIVE;
  config.network.reconnect_timeout_ms = 5000;
  config.buffer.size = 3072;                                              // ruim genoeg voor een bericht van 2048 bytes
  config.task.priority = 1;                                               // zelfde als de loop, zodat TLS de motorbewaking niet ophoudt

  mqtt = esp_mqtt_client_init(&config);
  esp_mqtt_client_register_event(mqtt, MQTT_EVENT_ANY, mqttGebeurtenis, nullptr);
  esp_mqtt_client_start(mqtt);
};

void netwerkTaak(void*) {
  connectWifi();
  setupTime();
  startMqtt();

  while (true) {
    checkWifi();

    NetwerkBericht bericht;
    if (xQueueReceive(uitgaand, &bericht, pdMS_TO_TICKS(1000)) == pdTRUE) {
      if (mqttVerbonden) {                                                // zonder verbinding niets opsparen: na het verbinden volgt alles opnieuw
        char topic[64];
        topicVan(topic, sizeof(topic), bericht.onderwerp);
        esp_mqtt_client_publish(mqtt, topic, bericht.tekst, bericht.lengte, 1, bericht.bewaard);
      };
      vergeet(bericht);
    };
  };
};

void startNetwerk() {
  inkomend = xQueueCreate(MAX_WACHTRIJ, sizeof(NetwerkBericht));
  uitgaand = xQueueCreate(MAX_WACHTRIJ, sizeof(NetwerkBericht));
  xTaskCreate(netwerkTaak, "netwerk", 8192, nullptr, 1, nullptr);
};

void verwerkNetwerk() {                                                   // aangeroepen vanuit de loop
  NetwerkBericht bericht;
  while (xQueueReceive(inkomend, &bericht, 0) == pdTRUE) {
    if (bericht.onderwerp) {
      verwerkBericht(bericht.onderwerp, bericht.tekst, bericht.lengte, bericht.bewaard);
    } else if (bericht.verbonden) {
      Serial.println("Verbonden met de broker");
      brokerVerbonden();
    } else if (verbonden) {
      Serial.println("Verbinding met de broker verbroken");
      brokerVerbroken();
    };
    vergeet(bericht);
  };
};

void publiceer(const char* onderwerp, const char* tekst, bool bewaren) {
  if (!verbonden) {
    return;
  };
  NetwerkBericht bericht = {
    kopie(onderwerp, strlen(onderwerp)), kopie(tekst, strlen(tekst)), strlen(tekst), bewaren, true
  };
  if (bericht.onderwerp && bericht.tekst) {
    inWachtrij(uitgaand, bericht);
  } else {
    vergeet(bericht);
  };
};
