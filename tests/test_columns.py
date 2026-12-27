from common import *
f, win = make(25); win.scan(); spin(); win.show(); spin()
h = win.table.horizontalScrollBar()
print("screen", app.primaryScreen().availableGeometry(), "min", win.minimumWidth())
win.setMinimumWidth(1280)
for width in (1280, 1300, 1366, 1080, 1024):
    if width < 1280: win.setMinimumWidth(width)
    win.resize(width, 720); spin()
    print(width, "got", win.width(), "viewport", win.table.viewport().width(), "columns", win.table.horizontalHeader().length(), "scroll max", h.maximum())
    if width >= 1280: assert h.maximum() == 0
    else: assert h.maximum() > 0
h.setValue(h.maximum()); v = h.value()
pick(win, ID(3)); h.setValue(v); win.draw(); win.background_scan(); spin(); assert h.value() == v
print("columns OK")
