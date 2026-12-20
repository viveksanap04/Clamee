#pragma once
#include <stdint.h>

// Pure logic, independent of Arduino and Firebase.
struct SamplingLease {
    uint32_t interval = 2000;
    uint64_t expiry = 0;
    uint32_t acceptedAt = 0;
    uint32_t duration = 0;

    void reset() { interval = 2000; expiry = 0; duration = 0; }
    bool accept(uint32_t requested, uint64_t expires, uint64_t now, uint32_t tick) {
        if ((requested != 2000 && requested != 4000 && requested != 8000) ||
            now == 0 || expires <= now || expires - now > 65000) {
            reset(); return false;
        }
        interval = requested; expiry = expires; acceptedAt = tick;
        duration = static_cast<uint32_t>(expires - now);
        return true;
    }
    uint32_t active(uint64_t now, uint32_t tick) {
        if (now == 0 || expiry == 0 || now >= expiry ||
            static_cast<uint32_t>(tick - acceptedAt) >= duration) reset();
        return interval;
    }
};
