#pragma once
#include <Arduino.h>

// Optional helper: default and fail-safe are 2000 ms.
// Your existing Firebase library must supply the two control-node values,
// and your ESP32 must have an accurate Unix epoch in milliseconds.
inline uint32_t controlledSamplingInterval(int64_t nowMs, int64_t expiresMs,
                                          uint32_t commandMs) {
  if (nowMs <= 0 || expiresMs <= nowMs || expiresMs-nowMs > 60000) return 2000;
  if (commandMs == 2000 || commandMs == 4000 || commandMs == 8000)
    return commandMs;
  return 2000;
}
