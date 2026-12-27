from urllib.request import urlopen
import sys,json,time
sys.path.insert(0,'simulator')
from lab import Lab,dashboard,tempfile,wait
with tempfile.TemporaryDirectory() as d:
    lab=Lab(d,False)
    try:
        lab.start()
        lab.thread(lambda:dashboard(lab))
        wait(lambda:len(lab.latest)==4)
        assert b'Gateway telemetry' in urlopen('http://127.0.0.1:8080/').read()
        print(json.load(urlopen('http://127.0.0.1:8080/api')))
    finally:lab.close()
