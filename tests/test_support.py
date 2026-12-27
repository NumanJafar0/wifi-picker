from common import *
from PySide6.QtWidgets import QPushButton
opened = []; w.QDesktopServices = type("D", (), {"openUrl": staticmethod(lambda u: opened.append(u.toString()))})
def dlg(win): return [d for d in win.findChildren(w.QDialog, "support") if d.isVisible()]
def launch(s, theme=None):
    s.sync(); s2 = QSettings(s.fileName(), QSettings.Format.IniFormat)   # like a restart
    if theme: s2.setValue("theme", theme)
    f, win = make(settings=s2); win.show(); win.scan(); spin(.3); return f, win, s2
def shut(win):
    for d in dlg(win): d.close()
    spin(); win.close(); [t.stop() for t in (win.watch, win.refresher, win.scanner)]
def btn(d, t): return next(b for b in d.findChildren(QPushButton) if b.text() == t)
s = ini()
_, win, s = launch(s); assert not dlg(win); shut(win)                 # very first launch
_, win, s = launch(s); d, = dlg(win)                                   # second launch
assert [b.text() for b in d.findChildren(QPushButton)] == ["Star on GitHub", "View LinkedIn", "Close"]
btn(d, "Star on GitHub").click(); btn(d, "View LinkedIn").click(); spin()
assert opened == [w.GITHUB_REPO, w.LINKEDIN_POST] and dlg(win)

n = win.wifi.scans; win.background_scan(); spin(); assert win.wifi.scans == n+1 and not win.scanning  # non-blocking
btn(d, "Close").click(); spin(); assert not dlg(win)
win.scan(); spin(); assert not dlg(win); shut(win)                     # later scans do not show it
_, win, s = launch(s); assert not dlg(win); shut(win)                 # same day
s.setValue("support_shown", "2020-01-01")
_, win, s = launch(s, "dark"); d, = dlg(win); c = d.findChild(w.QCheckBox)
c.click(); spin(); shut(win)
s.setValue("support_shown", "2020-01-01")
_, win, s = launch(s); assert not dlg(win)                            # never again
btn(win, "Support").click(); spin(); d, = dlg(win); assert d.findChild(w.QCheckBox).isChecked()
shut(win)
# a dialog is already open: no second popup on top, and today is not used up
s = ini(); s.setValue("launched", True); f, win = make(settings=s); win.show(); win.about(); win.scan(); spin(.3)
assert not dlg(win) and not s.contains("support_shown")
print("support OK")
