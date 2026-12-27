"""Standalone Linux test plant. Run from the repository root after building."""
import json, os, pty, signal, socket, sqlite3, struct, subprocess as sp
import tempfile, threading, time, socketserver, sys, http.server
from pathlib import Path
from collections import deque

def crc(data):
    n=65535
    for b in data:
        n ^= b
        for _ in range(8):
            n=(n>>1) ^ (0xa001 if n&1 else 0)
    return struct.pack('<H',n)

def body(n):
    return struct.pack('>4H',n%65536,2300,1000+n%100,230+n%20)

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
                self.request.sendall(data[:3])
                time.sleep(.001)
                self.request.sendall(data[3:])
        except OSError:return

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address=True
    daemon_threads=True

def wait(condition,seconds=12):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if condition():return
        time.sleep(.02)
    raise RuntimeError('Timeout waiting for '+str(condition))

class Lab:
    def __init__(self,d,testing):
        self.path=Path(d)
        self.log=open(self.path/'log','w')
        self.procs=[]
        self.rows=[]
        self.latest={}
        self.counter=dict.fromkeys(['tcp','rtu','can','lora'],0)
        self.active=True
        self.faults=deque(['mismatch','exception','timeout'] if testing else [])
        self.bad_crc=testing
        self.interval=.1 if testing else 1
        self.testing=testing

    def next(self,k):
        self.counter[k]+=1
        return self.counter[k]

    def thread(self,f):
        threading.Thread(target=f,daemon=True).start()

    def run(self,args,pipe=False):
        p=sp.Popen(args,cwd=self.path,stderr=self.log,stdout=sp.PIPE if pipe else self.log,text=True)
        self.procs.append(p)
        return p

    def start(self):
        sp.run(['bash','simulator/certs.sh',self.path],check=True)
        self.server=Server(('127.0.0.1',1502),Meter)
        self.server.lab=self
        self.thread(self.server.serve_forever)
        self.master,self.slave=pty.openpty()
        self.thread(self.rtu)
        self.thread(self.frames)
        (self.path/'acl').write_text('user edge\ntopic write lab/data\nuser monitor\ntopic read lab/data\n')
        (self.path/'acl').chmod(0o600)
        (self.path/'broker.conf').write_text(f'''listener 18883 127.0.0.1
cafile {self.path}/ca.pem
certfile {self.path}/broker.pem
keyfile {self.path}/broker.key
require_certificate true
use_identity_as_username true
allow_anonymous false
acl_file {self.path}/acl
'''+('user root\n' if os.getuid()==0 else ''))
        (self.path/'gateway.conf').write_text(f'''site=bench
db=queue.db
broker=127.0.0.1
mqtt_port=18883
topic=lab/data
ca=ca.pem
cert=edge.pem
key=edge.key
tcp=127.0.0.1
tcp_port=1502
rtu={os.ttyname(self.slave)}
rtu_fc=4
can=mock:19501
lora=mock:19502
interval_ms={int(self.interval*1000)}
''')
        self.broker()
        self.gateway()

    def gateway(self):
        self.gw=self.run([str(Path('build/gateway').resolve()),'gateway.conf'])

    def broker(self):
        self.mq=self.run(['mosquitto','-c','broker.conf'])
        def up():
            with socket.socket() as s:return s.connect_ex(('127.0.0.1',18883))==0
        wait(up,3)
        if not hasattr(self,'sub'):
            self.sub=self.run(['mosquitto_sub','-h','127.0.0.1','-p','18883','--cafile','ca.pem','--cert','monitor.pem','--key','monitor.key','-t','lab/data','-q','1','-i','monitor','-c'],True)
            self.thread(self.listen)

    def listen(self):
        for line in self.sub.stdout:
            row=json.loads(line)
            row['delay_ms']=int(time.time()*1000)-row['ts_ms']
            self.latest[row['source']]=row
            if self.testing:self.rows.append(row)

    def rtu(self):
        while self.active:
            q=b''
            while len(q)<8:q+=os.read(self.master,8-len(q))
            if q[:6]!=bytes.fromhex('010400000004') or crc(q[:-2])!=q[-2:]:continue
            reply=b'\x01\x04\x08'+body(self.next('rtu'))
            os.write(self.master,reply+(b'\0\0' if self.bad_crc else crc(reply)))
            self.bad_crc=False

    def frames(self):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            while self.active:
                for k in ('can','lora'):
                    b=body(self.next(k))
                    if k=='can':b=struct.pack('=IB3x8s',0x321,8,b)
                    try:sock.sendto(b,('127.0.0.1',19501 if k=='can' else 19502))
                    except OSError:pass
                time.sleep(self.interval)

    def backlog(self):
        with sqlite3.connect(self.path/'queue.db') as con:
            return [f'bench-{r[0]}' for r in con.execute('SELECT id FROM queue')]

    def close(self):
        self.active=False
        for p in reversed(self.procs):
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=3)
                except sp.TimeoutExpired:p.kill();p.wait()
        if hasattr(self,'server'):self.server.shutdown();self.server.server_close()
        self.log.close()

def dashboard(lab):
    page=Path('simulator/dashboard.html').read_bytes()
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            api=self.path=='/api'
            result=json.dumps({'samples':lab.latest.copy(),'queue':len(lab.backlog())}).encode() if api else page
            self.send_response(200)
            self.send_header('Content-Type','application/json' if api else 'text/html')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(result)
    print('Dashboard http://127.0.0.1:8080  |  Ctrl+C to stop',flush=True)
    http.server.HTTPServer(('127.0.0.1',8080),Handler).serve_forever()

def test(lab):
    import statistics
    wait(lambda:len(lab.latest)==4)
    assert all(x['voltage_dV']==2300 for x in lab.latest.values())
    log=(lab.path/'log').read_text()
    for key in ['MBAP mismatch','Modbus exception 2','timeout','RTU CRC']:
        assert key in log,key
    print('Four input paths received. Fault recovery passed.')
    bad=sp.run(['mosquitto_pub','-h','127.0.0.1','-p','18883','--cafile','ca.pem','-q','1','-t','lab/data','-m','rejected'],cwd=lab.path,capture_output=True,timeout=5)
    assert bad.returncode!=0
    print("Broker rejected client without certificate")
    # Force the existing MQTT worker to reconnect without restarting the gateway.
    pid=lab.gw.pid
    lab.mq.terminate();lab.mq.wait()
    wait(lambda:len(lab.backlog())>=24)
    mark=time.monotonic()
    lab.broker()
    wait(lambda:len(lab.backlog())<5)
    assert lab.gw.poll() is None and pid==lab.gw.pid
    print("Automatic broker recovery to fewer than 5 pending rows, ms",round(1000*(time.monotonic()-mark)))
    lab.mq.terminate();lab.mq.wait()
    wait(lambda:len(lab.backlog())>=40)
    lab.gw.kill();lab.gw.wait()
    saved=set(lab.backlog())
    lab.gateway()
    wait(lambda:len(lab.backlog())>len(saved)+8)
    assert saved<=set(lab.backlog())
    # Stop publisher while the fresh broker re-establishes its subscriber.
    lab.gw.terminate();lab.gw.wait()
    saved=set(lab.backlog())
    lab.sub.terminate();lab.sub.wait()
    del lab.sub
    t=time.monotonic()
    lab.broker()
    time.sleep(.35)
    lab.gateway()
    wait(lambda:saved<={r['id'] for r in lab.rows})
    print('Restart and replay, committed IDs received',len(saved),'of',len(saved),'elapsed ms',round(1000*(time.monotonic()-t)))
    start=len(lab.rows)
    def cpu():
        fields=Path(f'/proc/{lab.gw.pid}/stat').read_text().split()
        return (int(fields[13])+int(fields[14]))/os.sysconf('SC_CLK_TCK')
    t=time.monotonic();used=cpu()
    time.sleep(4)
    pct=100*(cpu()-used)/(time.monotonic()-t)
    rss=next(l for l in Path(f'/proc/{lab.gw.pid}/status').read_text().splitlines() if l.startswith('VmRSS'))
    rows=lab.rows[start:]
    delays=sorted(r['delay_ms'] for r in rows)
    assert len(delays)>80
    print('Steady records',len(delays),'over 4 seconds, gateway receipt to subscriber p50/p95 ms',statistics.median(delays),delays[int(.95*len(delays))])
    print('CPU percent of one core',round(pct,2),rss)
    print('PASS')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        lab=Lab(d,'--test' in sys.argv)
        try:
            lab.start()
            test(lab) if lab.testing else dashboard(lab)
        except KeyboardInterrupt:pass
        except Exception:
            print((lab.path/'log').read_text()[-1600:])
            raise
        finally:lab.close()
