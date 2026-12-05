import faulthandler
import runpy
import threading
import urllib.request
import time
import os
import sys

sys.path.insert(0, os.getcwd())

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)

def stop_diagnostics_when_ready():
    while True:
        try:
            urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=2).close()
            faulthandler.cancel_dump_traceback_later()
            return
        except Exception:
            time.sleep(2)

threading.Thread(target=stop_diagnostics_when_ready, daemon=True).start()
runpy.run_path("main.py", run_name="__main__")
