#include <cassert>
#include "../esp32_weather_station/Clamee_Adaptive/sampling_lease.h"
int main() {
    SamplingLease lease;
    assert(lease.active(1000,0)==2000);
    assert(lease.accept(4000,61000,1000,100));
    assert(lease.active(2000,1100)==4000);
    assert(lease.active(61000,60100)==2000);
    assert(!lease.accept(3000,61000,1000,100));
    assert(!lease.accept(8000,1000,1000,100));
    assert(!lease.accept(8000,100000,1000,100));
    assert(lease.accept(8000,61000,1000,100));
    assert(lease.active(1000,60100)==2000); // monotonic expiry if UTC stops
    assert(lease.accept(8000,61000,1000,0xfffffff0u));
    assert(lease.active(2000,984)==8000); // millis wraparound
    lease.reset();
    assert(lease.active(2000,984)==2000);
    assert(!lease.accept(4000,61000,0,100));
}
