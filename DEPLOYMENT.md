# Raspberry Pi 4 deployment plan

Target is a 64-bit Pi 4 with an external SocketCAN-compatible USB CAN adapter, USB RS485 adapter with auto-direction and a high-band SX1276 module on SPI0 CE0. The host tests do not require these parts.

## Yocto image

Use a Linux build machine prepared for the Yocto scarthgap branch. Obtain matching scarthgap branches of poky, meta-openembedded and meta-raspberrypi in sibling directories alongside this project, named edge. Keep the whole project together. The recipe references the C++ source above meta-edge and skips the desktop simulator.

    source poky/oe-init-build-env build-edge
    bitbake-layers add-layer ../meta-openembedded/meta-oe
    bitbake-layers add-layer ../meta-openembedded/meta-python
    bitbake-layers add-layer ../meta-openembedded/meta-networking
    bitbake-layers add-layer ../meta-raspberrypi
    bitbake-layers add-layer ../edge/meta-edge
    cat ../edge/deploy/local.conf.fragment >> conf/local.conf
    bitbake edge-image

Append the fragment once in a new build. Review the resulting kernel configuration and check the generated files in tmp/deploy/images/raspberrypi4-64. The recipe is supplied for target testing. Physical boot has not been validated in this review. Provision your own console access, networking and time synchronization. Check that the root filesystem has writable persistent space for /var/lib/edge.

## Provisioning

1. Edit /etc/edge/gateway.conf for actual hosts, register offsets, topic and site. Remove unused input keys. Keys are literal key=value without surrounding whitespace. The radio is disabled initially. Never copy demo addresses or mock ports into a field installation.
2. Provision a trusted broker CA, device certificate and its private key at the configured paths outside the source tree. Assign the key to root:edge with mode 0640. Configure the broker to require client certificates and authorize only the site topic. Give the dashboard a separate subscriber identity. TLS terminates at the MQTT broker. The demo HTTP viewer binds only to loopback and is not deployed on the image.
3. Check the specific USB devices and adapt the example udev rules to stable hardware identities. Configure the CAN interface before use, for example on a dedicated 500 kbit/s test bus with compatible nodes.

       sudo ip link set can0 down
       sudo ip link set can0 type can bitrate 500000
       sudo ip link set can0 up

4. Check group permissions for the serial and SPI devices. Start with one input. Run systemctl enable --now edge.service and journalctl -fu edge.service. The service skips startup until the device key exists. Correct the system clock before TLS testing. The gateway has no process-level watchdog beyond systemd restart on failure.
5. Run deploy/boot-check.sh with sh on the target after reboot. Record power-on to first valid message separately. The service start timestamp measures process launch only.

## ESP32 test nodes

Use a classic ESP32 DevKit and the Arduino ESP32 core. The sketch defaults to CAN, using GPIO21 TX and GPIO22 RX through an external compatible transceiver. Use an isolated test bus, a compatible peer with acknowledgment and correct termination at each end. The computer-side adapter must expose can0. The sketch sends synthetic telemetry once per second.

For a separate radio node set MODE to 2. Use the Arduino LoRa library by Sandeep Mistry with a compatible SX1276. Pins are SCK 18, MISO 19, MOSI 23, CS 5, reset 14 and DIO0 26. Set RADIO_HZ and lora_hz to the same locally authorized frequency for your equipment and enable lora=/dev/spidev0.0. Verify permitted radio parameters and antenna setup before transmission. The receiver uses SF7, 125 kHz, coding rate 4/5, explicit header, sync word 0x12 and payload CRC. Point-to-point packets have no authentication or encryption. Use synthetic, non-sensitive readings only. This is not LoRaWAN.

For real RS485 use a compatible responder with the documented map and 19200 8N2. This project includes a virtual serial responder. The ESP32 sketch covers CAN or LoRa only.

## Hardware acceptance

Log sequence numbers at transmitter and receiver, handling resets and wrap explicitly. Measure missing source sequences separately from missing committed database IDs. Record duplicate IDs before deduplication. Disconnect only the broker network for ten minutes, restore it and measure first successful delivery and backlog drain separately. Repeat after abrupt process termination. Log CPU, RSS, flash usage and temperature over a full shift. For end-to-end timing use synchronized clocks or a shared capture point. Validate receiver sensitivity and CAN/serial timing physically.
