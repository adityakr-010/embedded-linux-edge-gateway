#!/usr/bin/env bash
set -euo pipefail
umask 077

cd "$(dirname "$(realpath "$0")")"

LAB="$PWD"
PROJECT="$(dirname "$LAB")"
BUILD="$HOME/yocto/build-qemu"
QEMU="$BUILD/tmp/work/x86_64-linux/qemu-helper-native/1.0/recipe-sysroot-native/usr/bin/qemu-system-aarch64"

mkdir -p logs pids

cleanup() {
    for name in rtu tcp subscriber broker; do
        if [[ -f "pids/$name.pid" ]]; then
            kill "$(cat "pids/$name.pid")" 2>/dev/null || true
            rm -f "pids/$name.pid"
        fi
    done
}
trap cleanup EXIT

echo "[1/5] Starting MQTT broker"

mosquitto -c "$LAB/broker.conf" -v \
    > logs/broker.log 2>&1 &
echo $! > pids/broker.pid

sleep 1
kill -0 "$(cat pids/broker.pid)"

echo "[2/5] Starting MQTT subscriber"

mosquitto_sub \
    -h 127.0.0.1 \
    -p 18883 \
    --cafile certs/ca.pem \
    --cert certs/monitor.pem \
    --key certs/monitor.key \
    -V mqttv311 -i edge-monitor -c -t lab/data -q 1 \
    > logs/telemetry.jsonl 2> logs/subscriber.log &
echo $! > pids/subscriber.pid

echo "[3/5] Starting Modbus TCP simulator"

PYTHONPATH="$PROJECT" python3 -u - \
    > logs/tcp.log 2>&1 <<'PY' &
from simulator.lab import Server, Meter, Lab
import tempfile

with tempfile.TemporaryDirectory() as d:
    lab = Lab(d, False)
    server = Server(("127.0.0.1", 1502), Meter)
    server.lab = lab
    print("Modbus TCP ready on port 1502")
    server.serve_forever()
PY

echo $! > pids/tcp.pid

sleep 1
kill -0 "$(cat pids/tcp.pid)"

echo "[4/5] Preparing automatic RTU connection"

rm -f rtu.sock

PYTHONPATH="$PROJECT" python3 -u - "$LAB/rtu.sock" \
    > logs/rtu.log 2>&1 <<'PY' &
import socket
import sys
import time
from simulator.lab import crc, body

path = sys.argv[1]
sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

for attempt in range(300):
    try:
        sock.connect(path)
        break
    except (FileNotFoundError, ConnectionRefusedError):
        time.sleep(0.1)
else:
    raise RuntimeError("QEMU serial socket unavailable")

print("Modbus RTU connected")

n = 0
buffer = bytearray()

while True:
    data = sock.recv(256)
    if not data:
        break

    buffer.extend(data)

    while len(buffer) >= 8:
        request = bytes(buffer[:8])

        if (request[:6] != bytes.fromhex("010400000004")
                or crc(request[:6]) != request[6:]):
            del buffer[0]
            continue

        del buffer[:8]
        n += 1

        response = b"\x01\x04\x08" + body(n)
        response += crc(response)

        sock.sendall(response)
        print(f"RX: {request.hex(' ')}")
        print(f"TX: {response.hex(' ')} | seq={n}")
PY

echo $! > pids/rtu.pid

echo "[5/5] Booting ARM64 Yocto Linux"

"$QEMU" \
    -machine virt \
    -cpu cortex-a57 \
    -smp 4 \
    -m 256 \
    -kernel "$BUILD/tmp/deploy/images/qemuarm64/Image" \
    -drive if=none,file="$LAB/rtu-rootfs.ext4",format=raw,id=disk0 \
    -device virtio-blk-pci,drive=disk0 \
    -netdev user,id=net0 \
    -device virtio-net-pci,netdev=net0 \
    -serial mon:stdio \
    -chardev socket,id=rtu,path="$LAB/rtu.sock",server=on,wait=off \
    -device pci-serial,chardev=rtu \
    -nographic \
    -append "root=/dev/vda rw mem=256M ip=dhcp console=ttyAMA0 swiotlb=0"
