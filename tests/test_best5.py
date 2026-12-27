"""Fix 2: Test best 5 only names a properly measured winner, and says where we really are."""
from common import *
speed = {ID(1): 10.0, ID(2): 20.0, ID(3): 31.2, ID(4): 5.0}
def run(drops=(), refuse=()):
    """drops: routers that lose us to router 4 during their test. refuse: routers that fail the final connect."""
    f, win = make(); win.scan(); spin(); tested = []
    def test(mb):
        b = f.now; tested.append(b)
        if b in drops: f.now = ID(4)
        time.sleep(.05); return speed[b]
    def connect(a):
        f.now = ID(4) if a["bssid"] in refuse and a["bssid"] in tested else a["bssid"]; return f.now
    w.patient_speed_test, f.connect = test, connect
    win.run_tests([win.aps[ID(n)] for n in (1, 2, 3)]); spin(.6); assert not win.busy
    return win, win.status.text()
win, text = run(); assert win.now == ID(3) and text == "Fastest: Net (%s) at 31.2 Mbps. Tested 3 of 3 routers." % ID(3), text
win, text = run(drops=[ID(3)])          # what happened in the first video recording
assert ID(3) not in win.speeds and "Fastest: Net (%s) at 20.0 Mbps. Tested 2 of 3" % ID(2) in text and "during 1 of the tests" in text, text
assert win.now == ID(2)
win, text = run(refuse=[ID(3)])         # measured, but we could not go back to it
assert win.now == ID(4) and "But you are on Net (%s)." % ID(4) in text, text
win, text = run(drops=[ID(1), ID(2), ID(3)]); assert not win.speeds and "Fastest" not in text and "No router could be measured" in text, text
print("best5 OK")
