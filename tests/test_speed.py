"""Fix 2: a speed only counts if we stay on the same router for the whole test."""
from common import *
from PySide6.QtCore import QTimer
TEXT = "Windows switched routers during the test, so the result was not saved."
def slow(mb): time.sleep(2.4); return 30.0
w.patient_speed_test = slow
def run(*moves, before=None):
    f, win = make(); win.scan(); spin()
    if before: f.now = before
    for t, b in moves: QTimer.singleShot(t, lambda b=b: setattr(f, "now", b))
    win.test_current(); spin(2.9); assert not win.busy
    return win
win = run(); assert win.speeds == {ID(1): 30.0} and "30.0 Mbps" in win.status.text()       # normal
win = run((1200, ID(2))); assert not win.speeds and win.status.text() == TEXT, (win.speeds, win.status.text())
assert win.now == ID(2) and ID(1) in win.aps
win = run((300, ID(2)), (1700, ID(1))); assert not win.speeds and win.status.text() == TEXT   # there and back again
win = run((1200, None)); assert not win.speeds                                               # dropped
win = run(before=ID(3)); assert not win.speeds and win.status.text() == TEXT                  # moved just before
def broken(mb): f.now = ID(2); raise w.WifiError("no internet")
f, win = make(); win.scan(); spin(); w.patient_speed_test = broken; win.test_current(); spin(.4); assert win.status.text() == TEXT
def offline(mb): raise w.WifiError("no internet")
f, win = make(); win.scan(); spin(); w.patient_speed_test = offline; win.test_current(); spin(.4); assert win.status.text() == "no internet"
print("speed OK")
