// Flash storage in a file, written at once like the real one.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>

extern std::string flash_path;

class Preferences {
  std::map<std::string, std::string> data;

  void save() {
    FILE* file = fopen(flash_path.c_str(), "wb");
    for (auto& [key, value] : data) {
      uint32_t sizes[2] = {(uint32_t)key.size(), (uint32_t)value.size()};
      fwrite(sizes, sizeof(sizes), 1, file);
      fwrite(key.data(), 1, key.size(), file);
      fwrite(value.data(), 1, value.size(), file);
    }
    fclose(file);
  }

 public:
  void begin(const char*, bool) {
    FILE* file = fopen(flash_path.c_str(), "rb");
    if (!file) return;
    uint32_t sizes[2];
    while (fread(sizes, sizeof(sizes), 1, file) == 1) {
      std::string key(sizes[0], 0), value(sizes[1], 0);
      if (fread(key.data(), 1, sizes[0], file) != sizes[0]) break;
      if (fread(value.data(), 1, sizes[1], file) != sizes[1]) break;
      data[key] = value;
    }
    fclose(file);
  }
  bool isKey(const char* key) { return data.count(key) > 0; }
  void remove(const char* key) { data.erase(key); save(); }
  size_t putBytes(const char* key, const void* value, size_t size) {
    if (strlen(key) > 15) abort();  // limit of the real flash storage
    data[key] = std::string((const char*)value, size);
    save();
    return size;
  }
  size_t getBytes(const char* key, void* value, size_t size) {
    if (!isKey(key) || data[key].size() > size) return 0;
    memcpy(value, data[key].data(), data[key].size());
    return data[key].size();
  }
  size_t putString(const char* key, const char* value) { return putBytes(key, value, strlen(value) + 1); }
  size_t getString(const char* key, char* value, size_t size) { return getBytes(key, value, size); }
  size_t putUInt(const char* key, uint32_t value) { return putBytes(key, &value, sizeof(value)); }
  uint32_t getUInt(const char* key, uint32_t fallback) {
    getBytes(key, &fallback, sizeof(fallback));
    return fallback;
  }
};
