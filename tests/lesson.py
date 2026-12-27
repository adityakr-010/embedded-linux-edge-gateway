import socket,struct,subprocess,tempfile,time,sqlite3
from pathlib import Path
root=Path.cwd()
server=subprocess.Popen(['build/meter'],stdout=subprocess.PIPE,text=True)
try:
    assert '1502' in server.stdout.readline()
    with socket.create_connection(('127.0.0.1',1502),2) as s:
        for fn,offset,count,expected in [(3,0,4,'0308000108fc03e800e6'),(4,1,1,'040208fc'),(3,4,1,'8302'),(3,0,0,'8303'),(6,0,1,'8601')]:
            s.sendall(struct.pack('>HHHBBHH',1,0,6,1,fn,offset,count))
            header=s.recv(7,socket.MSG_WAITALL)
            assert header==struct.pack('>HHHB',1,0,1+len(bytes.fromhex(expected)),1)
            assert s.recv(len(bytes.fromhex(expected)),socket.MSG_WAITALL).hex()==expected
    with tempfile.TemporaryDirectory() as path:
        p=subprocess.Popen([root/'build/gateway',root/'simulator/lesson.conf'],cwd=path)
        try:
            time.sleep(1.4)
            with sqlite3.connect(path+'/lesson.db') as db:
                assert db.execute("SELECT count(*) FROM queue").fetchone()[0]>=2
        finally:p.terminate();p.wait(3)
finally:server.terminate();server.wait()
print('C++ client and meter passed, including FC03, FC04 and three exception cases')
