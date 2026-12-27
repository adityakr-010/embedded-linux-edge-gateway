# Test evidence
Historical host-only validation notes, predating the later QEMU benchmark. See README for subsequent results.

The captured Linux run is in tests/linux-run.txt. It used an x86-64 host, GCC 14, SQLite, Mosquitto 2.0.21 and a local TLS broker. The integrated fault test is in simulator/lab.py. Tests use Python assertions, so run without Python optimization.

- Standalone C++ server and gateway exchanged FC03 and FC04 frames. The meter returned exception codes 01, 02 and 03 for invalid requests.
- The lab injected fragmented TCP frames, an incorrect transaction number, a Modbus exception, a stalled TCP response and a bad serial CRC. All four paths subsequently delivered samples.
- A broker requiring client certificates rejected a publisher with no client certificate. A broker restart with the same gateway process reached fewer than five pending rows after 516 ms in the recorded run.
- A separate test killed the gateway during an outage, reopened the database and checked the queued IDs survived. The subscriber received 54 of 54 distinct queued IDs after coordinated startup. The 475 ms measurement includes a 350 ms subscriber setup delay.
- During a four-second local sample the subscriber received 160 records, median 21 ms and p95 40 ms from gateway timestamp to subscriber. Gateway CPU was 3.5% of one logical core and RSS was 8584 KiB. This is a short sample at a configured rate near 40 messages/s, not a maximum capacity measurement.
- The dashboard endpoint returned all four source types. The browser display itself was not visually tested.

These timings depend on the host. No real hardware, RF transmission, Raspberry Pi boot, Yocto compilation, ESP32 compilation, WSL execution or full-network loss was tested. Stopping a local broker differs from a silent network outage. No zero-loss guarantee applies to samples lost before database commit. A full disk can cause lost samples. The queue has no configured storage ceiling. Monitor free space and use a dedicated data partition before long unattended runs. A real deployment also needs time synchronization, credential rotation and input-specific data maps.
