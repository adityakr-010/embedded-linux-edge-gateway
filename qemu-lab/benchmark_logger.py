import csv
import time
import threading
from pathlib import Path
from datetime import datetime

RESULTS = Path(__file__).resolve().parent / "benchmarks"
RESULTS.mkdir(exist_ok=True)

class BenchmarkLogger:
    def __init__(self, protocol):
        self.protocol = protocol
        self.lock = threading.Lock()
        self.count = 0

        run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = RESULTS / f"{protocol}_tx_{run_id}.csv"

        self.file = open(filename, "x", newline="")
        self.writer = csv.writer(self.file)

        self.writer.writerow([
            "source",
            "sample_index",
            "sequence",
            "tx_monotonic_ns",
            "tx_wall_ns",
            "frame_bytes"
        ])

        self.file.flush()

    def transmit(self, sock, frame, sequence):
        with self.lock:
            wall_ns = time.time_ns()
            monotonic_ns = time.monotonic_ns()

            sock.sendall(frame)

            self.count += 1

            self.writer.writerow([
                self.protocol,
                self.count,
                sequence,
                monotonic_ns,
                wall_ns,
                len(frame)
            ])

            self.file.flush()
