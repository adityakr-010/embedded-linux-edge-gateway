import socket
import socketserver
import struct
import time
import os
from simulator.lab import body
from benchmark_logger import BenchmarkLogger

tcp_logger = BenchmarkLogger("tcp")
FRAGMENT = os.getenv("BENCH_FRAGMENT", "0") == "1"

class Meter(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            while True:
                q=self.request.recv(12,socket.MSG_WAITALL)
                if len(q)!=12:return
                tx,proto,size,unit,fn,reg,count=struct.unpack('>HHHBBHH',q)
                if (proto,size,unit,reg,count)!=(0,6,1,0,4) or fn not in (3,4):return
                lab=self.server.lab
                if lab.faults:
                    f=lab.faults.popleft()
                    if f=='exception':
                        self.request.sendall(struct.pack('>HHHBBB',tx,0,3,unit,fn|128,2))
                    if f=='timeout':time.sleep(1)
                    if f=='mismatch':self.request.sendall(struct.pack('>HHH',tx+1,0,11))
                    return
                data=struct.pack('>HHHBBB',tx,0,11,unit,fn,8)+body(lab.next('tcp'))
                sequence = int.from_bytes(data[9:11], "big")

                if FRAGMENT:
                    with tcp_logger.lock:
                        wall_ns = time.time_ns()
                        mono_ns = time.monotonic_ns()

                        self.request.sendall(data[:3])
                        time.sleep(.001)
                        self.request.sendall(data[3:])

                        tcp_logger.count += 1
                        tcp_logger.writer.writerow([
                            "tcp",
                            tcp_logger.count,
                            sequence,
                            mono_ns,
                            wall_ns,
                            len(data)
                        ])
                        tcp_logger.file.flush()
                else:
                    tcp_logger.transmit(
                        self.request, data, sequence
                    )
        except OSError:return

