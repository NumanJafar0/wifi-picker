"""Fix 1: an incomplete answer from Windows must never hide saved routers."""
from common import *
import ctypes as C
XML = ('<?xml version="1.0"?><WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1"><name>%s</name>'
       '<SSIDConfig><SSID><hex>%s</hex><name>%s</name></SSID></SSIDConfig></WLANProfile>')
U = C.c_uint32
AvailableNetwork = w.struct("AvailableNetwork", profile=w.WName, ssid=w.Ssid, rest=U * 20)
assert C.sizeof(AvailableNetwork) == 628
class API:
    """A pretend wlanapi.dll. The profile 'Home 2' has the real network name 'Hall 5G'."""
    def __init__(s):
        s.keep, s.profiles, s.visible, s.fail = [], {"Hall": "Hall", "Home 2": "Hall 5G"}, ["Hall", "Hall 5G"], set()
        for n in ("WlanScan", "WlanOpenHandle", "WlanConnect"): setattr(s, n, lambda *a: 0)
        s.WlanQueryInterface = lambda *a: 1      # not connected
        s.WlanFreeMemory = lambda *a: None
        s.WlanEnumInterfaces = lambda h, r, out: s.items(out, w.Interface, [w.Interface()])
        s.WlanGetProfileList = lambda h, g, r, out: 1 if "list" in s.fail else s.items(out, w.Profile, [w.Profile(s.wide(n)) for n in s.profiles])
        s.WlanGetAvailableNetworkList = lambda h, g, f, r, out: s.items(out, AvailableNetwork, [AvailableNetwork(s.wide(p), s.ssid(n)) for p, n in s.profiles.items() if n in s.visible])
        def bss(h, g, a, b, c, r, out):
            return s.items(out, w.BssEntry, [w.BssEntry(ssid=s.ssid(n), bssid=w.Mac(2, 0, 0, 0, 0, i), rssi=-50, freq_khz=5180000) for i, n in enumerate(["Hall", "Hall 5G", "Cafe"])])
        s.WlanGetNetworkBssList = bss
        def get(h, g, name, r, out, f, a):
            if name in s.fail: return 1
            b = C.create_unicode_buffer(XML % (name, s.profiles[name].encode().hex().upper(), s.profiles[name])); s.keep.append(b); out._obj.value = C.addressof(b); return 0
        s.WlanGetProfile = get
    def wide(s, t): return w.WName(*t.encode("utf-16-le")[::2])
    def ssid(s, t): b = t.encode(); return w.Ssid(len(b), (w.U8 * 32)(*b))
    def items(s, out, kind, rows):
        b = C.create_string_buffer(8 + len(rows) * C.sizeof(kind)); U.from_buffer(b).value = len(rows)
        if kind is w.BssEntry: U.from_buffer(b, 4).value = len(rows)
        for i, r in enumerate(rows): C.memmove(C.addressof(b) + 8 + i * C.sizeof(kind), C.byref(r), C.sizeof(kind))
        s.keep.append(b); out._obj.value = C.addressof(b); return 0
api, real = API(), C.WinDLL
C.WinDLL = lambda n: api
wifi = w.Wifi(); C.WinDLL = real
saved = lambda: {a["ssid"]: a["profile"] for a in wifi.read()}
full = {"Hall": "Hall", "Hall 5G": "Home 2", "Cafe": None}
assert saved() == full, saved()                      # real SSID used, although the profile has another name
api.visible = ["Hall"]
assert saved() == full, "a network left out during a scan hid its routers: %s" % saved()
# the profile list itself fails, or is incomplete once
api.fail = {"list"}; assert saved() == full
api.fail = set(); gone = api.profiles.pop("Home 2"); assert saved() == full; assert saved() == full
api.profiles["Home 2"] = gone; assert saved() == full and not wifi.absent
# a new profile that can't be read at first is picked up later
api.profiles["Coffee"] = "Cafe"; api.fail = {"Coffee"}; assert saved() == full
api.fail = set(); assert saved()["Cafe"] == "Coffee"
# a network that is really forgotten goes away: missing twice, 10 seconds apart
del api.profiles["Coffee"]; assert saved()["Cafe"] == "Coffee"
wifi.absent["Coffee"] -= 11; assert saved() == full
# in the window: the 15-second refresh keeps every router
win = w.Window(wifi, FakePing(), ini()); win.scan(); 
wifi.scan = wifi.read; spin(4.4); n = len(win.others()); api.visible = []; api.fail = {"list"}; win.refresh(); assert n == 2 == len(win.others())
print("saved OK")
