# Multi-Protocol Embedded Linux Edge Gateway

[![Host Verification](https://github.com/adityakr-010/embedded-linux-edge-gateway/actions/workflows/host-verification.yml/badge.svg?branch=main)](https://github.com/adityakr-010/embedded-linux-edge-gateway/actions/workflows/host-verification.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Target: ARM64 Yocto Linux](https://img.shields.io/badge/Target-ARM64%20Yocto%20Linux-blue)](DEPLOYMENT.md)

A C++17 gateway running on a custom ARM64 Yocto Linux image. It polls Modbus TCP and Modbus RTU devices concurrently, stores readings in SQLite and publishes them over MQTT with mutual TLS.

## Highlights

- **185.89 messages/s** sustained at the highest tested concurrent Modbus load (three 180-second runs).
- **385,853 / 385,853** valid samples delivered across 63 load-test runs, with no observed duplicates or integrity errors.
- **43.28 ms** worst per-source P95 latency at the highest tested concurrent load.
- **99.99825%** delivery across eight accumulated hours of soak measurement (57,288 / 57,289 samples).
- **10.67 MiB** mean resident memory and **3.70%** mean single-core-equivalent CPU during soak.

All ARM64 performance figures are from QEMU with simulated devices, not physical Raspberry Pi measurements.

## Architecture

```mermaid
flowchart TD
  TCP[Modbus TCP] --> W[Independent acquisition workers]
  RTU[Modbus RTU] --> W
  W --> N[Normalized telemetry]
  N --> DB[(SQLite persistent outbox)]
  DB --> P[MQTT QoS 1 publisher]
  P -->|Mutual TLS| B[MQTT broker]
  B --> S[Subscriber / local dashboard]
  P -->|PUBACK: delete acknowledged row| DB
```

Each Modbus input has its own worker. Both support read-only function codes 03 and 04. The gateway validates TCP frames and checks the CRC of each RTU response. A separate publisher reads the oldest queued sample and deletes it only after the broker acknowledges it with PUBACK. A crash before deletion may lead to duplicate delivery. The deduplication key combines the site and row ID.

## Build and run the local simulator

On Ubuntu 22.04 or WSL:

```bash
sudo apt update
sudo apt install build-essential cmake python3 openssl libsqlite3-dev libmosquitto-dev mosquitto mosquitto-clients
bash run.sh
```

Open `http://127.0.0.1:8080`. The lab generates temporary TLS credentials and runs a local broker. Stop with Ctrl+C before running tests:

```bash
bash run.sh test
python3 tests/web.py
```

For the ARM64 Yocto Scarthgap build, see [deployment instructions](DEPLOYMENT.md). For the original QEMU benchmark harness and constraints, see [benchmark methodology](docs/benchmark-methodology.md).

## Performance

Seven polling intervals, three operating modes and three repetitions per configuration; 30-second warm-up and 180-second measurement per load run.

| Concurrent polling interval | Delivered msg/s | Delivery | Worst P95 (ms) | Mean CPU (%) |
|---:|---:|---:|---:|---:|
| 1000 | 1.99 | 100% | 49.32 | 2.89 |
| 500 | 3.98 | 100% | 46.40 | 3.41 |
| 200 | 9.94 | 100% | 45.25 | 5.75 |
| 100 | 19.84 | 100% | 44.25 | 9.44 |
| 50 | 39.35 | 100% | 45.56 | 15.60 |
| 20 | 96.36 | 100% | 43.81 | 31.87 |
| 10 | 185.89 | 100% | 43.28 | 59.05 |

![Throughput](benchmarks/plots/rate.png)
![Latency](benchmarks/plots/p95.png)
![CPU](benchmarks/plots/cpu.png)

### Soak measurement

| Metric | TCP | RTU |
|---|---:|---:|
| Valid samples generated | 28,644 | 28,645 |
| Unique delivered | 28,644 | 28,644 |
| Mean latency (ms) | 26.117 | 27.338 |
| P95 latency (ms) | 42.859 | 44.750 |
| P99 latency (ms) | 48.454 | 50.342 |
| Maximum latency (ms) | 8,058.318 | 6,652.486 |

Zero observed duplicates or integrity errors; one unmatched RTU sample. Peak RSS high-water mark was 10.72 MiB; observed RSS growth was 0.098 MiB. The monotonic measurement lasted eight hours, while elapsed wall-clock time was approximately 19.96 hours. This is not an uninterrupted eight-hour wall-clock test.

### Fault recovery

| Scenario | Restore to first valid reception |
|---|---:|
| TCP device down (TCP source) | 906.399 ms |
| RTU device down (RTU source) | 1,603.445 ms |
| MQTT broker crash (TCP source) | 2,935.806 ms |
| MQTT broker crash (RTU source) | 2,935.979 ms |

The broker crash test recovered 114 buffered samples, with backlog clearance within 2,940.393 ms. A separate broker outage test took approximately 3.06 seconds to recover. These are individual measured scenarios, not guaranteed upper bounds.

## Repository layout

- `src/`, `include/`: gateway implementation
- `meta-edge/`, `deploy/`: Yocto recipes and service configuration
- `simulator/`, `tests/`: local lab and automated checks
- `qemu-lab/`: original lab scripts and benchmark runner
- `benchmarks/results/`: raw CSV logs, summaries and independent count cross-check
- `benchmarks/plots/`: plots generated from recorded results

## Limitations and next steps

Physical testing on Raspberry Pi and RS-485 remains pending. The highest tested rate is not an absolute capacity limit. Multi-second latency outliers preclude hard real-time claims. The outbox has no configured storage ceiling; QoS 1 is not exactly-once delivery, and broker acknowledgment alone does not guarantee subscriber receipt. The QEMU harness retains environment-specific paths and requires a provisioned guest image. No private TLS keys or disk images are distributed.

**Author:** Aditya Kumar

## License

Released under the [MIT License](LICENSE).
