from common import *
f, win = make(); win.scan(); spin()
assert len(win.aps) == 4 and not win.busy
win.names[ID(3)] = "Stairs"; win.speeds[ID(3)] = 42.0
pick(win, ID(4)); assert win.selected()["bssid"] == ID(4)
full = f.list
# partial refreshes never remove
f.list = full[:1]
for _ in range(5): win.refresh()
assert len(win.aps) == 4 and not win.missed
# silent: buttons, status, responsiveness, selection
f.list = [a for a in full if a["bssid"] != ID(3)]; f.delay = .3; msg = win.status.text()
t = time.time(); win.background_scan(); assert time.time() - t < .1
assert win.scan_button.isEnabled() and win.connect_button.isEnabled() and win.test_all.isEnabled() and not win.busy
win.background_scan(); spin(.5); assert f.scans == 2   # no overlap
assert ID(3) in win.aps and win.status.text() == msg and win.selected()["bssid"] == ID(4)
# seen again resets count
f.delay = 0; f.list = full; win.background_scan(); spin(); assert not win.missed
f.list = [a for a in full if a["bssid"] != ID(3)]
win.background_scan(); spin(); assert ID(3) in win.aps
win.refresh(); assert ID(3) in win.aps
win.background_scan(); spin(); assert ID(3) not in win.aps and win.selected()["bssid"] == ID(4)
assert win.names[ID(3)] == "Stairs" and win.speeds[ID(3)] == 42.0
# connected never removed
f.list = full[1:]
for _ in range(4): win.background_scan(); spin()
assert ID(1) in win.aps
# manual scan follows the same rule
f.list = full; win.scan(); spin(); f.list = full[:3]
win.scan(); spin(); assert ID(4) in win.aps
win.scan(); spin(); assert ID(4) not in win.aps
# skipped while busy; discarded if a job began meanwhile
n = f.scans; win.busy = True; win.background_scan(); assert f.scans == n; win.busy = False
f.list = full; win.scan(); spin(); f.delay = .2; f.list = full[:1]; win.background_scan()
win.connect_to(win.aps[ID(2)]); spin(.6); assert not win.missed and len(win.aps) == 4 and not win.scanning
# errors are silent, and later scans still run
f.delay = 0; msg = win.status.text(); f.err = w.WifiError("x"); win.background_scan(); spin()
assert win.status.text() == msg and not win.scanning and not win.missed; f.err = None
# Go back button hides if its router disappears
f.list = full; win.scan(); spin(); win.show(); f.now = ID(1); win.check(); assert win.back.isVisible() and win.moved_from == ID(2)
f.list = [a for a in full if a["bssid"] != ID(2)]
for _ in range(2): win.background_scan(); spin()
assert ID(2) not in win.aps and not win.back.isVisible()
# speed test of a list containing a removed router
w.patient_speed_test = lambda mb: 30.0
win.run_tests([full[1]]); spin(.3); assert f.now == ID(2) and "Fastest" in win.status.text(), win.status.text()
assert win.scanner.interval() == 60000 and win.scanner.isActive()
print("scans OK")
