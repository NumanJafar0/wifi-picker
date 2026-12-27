"""Fix 3: Connect only ever uses the router the user selected."""
from common import *
def vanish(f, win, n):
    f.list = [a for a in f.list if a["bssid"] != ID(n)]
    for _ in range(2): win.background_scan(); spin()
    assert ID(n) not in win.aps
f, win = make(5); win.scan(); spin()
assert win.selected()["bssid"] == ID(2)                       # suggestion when the app opens, as before
pick(win, ID(4)); vanish(f, win, 4)
assert win.selected() is None and not win.table.selectionModel().selectedRows(), "another row was selected: %s" % win.selected()["bssid"]
assert not win.connect_button.isEnabled() and not win.rename_button.isEnabled()
win.connect_selected(); spin(); assert not f.connects
win.refresh(); win.scan(); spin(); assert win.selected() is None and not win.connect_button.isEnabled()   # stays cleared
pick(win, ID(5)); assert win.connect_button.isEnabled()
# the rows change places: still the same router
f.list = [dict(a, rssi=-40 if a["bssid"] == ID(5) else -80) for a in f.list]; win.background_scan(); spin()
assert win.table.selectionModel().selectedRows()[0].row() == 0 and win.selected()["bssid"] == ID(5)
win.connect_button.click(); spin(); assert f.connects == [ID(5)] and win.now == ID(5)
assert win.selected() is None and win.title.text() == "No router selected"     # it moved to the top box
# hidden by the search box
pick(win, ID(3)); win.search.setText(ID(2)); assert win.selected() is None and not win.connect_button.isEnabled()
print("selection OK")
