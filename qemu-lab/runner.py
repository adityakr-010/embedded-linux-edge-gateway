#!/usr/bin/env python3
"""WSL runner for Aditya's ARM64 lab. Run alone. See --help for modes."""

import zipfile
import argparse, csv, datetime, json, math, os, queue, re, shutil, signal, socket
import socketserver, statistics, struct, subprocess as sp, sys, threading, time, traceback
from pathlib import Path
import paho.mqtt.client as mqtt

lab = Path.home() / "yocto/edge/qemu-lab"
bench = lab / "benchmarks"
build = Path.home() / "yocto/build-qemu"
qemu = (
    build
    / "tmp/work/x86_64-linux/qemu-helper-native/1.0/recipe-sysroot-native/usr/bin/qemu-system-aarch64"
)
kernel = build / "tmp/deploy/images/qemuarm64/Image"
cert = lab / "certs-new"
guest = r"""#!/bin/sh
set -eu
case "$1" in
init)
 systemctl stop edge.service
 mkdir -p /var/lib/edge
 cp /etc/edge/gateway.conf /tmp/bench-base
 for n in 1 2 3 4 5 6 7 8 9 10; do
  if ping -c 1 -W 2 10.0.2.2 >/dev/null; then exit 0; fi
  sleep 2
 done
 exit 1;;
start)
 systemctl stop edge.service
 {
  echo site=qemu01-run-$4
  echo db=/var/lib/edge/overnight-$4.db
  echo broker=10.0.2.2
  echo mqtt_port=18883
  echo topic=lab/data
  echo ca=/etc/edge/ca.pem
  echo cert=/etc/edge/edge.pem
  echo key=/etc/edge/edge.key
  echo interval_ms="$3"
  echo verbose=0
  if [ "$2" != rtu ]; then
   echo tcp=10.0.2.2
   echo tcp_port=1502
   echo tcp_unit=1
   echo tcp_fc=4
   echo tcp_offset=0
  fi
  if [ "$2" != tcp ]; then
   echo rtu=/dev/ttyS0
   echo rtu_unit=1
   echo rtu_fc=4
   echo rtu_offset=0
  fi
 } > /etc/edge/gateway.conf
 chmod 644 /etc/edge/gateway.conf
 systemctl start edge.service
 systemctl is-active --quiet edge.service;;
stop) systemctl stop edge.service;;
crash)
 p=$(systemctl show edge.service -p MainPID --value)
 [ "$p" -gt 1 ] && kill -9 "$p";;
monitor)
 while :;do
  p=$(pidof gateway 2>/dev/null || true)
  if [ -n "$p" ] && [ -r "/proc/$p/status" ]; then
   awk -v p="$p" '
   FILENAME=="/proc/uptime" {t=$1}
   FILENAME ~ /\/stat$/ {u=$14;s=$15;start=$22}
   /^VmRSS:/ {r=$2} /^VmHWM:/ {h=$2} /^Threads:/ {n=$2}
   END{if(t&&r&&start)printf "@@RES,%s,%s,%s,%s,%s,%s,%s,%s@@\n",t,p,start,u,s,r,h,n}' /proc/uptime /proc/"$p"/stat /proc/"$p"/status 2>/dev/null || :
  fi
  sleep 2
 done;;
esac
"""


def check(x, msg):
    if not x:
        raise RuntimeError(msg)


def stamp():
    return time.monotonic_ns()


def log(*args):
    print(datetime.datetime.now().isoformat(timespec="seconds"), *args, flush=True)


def thread(fn):
    def safe():
        try:
            fn()
        except Exception:
            if not closing:
                traceback.print_exc()
                broken.set()

    threading.Thread(target=safe, daemon=True).start()


def create(name, columns):
    f = (out / (name + ".csv")).open("x", buffering=1, newline="")
    w = csv.writer(f)
    w.writerow(columns.split())
    files.append(f)
    return w


def event(name, detail=""):
    with lock:
        events.writerow([stamp(), time.time_ns(), phase, name, detail])
    log(phase, name, detail)


def crc(data):
    n = 65535
    for b in data:
        n ^= b
        for _ in range(8):
            n = (n >> 1) ^ (40961 if n & 1 else 0)
    return struct.pack("<H", n)


def reply(s, k, request, txid=0, fn=4):
    global fault
    with lock:
        counter[k] += 1
        n = counter[k]
        mode = fault
        if mode in (k + "-bad", k + "-delay"):
            fault = ""
        group = phase
    if mode == k + "-down":
        if k == "tcp":
            return False
        return True
    # Wire format matches the original lab. Current also disambiguates sequence wraps.
    body = struct.pack(">HHHH", n % 65536, 2300, 1000 + n % 100, 230 + n % 20)
    if k == "tcp":
        b = (
            struct.pack(
                ">HHHBBB", (txid + int(mode == "tcp-bad")) % 65536, 0, 11, 1, fn, 8
            )
            + body
        )
    else:
        b = b"\x01\x04\x08" + body
        b += crc(b)
        if mode == "rtu-bad":
            b = b[:-1] + bytes([b[-1] ^ 1])
    state = "valid"
    if mode == k + "-bad":
        state = "invalid"
    if mode == k + "-delay":
        state = "late"
        time.sleep(1.1)
    t = stamp()
    try:
        s.sendall(b)
    except OSError:
        state = "send_error"
    with lock:
        tx.writerow([t, group, k, n, n % 65536, request, len(b), state])
        if group == phase:
            sent.append((t, k, n, state))
    return state != "send_error" and state != "late"


class Meter(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            while True:
                b = self.request.recv(12, socket.MSG_WAITALL)
                if len(b) != 12:
                    return
                t = stamp()
                tid, proto, length, unit, fn, start, count = struct.unpack(
                    ">HHHBBHH", b
                )
                if (proto, length, unit, start, count) != (0, 6, 1, 0, 4) or fn not in (
                    3,
                    4,
                ):
                    return
                if not reply(self.request, "tcp", t, tid, fn):
                    return
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serial_peer():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    with s:
        for _ in range(600):
            try:
                s.connect(str(out / "rtu.sock"))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                time.sleep(0.1)
        else:
            raise RuntimeError("No QEMU serial socket")
        buf = bytearray()
        while True:
            b = s.recv(512)
            if not b:
                return
            buf.extend(b)
            while len(buf) >= 8:
                if buf[:6] != bytes.fromhex("010400000004") or buf[6:8] != crc(buf[:6]):
                    del buf[0]
                    continue
                del buf[:8]
                reply(s, "rtu", stamp())


def message(c, ctx, m):
    t = stamp()
    try:
        v = json.loads(m.payload)
        k = v["source"]
        seq = int(v["seq"])
        cur = int(v["current_mA"])
        rid = v["id"]
        volts = int(v["voltage_dV"])
        power = int(v["power_W"])
        with lock:
            rx.writerow(
                [
                    t,
                    phase,
                    k,
                    seq,
                    cur,
                    volts,
                    power,
                    rid,
                    v["ts_ms"],
                    m.qos,
                    int(m.dup),
                    int(m.retain),
                    len(m.payload),
                ]
            )
            received.append((t, k, seq, cur, volts, power, rid))
            last[k] = t
    except Exception:
        traceback.print_exc()
        broken.set()


def connected(c, ctx, flags, rc, props=None):
    if getattr(rc, "is_failure", rc != 0):
        broken.set()
        return
    c.subscribe("lab/data", 1)


def subscribed(c, ctx, mid, reasons, props=None):
    if not reasons or getattr(reasons[0], "is_failure", reasons[0] == 128):
        broken.set()
    else:
        online.set()


def disconnected(*args):
    online.clear()


def start_broker():
    global broker
    broker = sp.Popen(
        ["mosquitto", "-c", str(out / "broker.conf")],
        stdout=brokerlog,
        stderr=sp.STDOUT,
    )


def end_broker():
    if broker and broker.poll() is None:
        broker.terminate()
        broker.wait(10)


def connect_monitor():
    global client
    client = mqtt.Client(
        *(
            [mqtt.CallbackAPIVersion.VERSION2]
            if hasattr(mqtt, "CallbackAPIVersion")
            else []
        ),
        client_id="edge-monitor",
        clean_session=False,
        protocol=mqtt.MQTTv311,
    )
    client.tls_set(
        str(cert / "ca.pem"), str(cert / "monitor.pem"), str(cert / "monitor.key")
    )
    client.on_message = message
    client.on_connect = connected
    client.on_disconnect = disconnected
    client.on_subscribe = subscribed
    client.reconnect_delay_set(1, 3)
    client.connect_async("127.0.0.1", 18883, 30)
    client.loop_start()
    check(
        online.wait(15),
        "MQTT subscription failed. Inspect broker.log and certificates.",
    )


def console():
    tail = b""
    while True:
        chunk = os.read(vm.stdout.fileno(), 4096)
        if not chunk:
            return
        qlog.write(chunk)
        tail = (tail + chunk)[-8192:]
        if b"login:" in tail:
            login.set()
        if b"root@qemuarm64:" in tail and b"#" in tail.split(b"root@qemuarm64:")[-1]:
            prompt.set()
        while True:
            m = re.search(rb"@@(RES,[0-9.,]+|DONE,[0-9]+,[0-9]+)@@", tail)
            if not m:
                break
            fields = m[1].decode().split(",")
            tail = tail[m.end() :]
            if fields[0] == "DONE":
                acks.put((int(fields[1]), int(fields[2])))
            elif len(fields) == 9:
                with lock:
                    t = stamp()
                    resources.writerow([t, phase, *fields[1:]])
                    samples.append((t, *map(float, fields[1:])))


def send(line):
    vm.stdin.write((line + "\n").encode())
    vm.stdin.flush()


def command(cmd):
    global token
    token += 1
    send(cmd + f"; printf '\\n@@DONE,{token},%s@@\\n' \"$?\"")
    try:
        i, status = acks.get(timeout=65)
    except queue.Empty:
        raise RuntimeError("Guest command timed out: " + cmd + " (see serial.log)")
    check(
        i == token and status == 0, "Guest command failed: " + cmd + " (see serial.log)"
    )


def boot():
    global vm
    image = out / "guest.ext4"
    shutil.copyfile(lab / "benchmark-rootfs.ext4", image)
    (out / "control.sh").write_text(guest)

    def debug(arg, write=False):
        return sp.check_output(
            ["debugfs"] + (["-w"] if write else []) + ["-R", arg, str(image)],
            cwd=out,
            stderr=sp.DEVNULL,
        )

    for name in ["ca.pem", "edge.pem", "edge.key"]:
        check(
            debug("cat /etc/edge/" + name) == (cert / name).read_bytes(),
            "Mismatched guest certificate: " + name,
        )
    debug("write control.sh /overnight.sh", True)
    check(
        debug("cat /overnight.sh") == guest.encode(),
        "Could not install guest helper on copy. Check clean shutdown.",
    )
    event("boot")
    vm = sp.Popen(
        [
            str(qemu),
            "-machine",
            "virt",
            "-cpu",
            "cortex-a57",
            "-smp",
            "4",
            "-m",
            "256",
            "-kernel",
            str(kernel),
            "-drive",
            "if=none,file=" + str(image) + ",format=raw,id=disk0",
            "-device",
            "virtio-blk-pci,drive=disk0",
            "-netdev",
            "user,id=net0",
            "-device",
            "virtio-net-pci,netdev=net0",
            "-serial",
            "stdio",
            "-monitor",
            "none",
            "-display",
            "none",
            "-chardev",
            "socket,id=rtu,path=" + str(out / "rtu.sock") + ",server=on,wait=off",
            "-device",
            "pci-serial,chardev=rtu",
            "-append",
            "root=/dev/vda rw mem=256M ip=dhcp console=ttyAMA0 swiotlb=0",
        ],
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        stderr=sp.STDOUT,
        bufsize=0,
    )
    thread(console)
    thread(serial_peer)
    check(
        login.wait(150) or prompt.is_set(), "Guest login not detected. See serial.log"
    )
    if not prompt.is_set():
        send("root")
    check(prompt.wait(30), "Expected passwordless root console. See serial.log")
    command("sh /overnight.sh init")
    command("sh /overnight.sh monitor & :")
    event("ready")


def watch():
    check(not broken.is_set(), "A logging worker failed")
    check(vm.poll() is None, "QEMU stopped. Check serial.log")
    check(shutil.disk_usage(out).free > 250_000_000, "Low WSL free space")


def sleep(n):
    end = time.monotonic() + n
    progress = time.monotonic() + 300
    while time.monotonic() < end:
        watch()
        if time.monotonic() > progress:
            log(
                phase,
                "minutes remaining",
                round((end - time.monotonic()) / 60, 1),
                "received",
                len(received),
            )
            progress += 300
        time.sleep(min(0.5, max(0, end - time.monotonic())))


def wait_for(fn, limit, label):
    end = time.monotonic() + limit
    while not fn():
        check(time.monotonic() < end, label)
        sleep(0.1)


def begin(label):
    global phase
    with lock:
        phase = label
        sent.clear()
        received.clear()
        samples.clear()
    event("phase")


def inputs(mode):
    return ["tcp", "rtu"] if mode == "concurrent" else [mode]


def start(mode, ms):
    global trial_id
    trial_id += 1
    t = stamp()
    command(f"sh /overnight.sh start {mode} {ms} {trial_id}")
    wait_for(
        lambda: all(last.get(k, 0) > t for k in inputs(mode)) and online.is_set(),
        40,
        "Missing input or subscriber: " + mode,
    )
    event("first_data", round((stamp() - t) / 1e6, 2))


def pct(xs, q):
    return round(sorted(xs)[math.ceil(len(xs) * q) - 1], 3) if xs else ""


def stats(label, mode, ms, a, b):
    with lock:
        txs = sent.copy()
        rxs = received.copy()
        res = samples.copy()
    duration = (b - a) / 1e9
    info = {
        "phase": label,
        "mode": mode,
        "interval_ms": ms,
        "duration_s": round(duration, 3),
    }
    lines = []
    for k in inputs(mode):
        group = [(t, n, state) for t, s, n, state in txs if s == k and a <= t < b]
        # n mod 65536 and n mod 100 jointly repeat after 1,638,400 samples.
        # Each phase here stays below that limit at its configured rate.
        idx = {(n % 65536, 1000 + n % 100): (t, n, state) for t, n, state in group}
        check(len(idx) == len(group), "Ambiguous sample identities")
        valid = sum(s == "valid" for _, _, s in group)
        seen = set()
        dups = bad = unexpected = 0
        lat = []
        first = 0
        for t, source, seq, current, v, w, rid in rxs:
            if source != k or (seq, current) not in idx:
                continue
            t0, n, state = idx[seq, current]
            if state != "valid":
                unexpected += 1
                continue
            if t < t0 or w != 230 + n % 20 or v != 2300:
                bad += 1
                continue
            if n in seen:
                dups += 1
                continue
            seen.add(n)
            lat.append((t - t0) / 1e6)
            if not first:
                first = t
        gaps = [(v[0] - u[0]) / 1e6 for u, v in zip(group, group[1:])]
        line = dict(
            **info,
            source=k,
            sent=valid,
            unique=len(seen),
            unmatched=valid - len(seen),
            duplicates=dups,
            invalid_delivered=unexpected,
            integrity_errors=bad,
            delivered_per_s=round(len(seen) / duration, 3),
            mean_ms=round(statistics.mean(lat), 3) if lat else "",
            p50_ms=pct(lat, 0.5),
            p95_ms=pct(lat, 0.95),
            p99_ms=pct(lat, 0.99),
            max_ms=pct(lat, 1),
            jitter_sd_ms=round(statistics.pstdev(gaps), 3) if gaps else "",
        )
        lines.append(line)
        summary.writerow(line.values())
        log(
            label,
            k,
            "unique/valid",
            len(seen),
            "/",
            valid,
            "duplicates",
            dups,
            "p95 ms",
            line["p95_ms"],
        )
    rows = [r for r in res if a <= r[0] < b]
    ratios = []
    duration_ticks = 0
    dt = 0
    for u, v in zip(rows, rows[1:]):
        if u[2:4] != v[2:4] or v[1] <= u[1]:
            continue
        delta = v[4] + v[5] - u[4] - u[5]
        seconds = v[1] - u[1]
        duration_ticks += delta
        dt += seconds
        ratios.append(delta / seconds)
    mem = [r[6] / 1024 for r in rows]
    usage.writerow(
        [
            label,
            len(rows),
            len(set(r[2:4] for r in rows)),
            round(dt, 2),
            round(duration_ticks / dt, 3) if dt else "",
            max(ratios, default=""),
            statistics.mean(mem) if mem else "",
            max((r[7] / 1024 for r in rows), default=""),
            mem[-1] - mem[0] if mem else "",
        ]
    )
    if dt < duration * 0.85 or any(
        not x["unique"]
        or x["duplicates"]
        or x["unmatched"]
        or x["integrity_errors"]
        or x["invalid_delivered"]
        for x in lines
    ):
        event("REVIEW", "inspect summary and resources")
    for f in files:
        f.flush()
    return lines, rows


def finish(label, mode, ms, a, b):
    event("measure_end")
    sleep(5)
    # A bounded catch-up window. Count any late arrivals separately in the raw logs.
    if ms < 100:
        with lock:
            pending = {
                (k, n % 65536, 1000 + n % 100)
                for t, k, n, state in sent
                if a <= t < b and state == "valid"
            }
            pending.difference_update((k, n, c) for t, k, n, c, *rest in received)
        if pending:
            event("catch_up", len(pending))
            deadline = time.monotonic() + 25
            while pending and time.monotonic() < deadline:
                sleep(1)
                with lock:
                    pending.difference_update(
                        (k, n, c) for t, k, n, c, *rest in received
                    )

    command("sh /overnight.sh stop")
    sleep(0.5)
    event("stopped")
    return stats(label, mode, ms, a, b)


def trial(label, mode, ms, warm, duration):
    begin(label)
    start(mode, ms)
    event("warmup", warm)
    sleep(warm)
    a = stamp()
    event("measure_start", duration)
    sleep(duration)
    return finish(label, mode, ms, a, stamp())


def failover(label, action, length):
    global fault
    begin(label)
    start("concurrent", 1000)
    sleep(5)
    a = stamp()
    event("fault_start", action)
    wanted = inputs("concurrent")
    if action in ("broker", "broker-crash"):
        end_broker()
        wait_for(lambda: not online.is_set(), 8, "Subscriber stayed connected")
        if action == "broker-crash":
            sleep(length / 2)
            event("kill_gateway")
            command("sh /overnight.sh crash")
            sleep(length / 2)
        else:
            sleep(length)
        restore = stamp()
        start_broker()
    elif action == "crash":
        command("sh /overnight.sh crash")
        restore = stamp()
    else:
        wanted = [action.split("-")[0]]
        fault = action
        if action.endswith("down"):
            sleep(length)
        else:
            wait_for(lambda: not fault, 10, "No simulation fault triggered")
        fault = ""
        restore = stamp()
    event("restore", action)
    deadline = time.monotonic() + 60
    while not (all(last.get(k, 0) > restore for k in wanted) and online.is_set()):
        if time.monotonic() > deadline:
            break
        sleep(0.1)
    sleep(15)
    lines, res = finish(label, "concurrent", 1000, a, stamp())
    for k in inputs("concurrent"):
        start_rx = [t for t, s, *_ in received if s == k and t >= restore]
        if not start_rx:
            event("REVIEW", "no recovery observed for " + k)
        offline = {
            (n % 65536, 1000 + n % 100)
            for t, s, n, state in sent
            if a <= t < restore and s == k and state == "valid"
        }
        recovered = {}
        for t, s, n, cur, *_ in received:
            if s == k and t >= restore and (n, cur) in offline:
                recovered.setdefault((n, cur), t)
        ms = lambda t: round((t - restore) / 1e6, 3)
        recovery.writerow(
            [
                label,
                k,
                ms(min(start_rx)) if start_rx else "",
                len(offline),
                len(recovered),
                (
                    ms(max(recovered.values()))
                    if offline and len(offline) == len(recovered)
                    else ""
                ),
            ]
        )


def running_vm():
    for p in Path("/proc").glob("[0-9]*/comm"):
        try:
            if "qemu-system-aar" in p.read_text():
                return True
        except (OSError, UnicodeError):
            continue
    return False


def archive():
    with lock:
        for f in files:
            f.flush()
        with zipfile.ZipFile(
            out / "share-results.zip",
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=3,
        ) as z:
            for p in sorted(out.glob("*.csv")):
                z.write(p, p.name)
    log("CSV archive", out / "share-results.zip")


def setup():
    global out, files, tx, rx, resources, events, summary, usage, recovery, brokerlog, qlog
    check(os.getuid() != 0, "Run as your normal WSL user")
    for name in ["mosquitto", "openssl", "debugfs"]:
        check(shutil.which(name), "Missing " + name)
    for p in (
        kernel,
        qemu,
        lab / "benchmark-rootfs.ext4",
        lab / "benchmark-broker.conf",
        bench / "experiment_matrix.csv",
    ):
        check(p.is_file(), str(p) + " missing")
    check(not running_vm(), "Stop existing QEMU first")
    for port in [1502, 18883]:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", port))
    check(shutil.disk_usage(bench).free > 2_000_000_000, "Need working space in WSL")
    for name in ["edge", "monitor", "broker", "ca"]:
        check(
            sp.run(
                [
                    "openssl",
                    "x509",
                    "-in",
                    str(cert / (name + ".pem")),
                    "-checkend",
                    str(14 * 3600),
                    "-noout",
                ],
                stdout=sp.DEVNULL,
            ).returncode
            == 0,
            "Less than 14h on " + name + " certificate",
        )
    with (bench / "experiment_matrix.csv").open() as f:
        plan = list(csv.DictReader(f))
    check(
        len({x["experiment_id"] for x in plan}) == 63,
        "Expected 63 distinct experiment IDs",
    )
    check(
        len(plan) == 63
        and {(x["mode"], int(x["interval_ms"]), int(x["repetition"])) for x in plan}
        == {
            (m, i, r)
            for m in ["tcp", "rtu", "concurrent"]
            for i in [1000, 500, 200, 100, 50, 20, 10]
            for r in [1, 2, 3]
        },
        "Unexpected experiment matrix",
    )
    check(
        all(x["warmup_s"] == "30" and x["duration_s"] == "180" for x in plan),
        "Unexpected window lengths",
    )
    out = bench / datetime.datetime.now().strftime("night-%Y%m%d-%H%M%S")
    out.mkdir(mode=0o700)
    log("Results:", out)
    shutil.copy(bench / "experiment_matrix.csv", out)
    shutil.copy(__file__, out / "runner.py")
    (out / "mqtt").mkdir()
    broker_cfg = (lab / "benchmark-broker.conf").read_text()
    check(
        "listener 18883 127.0.0.1" in broker_cfg
        and "require_certificate true" in broker_cfg
        and "certs-new/" in broker_cfg,
        "Unexpected broker settings",
    )
    broker_cfg = re.sub(
        r"(?m)^persistence_location .*$",
        f"persistence_location {out}/mqtt/",
        broker_cfg,
    )
    (out / "broker.conf").write_text(broker_cfg)
    brokerlog = (out / "broker.log").open("wb")
    qlog = (out / "serial.log").open("wb", buffering=0)
    tx = create("tx", "tx_ns phase source index seq request_ns bytes state")
    rx = create(
        "rx",
        "rx_ns phase source seq current_mA voltage_dV power_W id guest_ms qos dup retained bytes",
    )
    resources = create(
        "resources",
        "host_ns phase uptime_s pid start_tick user_ticks sys_ticks rss_kb hwm_kb threads",
    )
    events = create("events", "mono_ns epoch_ns phase event detail")
    summary = create(
        "summary",
        "phase mode interval_ms duration_s source sent unique unmatched duplicates invalid_delivered integrity_errors delivered_per_s mean_ms p50_ms p95_ms p99_ms max_ms jitter_sd_ms",
    )
    usage = create(
        "usage",
        "phase samples processes sampled_seconds cpu_one_core_pct peak_sampled_pct mean_rss_mib peak_hwm_mib rss_delta_mib",
    )
    recovery = create(
        "recovery",
        "phase source restore_to_first_rx_ms valid_during_fault recovered_after_restore restore_to_last_backlog_ms",
    )
    return plan


def main():
    global server
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        choices=["all", "smoke", "matrix", "faults", "soak", "extra"],
        default="all",
        help="extra runs faults and soak only",
    )
    which = parser.parse_args().only
    plan = setup()
    server = Server(("127.0.0.1", 1502), Meter)
    thread(server.serve_forever)
    start_broker()
    connect_monitor()
    boot()
    lines, observations = trial("smoke", "concurrent", 1000, 5, 12)
    check(
        len(observations) >= 2
        and all(
            x["unique"] >= 5 and not x["unmatched"] and not x["integrity_errors"]
            for x in lines
        ),
        "Smoke test failed. See serial.log and CSVs",
    )
    event("SMOKE PASSED", "safe to leave running")
    if which in ("all", "matrix"):
        for row in plan:
            trial(
                "run-" + row["experiment_id"],
                row["mode"],
                int(row["interval_ms"]),
                30,
                180,
            )
    if which in ("all", "faults", "extra"):
        for name, n in [
            ("tcp-down", 15),
            ("rtu-down", 15),
            ("tcp-bad", 0),
            ("rtu-bad", 0),
            ("tcp-delay", 0),
            ("rtu-delay", 0),
            ("broker", 120),
            ("crash", 0),
            ("broker-crash", 60),
        ]:
            failover("fault-" + name, name, n)
    if which in ("all", "soak", "extra"):
        trial("soak", "concurrent", 1000, 30, 8 * 3600)
    event("FINISHED", "Review summary.csv, usage.csv, recovery.csv and events.csv")
    archive()
    (out / "COMPLETE").write_text(which + "\n")


vm = server = broker = client = out = None
files = []
lock = threading.RLock()
broken = threading.Event()
online = threading.Event()
login = threading.Event()
prompt = threading.Event()
acks = queue.Queue()
trial_id = 0
token = 0
phase = "boot"
sent = []
received = []
samples = []
last = {}
counter = {"tcp": 0, "rtu": 0}
fault = ""
closing = False
if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except BaseException:
        if out and out.exists():
            (out / "ERROR.txt").write_text(traceback.format_exc())
        raise
    finally:
        closing = True
        if vm and vm.poll() is None:
            try:
                send("poweroff")
                vm.wait(35)
            except Exception:
                if vm.poll() is None:
                    vm.terminate()
                    vm.wait(10)
        if server:
            server.shutdown()
            server.server_close()
        if client:
            client.disconnect()
            client.loop_stop()
        end_broker()
        for f in files:
            f.close()
