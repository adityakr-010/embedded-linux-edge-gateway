import csv
import json
import time
import signal
from pathlib import Path
from datetime import datetime
import paho.mqtt.client as mqtt

LAB = Path(__file__).resolve().parent
CERTS = LAB / "certs-new"
RESULTS = LAB / "benchmarks"
RESULTS.mkdir(exist_ok=True)

run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
filename = RESULTS / f"telemetry_{run_id}.csv"

output = open(filename, "x", newline="")
writer = csv.writer(output)

writer.writerow([
    "message_id",
    "source",
    "sequence",
    "gateway_ts_ms",
    "subscriber_ts_ns",
    "subscriber_monotonic_ns",
    "qos",
    "mqtt_dup",
    "retained",
    "payload_bytes",
    "voltage_dV",
    "current_mA",
    "power_W"
])

output.flush()

received = 0
errors = 0


def on_connect(client, userdata, flags, reason_code, properties):
    print(f"Connection: {reason_code}", flush=True)

    if not reason_code.is_failure:
        client.subscribe("lab/data", qos=1)


def on_message(client, userdata, message):
    global received, errors

    monotonic_ns = time.monotonic_ns()
    reception_ns = time.time_ns()

    try:
        data = json.loads(message.payload)

        writer.writerow([
            data["id"],
            data["source"],
            data["seq"],
            data["ts_ms"],
            reception_ns,
            monotonic_ns,
            message.qos,
            int(message.dup),
            int(message.retain),
            len(message.payload),
            data["voltage_dV"],
            data["current_mA"],
            data["power_W"]
        ])

        output.flush()
        received += 1

        if received % 100 == 0:
            print(f"Received: {received}", flush=True)

    except (ValueError, KeyError, TypeError) as error:
        errors += 1
        print(f"Invalid payload: {error}", flush=True)


client = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2,
    client_id="edge-monitor",
    clean_session=False,
    protocol=mqtt.MQTTv311
)

client.tls_set(
    ca_certs=str(CERTS / "ca.pem"),
    certfile=str(CERTS / "monitor.pem"),
    keyfile=str(CERTS / "monitor.key")
)

client.on_connect = on_connect
client.on_message = on_message
client.reconnect_delay_set(min_delay=1, max_delay=10)

signal.signal(signal.SIGTERM, lambda *_: client.disconnect())

print(f"Recording to {filename}", flush=True)

try:
    client.connect_async("127.0.0.1", 18883, 60)
    client.loop_forever(retry_first_connection=True)

except KeyboardInterrupt:
    client.disconnect()

finally:
    output.close()
    print(f"Total received: {received}")
    print(f"Invalid payloads: {errors}")
