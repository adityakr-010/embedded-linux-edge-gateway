# Multi-protocol edge gateway

Four read-only inputs, one C++17 process, one SQLite outbox and one MQTT/TLS connection. The included Python lab replaces the factory and the dashboard host. The embedded gateway itself uses no Python.

## Start in WSL Ubuntu 22.04

Extract the ZIP into a new directory under your Linux home. Keep the earlier industrial-gateway folder as your plain TCP lesson. Open the new folder in VS Code with WSL. In the integrated terminal, from the directory containing CMakeLists.txt, run

    sudo apt update
    sudo apt install build-essential cmake python3 openssl libsqlite3-dev libmosquitto-dev mosquitto mosquitto-clients
    bash run.sh

Open http://127.0.0.1:8080 in your browser. Wait for four live inputs. Stop with Ctrl+C. The lab launches its own local broker on 18883, generates temporary certificates and deletes its temporary database and keys at exit. Leave TCP 1502, 18883 and 8080 and UDP 19501 and 19502 free. Use a normal user account. The distro's default MQTT listener is not used.

Stop the demo before running the independent checks.

    bash run.sh test
    python3 tests/web.py

## Continue your TCP lesson

After the first build, stop the lab and use two WSL terminals in this folder.

    ./build/meter

    ./build/gateway simulator/lesson.conf

The first terminal prints raw frames. The second prints normalized fields. Stop and restart just the meter. The gateway retries automatically. This lesson deliberately disables publishing and stores records in lesson.db. Stop the process when finished. The full demo uses a separate database.

Compare the old GET_VOLTAGE string with the first request below. The meter prints the header and PDU on separate lines.

    00 01 00 00 00 06 01 03 00 00 00 04
    00 01 00 00 00 0B 01 03 08 00 01 08 FC 03 E8 00 E6

| Request bytes | Meaning |
|---|---|
| 00 01 | Transaction number, echoed in response |
| 00 00 | Modbus protocol identifier |
| 00 06 | Six remaining bytes, including unit |
| 01 | Unit 1 |
| 03 | Read holding registers |
| 00 00 | First register offset |
| 00 04 | Four consecutive words |

The response contains 08 data bytes. Register 1 is 0x08FC = 2300 decivolts = 230.0 V. TCP can split a frame across reads. Follow transfer() and readRegisters() in include/modbus.hpp to see how partial reads and timeouts work. The gateway reads FC03 and FC04. The training meter supports one active client at a time. There are no write commands.

## Common device contract

| Offset | Unsigned 16-bit big-endian value |
|---|---|
| 0 | Device sequence, wrapping at 65536 |
| 1 | Voltage in tenths of a volt |
| 2 | Current in mA |
| 3 | Active power in whole W |

CAN and point-to-point LoRa use precisely the same eight data bytes. This is a custom test contract. Adapt the map to each real instrument. Synthetic values exercise parsing and do not constitute calibrated measurements.

Each enabled input has one worker. TCP uses one numeric IPv4 address. RTU uses a POSIX serial port at 19200 8N2. A single transaction has a 750 ms deadline. On a fault that worker reopens the connection after one second. CAN expects standard ID 0x321. The radio worker polls an SX1276 over Linux spidev. The lab feeds those last two decoders by loopback UDP, including a Linux can_frame layout for CAN. It never transmits RF.

SQLite commits each accepted sample before transmission. The publisher sends the oldest record with QoS 1, checks PUBACK, then removes that row. The site and persistent row ID form a deduplication key. A crash after broker receipt may replay a duplicate. Losing or recreating the database resets the identifier sequence, so change the site identifier on replacement. Broker acknowledgment does not prove a dashboard consumed a message. In particular, use durable sessions and persistent broker storage when subscribers can go offline.

## Source map

| Path | Contents |
|---|---|
| src/main.cpp | Config, worker lifecycle, input handling, normalized measurements |
| include/modbus.hpp | TCP and RTU transport, validation and CRC |
| include/radio.hpp | SPI radio and Linux input support |
| include/outbox.hpp | SQLite queue and mutual TLS MQTT |
| simulator/ | C++ meter, Python device harness, local subscriber dashboard |
| nodes/ | ESP32 CAN or point-to-point LoRa test sketch |
| deploy/, meta-edge/ | Raspberry Pi 4 configuration, systemd unit and Yocto layer |
| tests/ | Protocol checks, web smoke test and captured example run |

Read DEPLOYMENT.md before attempting hardware. See VALIDATION.md for the limits of the measured results.
