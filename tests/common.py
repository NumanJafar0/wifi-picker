"""Simulated routers for the tests. Nothing here touches the real Wi-Fi.

Run one test:   python tests/test_speed.py
Test other code: set WIFI_PICKER_DIR to the folder that holds its wifi_picker.py
"""
import os, sys, time, tempfile
sys.dont_write_bytecode = True
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("WIFI_PICKER_DIR") or os.path.dirname(HERE))
import wifi_picker as w
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([]); app.setStyle("Fusion")
def ap(n, rssi=-60, **k):
    d = dict(ssid="Net", raw_ssid=b"Net", bssid="AA:00:00:00:00:%02X" % n, rssi=rssi, band="5 GHz",
             channel=36 + 4*n, clients=n, busy=20, profile="Net"); d.update(k); return d
ID = lambda n: ap(n)["bssid"]
class FakeWifi:                      # never touches Windows
    def __init__(s): s.list, s.now, s.delay, s.scans, s.err, s.connects = [], None, 0, 0, None, []
    def read(s): return w.rank([dict(a) for a in s.list])
    def scan(s):
        s.scans += 1; time.sleep(s.delay)
        if s.err: raise s.err
        return s.read()
    def current(s): return s.now
    def connect(s, a): s.connects.append(a["bssid"]); time.sleep(s.delay); s.now = a["bssid"]; return s.now
class FakePing:
    def sample(s): return 5, 20
def ini(): return QSettings(os.path.join(tempfile.mkdtemp(), "t.ini"), QSettings.Format.IniFormat)
def spin(t=0.15):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(.005)
def make(n=4, now=1, settings=None):
    f = FakeWifi(); f.list = [ap(i, -50 - 3*i) for i in range(1, n+1)]; f.now = ID(now) if now else None
    return f, w.Window(f, FakePing(), settings or ini())
def pick(win, b):
    for r in range(win.table.rowCount()):
        if win.table.item(r, 0).data(Qt.ItemDataRole.UserRole)["bssid"] == b: win.table.selectRow(r)
