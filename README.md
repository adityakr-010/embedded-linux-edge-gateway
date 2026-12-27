# Multi-Protocol Embedded Linux Edge Gateway

[![Host Verification](https://github.com/adityakr-010/embedded-linux-edge-gateway/actions/workflows/host-verification.yml/badge.svg?branch=main)](https://github.com/adityakr-010/embedded-linux-edge-gateway/actions/workflows/host-verification.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Target: ARM64 Yocto Linux](https://img.shields.io/badge/Target-ARM64%20Yocto%20Linux-blue)](DEPLOYMENT.md)

A C++17 gateway running on a custom ARM64 Yocto Linux image. It polls Modbus TCP and Modbus RTU devices concurrently, stores readings in SQLite and publishes them over MQTT with mutual TLS.

## Highlights

- **185.89 messages/s** sustained at the highest tested concurrent Modbus load (three 180-second runs).
- **385,853 / 385,853** valid samples delivered across 63 load-test runs, with no observed duplicates or integrity errors.
- **24.760 ms mean latency** and **43.28 ms** worst per-source P95 latency at the highest tested concurrent load.
- **26.727 ms mean latency** and **99.99825%** delivery across eight accumulated hours of soak measurement (57,288 / 57,289 samples).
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
  P -->|Delete row after PUBACK| DB
```

Each Modbus input has its own worker. Both support read-only function codes 03 and 04. The gateway validates TCP frames and checks the CRC of each RTU response. SQLite uses write-ahead logging with full synchronisation. A separate publisher reads the oldest queued sample and deletes it only after the broker acknowledges it with PUBACK. A crash before deletion may lead to duplicate delivery. The deduplication key combines the site and row ID.

## Benchmark results

The ARM64 guest ran the C++ gateway under systemd. The host simulated both Modbus devices, ran a Mosquitto broker and recorded each sample at the MQTT subscriber. The [load matrix](benchmarks/results/experiment_matrix.csv) contains 7 polling intervals × 3 operating modes × 3 repetitions. Each run had 30 seconds of warm-up and 180 seconds of measurement, for **3 hours 9 minutes of measured load testing**.

### Throughput across all polling intervals

Rates are mean delivered messages per second over three runs. The concurrent target assumes one response per input per polling interval. Delivery is the fraction of valid responses that reached the subscriber at least once.

| Interval (ms) | TCP only | RTU only | Both inputs | Target for both | Concurrent delivery |
|:---|---:|---:|---:|---:|---:|
| 1000 | 0.99 | 0.99 | 1.99 | 2 | 100% |
| 500 | 1.99 | 1.99 | 3.98 | 4 | 100% |
| 200 | 4.97 | 4.97 | 9.94 | 10 | 100% |
| 100 | 9.92 | 9.92 | 19.83 | 20 | 100% |
| 50 | 19.69 | 19.67 | 39.35 | 40 | 100% |
| 20 | 48.09 | 48.29 | 96.36 | 100 | 100% |
| 10 | 92.29 | 93.42 | 185.89 | 200 | 100% |

![Delivered messages per second for all three modes](benchmarks/plots/rate.png)

### Mean latency across all polling intervals

Across the 63 load runs, the subscriber received 385,853 messages with a **mean latency of 24.339 ms**. Each message contributes equally, so faster polling intervals contribute more samples. The table separates the standalone runs from the two streams measured while both inputs were active.

| Interval (ms) | TCP only (ms) | RTU only (ms) | Concurrent TCP (ms) | Concurrent RTU (ms) | Combined mean (ms) |
|---:|---:|---:|---:|---:|---:|
| 1000 | 22.679 | 23.782 | 24.256 | 27.966 | 26.111 |
| 500 | 23.496 | 24.176 | 21.959 | 25.208 | 23.584 |
| 200 | 22.769 | 23.369 | 23.644 | 25.428 | 24.536 |
| 100 | 22.709 | 23.544 | 23.016 | 24.520 | 23.768 |
| 50 | 23.033 | 23.978 | 24.234 | 26.079 | 25.157 |
| 20 | 23.611 | 24.947 | 24.096 | 25.021 | 24.559 |
| 10 | 23.493 | 24.710 | 24.264 | 25.255 | 24.760 |

![Mean latency for TCP, RTU and concurrent polling](benchmarks/plots/mean-latency.png)

### Concurrent latency and resource use

Mean latency gives each delivered message equal weight across both inputs and all three runs. For each interval, the table shows the highest per-source P95 and P99 across the three runs. CPU is the mean gateway process utilisation as a percentage of one guest core. Peak memory is the highest resident memory high-water mark reported by the guest.

| Interval (ms) | Delivered | Mean latency (ms) | P95 (ms) | P99 (ms) | Max (ms) | CPU | Peak MiB |
|:---|---:|---:|---:|---:|---:|---:|---:|
| 1000 | 1,074 | 26.111 | 49.321 | 62.283 | 72.554 | 2.89% | 10.63 |
| 500 | 2,148 | 23.584 | 46.396 | 67.667 | 82.824 | 3.41% | 10.63 |
| 200 | 5,368 | 24.536 | 45.248 | 49.438 | 86.828 | 5.75% | 10.64 |
| 100 | 10,711 | 23.768 | 44.253 | 47.632 | 112.503 | 9.44% | 10.64 |
| 50 | 21,248 | 25.157 | 45.556 | 49.210 | 448.344 | 15.60% | 10.64 |
| 20 | 52,037 | 24.559 | 43.812 | 48.234 | 168.082 | 31.87% | 10.64 |
| 10 | 100,379 | 24.760 | 43.278 | 46.862 | 87.032 | 59.05% | 10.64 |

![Worst per-source P95 latency by polling interval](benchmarks/plots/p95.png)

![Mean single-core CPU utilisation by polling interval](benchmarks/plots/cpu.png)

### Standalone and concurrent operation at 10 ms

| Mode | Unique delivered | Messages per second | Mean latency (ms) | P95 (ms) | P99 (ms) | CPU | Peak MiB |
|:---|---:|---:|---:|---:|---:|---:|---:|
| Concurrent | 100,379 | 185.89 | 24.760 | 43.278 | 46.862 | 59.05% | 10.64 |
| RTU | 50,446 | 93.42 | 24.710 | 42.923 | 45.576 | 30.54% | 10.61 |
| TCP | 49,835 | 92.29 | 23.493 | 41.703 | 44.912 | 28.87% | 10.61 |

At 10 ms polling, mean latency was **24.760 ms**. The three concurrent runs delivered **100,379 of 100,379** valid responses in nine measured minutes. Throughput ranged from **185.72 to 186.10 messages/s**. The mean was 92.94% of the nominal 200 messages/s. The devices generated fewer responses than the ideal schedule predicted. All generated valid responses arrived.

Across all 63 load runs, the subscriber received **96,090** TCP-only samples, **96,798** RTU-only samples and **192,965** concurrent samples. The logs show zero unmatched valid responses, duplicates, invalid deliveries or integrity errors during these runs.

<details>
<summary>View all 63 load runs with individual throughput, latency and resource measurements</summary>

Each row covers one 180-second run. For concurrent runs, counts and rates combine both inputs. Percentiles show the higher of the two source values.

| Run | Mode | Interval (ms) | Repeat | Delivered | Msg per s | Mean latency (ms) | P95 (ms) | P99 (ms) | CPU | Peak MiB |
|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | TCP | 1000 | 1 | 179 | 0.994 | 23.266 | 42.417 | 45.914 | 2.51% | 10.59 |
| 2 | RTU | 1000 | 1 | 179 | 0.994 | 25.615 | 44.853 | 51.265 | 2.64% | 10.61 |
| 3 | Both | 1000 | 1 | 358 | 1.988 | 25.699 | 49.186 | 59.810 | 3.37% | 10.62 |
| 4 | TCP | 500 | 1 | 359 | 1.994 | 23.888 | 42.563 | 43.673 | 3.15% | 10.60 |
| 5 | RTU | 500 | 1 | 358 | 1.989 | 24.835 | 43.628 | 45.101 | 3.18% | 10.61 |
| 6 | Both | 500 | 1 | 716 | 3.978 | 24.460 | 46.396 | 55.748 | 3.99% | 10.63 |
| 7 | TCP | 200 | 1 | 894 | 4.967 | 23.626 | 41.677 | 43.589 | 5.01% | 10.60 |
| 8 | RTU | 200 | 1 | 894 | 4.967 | 23.756 | 41.523 | 44.279 | 4.63% | 10.61 |
| 9 | Both | 200 | 1 | 1,788 | 9.934 | 25.351 | 45.248 | 49.049 | 6.88% | 10.63 |
| 10 | TCP | 100 | 1 | 1,784 | 9.911 | 23.141 | 41.831 | 43.657 | 7.64% | 10.61 |
| 11 | RTU | 100 | 1 | 1,784 | 9.911 | 23.759 | 42.953 | 45.083 | 7.56% | 10.61 |
| 12 | Both | 100 | 1 | 3,568 | 19.822 | 25.495 | 44.253 | 47.632 | 11.09% | 10.63 |
| 13 | TCP | 50 | 1 | 3,540 | 19.667 | 23.821 | 41.484 | 43.396 | 12.31% | 10.60 |
| 14 | RTU | 50 | 1 | 3,535 | 19.639 | 25.102 | 42.942 | 45.187 | 11.87% | 10.61 |
| 15 | Both | 50 | 1 | 7,054 | 39.188 | 26.706 | 45.556 | 49.210 | 18.11% | 10.64 |
| 16 | TCP | 20 | 1 | 8,640 | 48.000 | 24.109 | 42.451 | 45.733 | 21.16% | 10.61 |
| 17 | RTU | 20 | 1 | 8,653 | 48.072 | 25.542 | 44.017 | 46.961 | 20.76% | 10.61 |
| 18 | Both | 20 | 1 | 17,314 | 96.188 | 24.964 | 43.812 | 48.234 | 33.23% | 10.64 |
| 19 | TCP | 10 | 1 | 16,550 | 91.944 | 23.729 | 41.703 | 44.912 | 29.45% | 10.60 |
| 20 | RTU | 10 | 1 | 16,810 | 93.389 | 24.671 | 42.923 | 45.416 | 31.32% | 10.61 |
| 21 | Both | 10 | 1 | 33,429 | 185.716 | 25.032 | 43.278 | 46.862 | 61.16% | 10.64 |
| 22 | TCP | 1000 | 2 | 179 | 0.994 | 22.541 | 42.301 | 48.545 | 2.07% | 10.60 |
| 23 | RTU | 1000 | 2 | 179 | 0.994 | 21.503 | 40.910 | 44.530 | 1.91% | 10.61 |
| 24 | Both | 1000 | 2 | 358 | 1.988 | 26.950 | 49.321 | 56.836 | 2.78% | 10.63 |
| 25 | TCP | 500 | 2 | 358 | 1.989 | 23.452 | 41.324 | 42.880 | 2.40% | 10.60 |
| 26 | RTU | 500 | 2 | 358 | 1.989 | 23.674 | 41.123 | 43.456 | 2.48% | 10.61 |
| 27 | Both | 500 | 2 | 716 | 3.978 | 22.598 | 45.068 | 65.250 | 3.12% | 10.63 |
| 28 | TCP | 200 | 2 | 895 | 4.972 | 22.333 | 40.393 | 42.422 | 3.69% | 10.61 |
| 29 | RTU | 200 | 2 | 894 | 4.967 | 23.238 | 41.982 | 43.436 | 3.54% | 10.59 |
| 30 | Both | 200 | 2 | 1,790 | 9.944 | 24.391 | 44.072 | 49.438 | 5.21% | 10.64 |
| 31 | TCP | 100 | 2 | 1,785 | 9.917 | 22.447 | 40.577 | 42.384 | 5.72% | 10.61 |
| 32 | RTU | 100 | 2 | 1,786 | 9.922 | 23.466 | 41.621 | 44.028 | 5.31% | 10.61 |
| 33 | Both | 100 | 2 | 3,571 | 19.839 | 22.929 | 42.845 | 45.859 | 8.60% | 10.63 |
| 34 | TCP | 50 | 2 | 3,547 | 19.706 | 22.617 | 40.721 | 42.328 | 9.07% | 10.61 |
| 35 | RTU | 50 | 2 | 3,544 | 19.689 | 23.292 | 41.293 | 43.287 | 8.63% | 10.61 |
| 36 | Both | 50 | 2 | 7,097 | 39.428 | 24.418 | 43.278 | 45.736 | 14.31% | 10.64 |
| 37 | TCP | 20 | 2 | 8,667 | 48.150 | 23.325 | 41.307 | 43.894 | 17.01% | 10.61 |
| 38 | RTU | 20 | 2 | 8,713 | 48.405 | 24.699 | 43.154 | 45.329 | 16.70% | 10.61 |
| 39 | Both | 20 | 2 | 17,367 | 96.483 | 24.373 | 43.106 | 45.970 | 31.25% | 10.64 |
| 40 | TCP | 10 | 2 | 16,627 | 92.372 | 23.471 | 41.576 | 43.358 | 28.66% | 10.61 |
| 41 | RTU | 10 | 2 | 16,805 | 93.361 | 24.804 | 42.899 | 45.576 | 30.87% | 10.61 |
| 42 | Both | 10 | 2 | 33,452 | 185.844 | 24.648 | 42.808 | 46.093 | 58.18% | 10.63 |
| 43 | TCP | 1000 | 3 | 179 | 0.994 | 22.229 | 41.842 | 49.057 | 2.03% | 10.60 |
| 44 | RTU | 1000 | 3 | 179 | 0.994 | 24.227 | 42.451 | 50.738 | 1.99% | 10.59 |
| 45 | Both | 1000 | 3 | 358 | 1.988 | 25.684 | 45.576 | 62.283 | 2.52% | 10.63 |
| 46 | TCP | 500 | 3 | 358 | 1.989 | 23.147 | 40.551 | 42.442 | 2.36% | 10.60 |
| 47 | RTU | 500 | 3 | 358 | 1.989 | 24.020 | 41.625 | 44.402 | 2.42% | 10.61 |
| 48 | Both | 500 | 3 | 716 | 3.978 | 23.694 | 46.138 | 67.667 | 3.13% | 10.63 |
| 49 | TCP | 200 | 3 | 895 | 4.972 | 22.350 | 40.687 | 42.276 | 3.67% | 10.60 |
| 50 | RTU | 200 | 3 | 895 | 4.972 | 23.113 | 41.451 | 43.278 | 3.58% | 10.61 |
| 51 | Both | 200 | 3 | 1,790 | 9.944 | 23.866 | 42.759 | 46.609 | 5.15% | 10.63 |
| 52 | TCP | 100 | 3 | 1,786 | 9.922 | 22.539 | 40.371 | 42.365 | 5.59% | 10.61 |
| 53 | RTU | 100 | 3 | 1,786 | 9.922 | 23.409 | 41.427 | 43.551 | 5.45% | 10.61 |
| 54 | Both | 100 | 3 | 3,572 | 19.844 | 22.881 | 41.933 | 46.032 | 8.63% | 10.64 |
| 55 | TCP | 50 | 3 | 3,547 | 19.706 | 22.663 | 40.750 | 42.497 | 9.40% | 10.60 |
| 56 | RTU | 50 | 3 | 3,544 | 19.689 | 23.543 | 41.527 | 43.415 | 8.91% | 10.61 |
| 57 | Both | 50 | 3 | 7,097 | 39.428 | 24.356 | 43.119 | 45.548 | 14.38% | 10.64 |
| 58 | TCP | 20 | 3 | 8,663 | 48.128 | 23.402 | 41.376 | 44.189 | 16.87% | 10.59 |
| 59 | RTU | 20 | 3 | 8,713 | 48.405 | 24.604 | 43.026 | 45.382 | 16.72% | 10.61 |
| 60 | Both | 20 | 3 | 17,356 | 96.423 | 24.342 | 43.117 | 45.888 | 31.13% | 10.63 |
| 61 | TCP | 10 | 3 | 16,658 | 92.544 | 23.280 | 41.290 | 42.977 | 28.51% | 10.61 |
| 62 | RTU | 10 | 3 | 16,831 | 93.505 | 24.657 | 42.810 | 45.317 | 29.43% | 10.60 |
| 63 | Both | 10 | 3 | 33,498 | 186.100 | 24.599 | 42.968 | 46.486 | 57.81% | 10.63 |

</details>

### Eight-hour soak measurement

Mean latency was **26.727 ms** across both inputs, with 26.117 ms for TCP and 27.338 ms for RTU. Both sources ran at a configured 1,000 ms interval. The subscriber received **57,288 of 57,289** valid responses (**99.99825%**). The one unmatched RTU response had transmission index 247713. The logs do not establish where it was lost.

The host recorded 28,800 seconds on its monotonic clock across approximately 19 hours 57 minutes of wall time. The results describe eight accumulated hours with an interruption.

| Metric | TCP | RTU |
|:---|---:|---:|
| Valid responses | 28,644 | 28,645 |
| Unique deliveries | 28,644 | 28,644 |
| Delivery | 100% | 99.9965% |
| Unmatched | 0 | 1 |
| Duplicates | 0 | 0 |
| Integrity errors | 0 | 0 |
| Invalid deliveries | 0 | 0 |
| Mean latency (ms) | 26.117 | 27.338 |
| Median latency (ms) | 24.775 | 25.734 |
| P95 latency (ms) | 42.859 | 44.750 |
| P99 latency (ms) | 48.454 | 50.342 |
| Maximum latency (ms) | 8,058.318 | 6,652.486 |
| Standard deviation of transmission gaps (ms) | 28.122 | 27.391 |

### Gateway process during the soak

| Measurement | Result |
|:---|---:|
| Resource samples | 13,511 |
| Sampled duration | 28,798.41 s |
| Process instances observed | 1 |
| Threads | 4 |
| Mean CPU, one core | 3.698% |
| Peak sampled CPU, one core | 74.0% |
| Mean resident memory | 10.672 MiB |
| Peak resident memory | 10.723 MiB |
| Final RSS minus initial RSS | +100 KiB |

Resident memory changed little over this run. Longer tests under different workloads would be needed to rule out slow memory growth.

### Mean message latency during fault tests

Each mean covers valid delivered messages from fault injection through the end of the test, including the recovery period. Buffered messages waited for the broker to return, so these two outage tests show much higher latency. A device that produced no responses during an outage contributed no samples during that gap.

| Scenario | TCP mean (ms) | RTU mean (ms) | Combined mean (ms) |
|:---|---:|---:|---:|
| TCP unavailable for 15 s | 27.086 | 26.139 | 26.461 |
| RTU unavailable for 15 s | 24.391 | 25.665 | 24.825 |
| TCP transaction ID mismatch | 25.291 | 24.345 | 24.804 |
| RTU CRC error | 23.977 | 29.084 | 26.453 |
| TCP response delayed 1.1 s | 24.518 | 23.001 | 23.736 |
| RTU response delayed 1.1 s | 20.767 | 20.733 | 20.751 |
| Broker stopped for 120 s | 54,581.137 | 54,583.414 | 54,582.275 |
| Gateway process killed | 38.051 | 40.381 | 39.216 |
| Broker stopped for 60 s + gateway killed midway | 25,126.081 | 25,125.581 | 25,125.831 |

### Time to first message after restoration

Times below measure the delay from the runner's restoration marker to the first subscriber receipt for each source. **Bold** marks the affected input for single-device faults. The other column measures the wait for the next message on the healthy input.

| Injected fault | TCP (ms) | RTU (ms) |
|:---|---:|---:|
| TCP unavailable for 15 s | **906.399** | 860.677 |
| RTU unavailable for 15 s | 865.591 | **1,603.445** |
| TCP transaction ID mismatch | **1,019.472** | 30.641 |
| RTU CRC error | 19.354 | **1,046.537** |
| TCP response delayed 1.1 s | **1,717.431** | 940.129 |
| RTU response delayed 1.1 s | 42.765 | **1,767.073** |
| Broker stopped for 120 s | 3,056.063 | 3,056.263 |
| Gateway process killed | 3,589.709 | 3,590.496 |
| Broker stopped for 60 s + gateway killed midway | 2,935.806 | 2,935.979 |

During each 15-second device outage, the healthy input produced 15 valid responses. The systemd service uses a three-second restart delay after process failure.

| Broker outage | TCP recovered | RTU recovered | Total recovered | Last buffered receipt after restore |
|:---|---:|---:|---:|---:|
| 120 s | 119 of 119 | 119 of 119 | 238 of 238 | 3,065.804 ms |
| 60 s with gateway restart | 57 of 57 | 57 of 57 | 114 of 114 | 2,940.393 ms |

The second experiment exercised SQLite persistence across a process restart. Recovery counts cover valid responses generated while the broker was offline. They exclude polls missed while the gateway was down.

### Measurement method and evidence

- **Delivery.** The runner matches responses by source, wrapping sequence number and simulated current, then checks voltage, power and timestamp ordering. A later receipt during catch-up counts toward the originating measurement window.
- **Latency.** The host uses the same monotonic clock for simulated device transmission and MQTT subscriber receipt. Mean latency is the sum of these elapsed times divided by the number of unique delivered responses. Percentiles use nearest rank. They exclude the time before the device sends its response.
- **Resources.** The runner uses guest process CPU ticks and uptime deltas, skipping intervals across process restarts. Memory values cover the gateway process only.
- **Evidence.** [Run summaries](benchmarks/results/summary.csv) · [CPU and memory](benchmarks/results/usage.csv) · [Recovery](benchmarks/results/recovery.csv) · [Event timeline](benchmarks/results/events.csv) · [Raw count cross-check](benchmarks/results/raw_crosscheck.csv) · [Benchmark runner](qemu-lab/runner.py)

## Embedded Linux implementation

The [Yocto layer](meta-edge/) builds the gateway with CMake and packages it with SQLite, libmosquitto and a systemd unit. The image recipe derives from `core-image-minimal`. The desktop lab stays on the host.

| Target | Yocto machine | Root filesystem | Approximate build size |
|:---|:---|:---|---:|
| QEMU ARM64 | `qemuarm64` | EXT4 | 145 MiB |
| Raspberry Pi 4, 64-bit | `raspberrypi4-64` | EXT3 | 172 MiB |

These are filesystem image sizes recorded during the builds. Only QEMU was used for the ARM64 performance measurements.

The [service](deploy/edge.service) runs as the dedicated `edge` user and reads `/etc/edge/gateway.conf`. Startup requires `/etc/edge/edge.key`. The service stores state in `/var/lib/edge`. The publisher checks the broker certificate and presents a client certificate. Keep deployment keys outside version control.

## Build and run the local simulator

On Ubuntu 22.04 or WSL, run these commands from the repository root.

```bash
sudo apt update
sudo apt install build-essential cmake python3 openssl libsqlite3-dev libmosquitto-dev mosquitto mosquitto-clients
bash run.sh
```

Open `http://127.0.0.1:8080`. The lab generates temporary TLS credentials and runs a local broker. Stop with Ctrl+C before running the tests.

```bash
bash run.sh test
python3 tests/web.py
```

For the ARM64 Yocto Scarthgap build, see [deployment instructions](DEPLOYMENT.md). For the original QEMU benchmark harness and constraints, see [benchmark methodology](docs/benchmark-methodology.md).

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
