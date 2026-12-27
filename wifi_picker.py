"""Wi-Fi Picker for Windows 10/11.

Lists every router in range that belongs to a saved Wi-Fi network, ranks them by
signal and traffic, and connects to the exact one you choose.

Install once:  pip install pyside6
Run:           python wifi_picker.py

Created by Numan Jafar
https://www.linkedin.com/in/numan-jafar/
https://github.com/NumanJafar0
"""
import ctypes as C
import datetime
import json
import os
import socket
import statistics
import struct as binary
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import deque

from PySide6.QtCore import QObject, QPointF, QRect, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QStyle, QStyledItemDelegate,
    QStyleOptionButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

# Links in the support popup
GITHUB_REPO = "https://github.com/NumanJafar0/wifi-picker"
LINKEDIN_POST = "https://www.linkedin.com/in/numan-jafar/"

# ---------------------------------------------------------------- Windows types
# Fixed-width types matching wlanapi.h
U8, U16, U32, I32, U64 = C.c_uint8, C.c_uint16, C.c_uint32, C.c_int32, C.c_uint64
WName = U16 * 256
Mac = U8 * 6


def struct(_title, **fields):
    return type(_title, (C.Structure,), {"_fields_": list(fields.items())})


GUID = struct("GUID", data=U8 * 16)
Ssid = struct("Ssid", length=U32, raw=U8 * 32)
Interface = struct("Interface", guid=GUID, name=WName, state=U32)
BssEntry = struct(
    "BssEntry", ssid=Ssid, phy_id=U32, bssid=Mac, bss_type=U32, phy_type=U32,
    rssi=I32, quality=U32, in_reg=U8, beacon=U16, ts=U64, host_ts=U64,
    capability=U16, freq_khz=U32, rate_len=U32, rates=U16 * 126,
    ie_offset=U32, ie_size=U32)
Profile = struct("Profile", name=WName, flags=U32)
Connection = struct(
    "Connection", state=U32, mode=U32, profile=WName, ssid=Ssid, bss_type=U32,
    bssid=Mac, phy_type=U32, phy_index=U32, quality=U32, rx=U32, tx=U32,
    security=U32 * 4)
BssidList = struct(
    "BssidList", type=U8, revision=U8, size=U16, count=U32, total=U32, mac=Mac)
ConnectParams = struct(
    "ConnectParams", mode=U32, profile=C.c_wchar_p, ssid=C.POINTER(Ssid),
    bssids=C.POINTER(BssidList), bss_type=U32, flags=U32)

ACCESS_DENIED = 5
CONNECTED = 1


class WifiError(Exception):
    pass


class RouterChanged(WifiError):
    def __init__(self):
        super().__init__("Windows switched routers during the test, "
                         "so the result was not saved.")


# ------------------------------------------------------------ pure helper logic
def wide(arr):
    return bytes(arr).decode("utf-16-le", "replace").split("\0")[0]


def ssid_text(s):
    return bytes(s.raw[:min(s.length, 32)]).decode("utf-8", "replace").strip("\0")


def profile_ssids(xml):
    """The real network names (as bytes) in a saved profile, which may have another name."""
    found = []
    for ssid in ET.fromstring(xml).iterfind(".//{*}SSIDConfig/{*}SSID"):
        code, name = ssid.findtext("{*}hex"), ssid.findtext("{*}name")
        if code or name:
            found.append(bytes.fromhex(code) if code else name.encode("utf-8"))
    return found


def mac_text(mac):
    return ":".join("%02X" % b for b in mac)


def channel_of(mhz):
    """Return (band, channel) for a centre frequency in MHz."""
    if mhz == 2484:
        return "2.4 GHz", 14
    if 2400 < mhz < 2500:
        return "2.4 GHz", (mhz - 2407) // 5
    if mhz == 5935:
        return "6 GHz", 2
    if mhz >= 5950:
        return "6 GHz", (mhz - 5950) // 5
    return "5 GHz", (mhz - 5000) // 5


def bss_load(ies):
    """Read (clients, busy %) from the BSS Load element, if the router sends it."""
    i = 0
    while i + 2 <= len(ies):
        eid, size = ies[i], ies[i + 1]
        body = ies[i + 2:i + 2 + size]
        if eid == 11 and len(body) >= 3:
            return body[0] | body[1] << 8, round(body[2] * 100 / 255)
        i += 2 + size
    return None, None


def pick_adapter(adapters):
    """The connected Wi-Fi adapter, or the first one if none is connected."""
    return next((a for a in adapters if a.state == CONNECTED), adapters[0])


def rank(aps):
    """Fill in 'neighbours' and 'score' (0-100), then sort best first."""
    for ap in aps:
        reach = 4 if ap["band"] == "2.4 GHz" else 0  # 2.4 GHz channels overlap
        ap["neighbours"] = sum(
            1 for o in aps if o is not ap and o["band"] == ap["band"]
            and abs(o["channel"] - ap["channel"]) <= reach and o["rssi"] >= -85)
        signal = max(0.0, min(1.0, (ap["rssi"] + 90) / 35))  # -55 dBm or better = 1
        if ap["busy"] is not None:
            free = 1 - ap["busy"] / 100
        else:
            free = 1 / (1 + 0.15 * ap["neighbours"])
        band = 0.6 if ap["band"] == "2.4 GHz" else 1.0
        ap["score"] = round(100 * signal * free * band)
    return sorted(aps, key=lambda a: (-a["score"], -a["rssi"]))


# ------------------------------------------------------------- Windows Wi-Fi API
class Wifi:
    def __init__(self):
        self.api = C.WinDLL("wlanapi")
        P, H = C.c_void_p, C.c_void_p
        signatures = {
            "WlanOpenHandle": [U32, P, P, P],
            "WlanEnumInterfaces": [H, P, P],
            "WlanScan": [H, P, P, P, P],
            "WlanGetNetworkBssList": [H, P, P, U32, U32, P, P],
            "WlanGetProfileList": [H, P, P, P],
            "WlanGetProfile": [H, P, C.c_wchar_p, P, P, P, P],
            "WlanQueryInterface": [H, P, U32, P, P, P, P],
            "WlanConnect": [H, P, P, P],
        }
        for name, args in signatures.items():
            fn = getattr(self.api, name)
            fn.argtypes, fn.restype = args, U32
        self.api.WlanFreeMemory.argtypes = [P]
        self.api.WlanFreeMemory.restype = None

        self.saved = {}  # profile name -> its SSIDs
        self.absent = {}  # profile name -> when it first went missing
        self.lock = threading.Lock()
        self.handle = C.c_void_p()
        version = U32()
        self.check(self.api.WlanOpenHandle(
            2, None, C.byref(version), C.byref(self.handle)))
        ptr = C.c_void_p()
        self.check(self.api.WlanEnumInterfaces(self.handle, None, C.byref(ptr)))
        try:
            adapters = [
                Interface.from_address(ptr.value + 8 + i * C.sizeof(Interface))
                for i in range(U32.from_address(ptr.value).value)]
            if not adapters:
                raise WifiError("No Wi-Fi adapter found.")
            self.guid = GUID.from_buffer_copy(pick_adapter(adapters).guid)
        finally:
            self.api.WlanFreeMemory(ptr)

    @staticmethod
    def check(code):
        if code == ACCESS_DENIED:
            raise WifiError(
                "Windows blocked Wi-Fi scanning. Open Settings > Privacy & security "
                "> Location, then turn on Location services and 'Let desktop apps "
                "access your location'.")
        if code:
            raise WifiError("Windows error %d: %s" % (code, C.FormatError(code)))

    def scan(self):
        """Ask for a fresh scan, wait for it, and return ranked access points."""
        self.check(self.api.WlanScan(self.handle, C.byref(self.guid), None, None, None))
        time.sleep(4)  # Windows allows drivers up to 4 seconds
        return self.read()

    def read(self):
        """Return the ranked access points Windows already knows about."""
        profiles = self.profiles()
        ptr = C.c_void_p()
        self.check(self.api.WlanGetNetworkBssList(
            self.handle, C.byref(self.guid), None, 3, 0, None, C.byref(ptr)))
        aps = []
        try:
            count = U32.from_address(ptr.value + 4).value
            for i in range(count):
                addr = ptr.value + 8 + i * C.sizeof(BssEntry)
                e = BssEntry.from_address(addr)
                band, channel = channel_of(e.freq_khz // 1000)
                clients, busy = bss_load(C.string_at(addr + e.ie_offset, e.ie_size))
                raw = bytes(e.ssid.raw[:min(e.ssid.length, 32)])
                aps.append(dict(
                    ssid=ssid_text(e.ssid), raw_ssid=raw, bssid=mac_text(e.bssid),
                    rssi=e.rssi, band=band, channel=channel, clients=clients,
                    busy=busy, profile=profiles.get(raw)))
        finally:
            self.api.WlanFreeMemory(ptr)
        return rank(aps)

    def profiles(self):
        """Map the SSID of every saved network to its Windows profile name.

        A single failed or incomplete answer never forgets a network: it has to be
        missing twice, at least 10 seconds apart.
        """
        with self.lock:
            try:
                names = self.profile_names()
            except WifiError:
                if not self.saved:
                    raise
                names = list(self.saved)
            for name in names:
                self.absent.pop(name, None)
                if name not in self.saved:
                    try:
                        self.saved[name] = profile_ssids(self.profile_xml(name))
                    except (WifiError, ET.ParseError, ValueError):
                        pass  # try again at the next read
            for name in set(self.saved) - set(names):
                if time.time() - self.absent.setdefault(name, time.time()) >= 10:
                    del self.saved[name], self.absent[name]
            found = {}
            for name in names + [n for n in self.saved if n not in names]:
                for ssid in self.saved.get(name, ()):
                    found.setdefault(ssid, name)
            return found

    def profile_names(self):
        ptr = C.c_void_p()
        self.check(self.api.WlanGetProfileList(
            self.handle, C.byref(self.guid), None, C.byref(ptr)))
        try:
            return [wide(Profile.from_address(ptr.value + 8 + i * C.sizeof(Profile)).name)
                    for i in range(U32.from_address(ptr.value).value)]
        finally:
            self.api.WlanFreeMemory(ptr)

    def profile_xml(self, name):
        """The profile's settings. Windows leaves the password encrypted."""
        ptr = C.c_void_p()
        self.check(self.api.WlanGetProfile(
            self.handle, C.byref(self.guid), name, None, C.byref(ptr), None, None))
        try:
            return C.wstring_at(ptr.value)
        finally:
            self.api.WlanFreeMemory(ptr)

    def current(self):
        """BSSID of the access point in use, or None."""
        size, ptr = U32(), C.c_void_p()
        code = self.api.WlanQueryInterface(
            self.handle, C.byref(self.guid), 7, None, C.byref(size), C.byref(ptr), None)
        if code:
            return None
        try:
            c = Connection.from_address(ptr.value)
            return mac_text(c.bssid) if c.state == CONNECTED else None
        finally:
            self.api.WlanFreeMemory(ptr)

    def connect(self, ap):
        """Connect to this exact access point. Returns the BSSID we ended up on."""
        raw = ap["raw_ssid"]
        ssid = Ssid(len(raw), (U8 * 32)(*raw))
        mac = Mac(*bytes.fromhex(ap["bssid"].replace(":", "")))
        wanted = BssidList(0x80, 1, C.sizeof(BssidList), 1, 1, mac)
        params = ConnectParams(
            0, ap["profile"], C.pointer(ssid), C.pointer(wanted), 1, 0)
        self.check(self.api.WlanConnect(
            self.handle, C.byref(self.guid), C.byref(params), None))
        now = None
        for _ in range(15):
            time.sleep(1)
            now = self.current()
            if now == ap["bssid"]:
                break
        return now


def speed_test(megabytes=25, seconds=8):
    """Download from Cloudflare for a few seconds and return Mbit/s."""
    req = urllib.request.Request(
        "https://speed.cloudflare.com/__down?bytes=%d" % (megabytes * 1000000),
        headers={"User-Agent": "Mozilla/5.0"})
    total, start = 0, time.time()
    with urllib.request.urlopen(req, timeout=10) as r:
        while time.time() - start < seconds:
            chunk = r.read(65536)
            if not chunk:
                break
            total += len(chunk)
    return total * 8 / 1e6 / max(time.time() - start, 0.001)


def patient_speed_test(megabytes):
    """Speed test that waits for the new connection to get an IP address."""
    for attempt in range(4):
        try:
            return speed_test(megabytes)
        except OSError:
            if attempt == 3:
                raise WifiError("Connected, but the internet did not respond. "
                                "The network may need you to sign in from a browser.")
            time.sleep(2)


def watched_speed_test(wifi, bssid, megabytes):
    """Speed test that only counts if we stay on this router from start to finish."""
    moved, done = threading.Event(), threading.Event()

    def look():
        if wifi.current() != bssid:
            moved.set()

    def watch():
        while not done.wait(1):
            look()

    look()
    if moved.is_set():
        raise RouterChanged()
    threading.Thread(target=watch, daemon=True).start()
    try:
        speed = patient_speed_test(megabytes)
    except Exception:
        look()
        if moved.is_set():
            raise RouterChanged() from None
        raise
    finally:
        done.set()
    look()
    if moved.is_set():
        raise RouterChanged()
    return speed


class Pinger:
    """Pings through the Windows ICMP API, so the display language doesn't matter."""
    INTERNET = "1.1.1.1"

    def __init__(self):
        self.ip = C.WinDLL("iphlpapi")
        self.ip.IcmpCreateFile.restype = C.c_void_p
        self.ip.IcmpSendEcho.argtypes = [
            C.c_void_p, U32, C.c_char_p, U16, C.c_void_p, C.c_void_p, U32, U32]
        self.ip.IcmpSendEcho.restype = U32
        self.ip.GetBestRoute.argtypes = [U32, U32, C.c_void_p]
        self.ip.GetBestRoute.restype = U32
        self.handle = self.ip.IcmpCreateFile()

    def ping(self, address):
        """Round trip in ms, or None if there was no reply within a second."""
        reply = C.create_string_buffer(256)
        n = self.ip.IcmpSendEcho(
            self.handle, address, b"wifi-picker", 11, None, reply, 256, 1000)
        _, status, ms = binary.unpack_from("<III", reply.raw)
        return ms if n and status == 0 else None

    def sample(self):
        """Return (gateway ms, internet ms)."""
        target = binary.unpack("<I", socket.inet_aton(self.INTERNET))[0]
        route = (U32 * 14)()
        if self.ip.GetBestRoute(target, 0, route):
            return None, None
        return self.ping(route[3]), self.ping(target)


def diagnose(samples):
    """Explain where the delay is, from recent (gateway, internet) pings."""
    if len(samples) < 5:
        return "Checking the connection..."
    near = [a for a, _ in samples if a is not None]
    far = [b for _, b in samples if b is not None]
    if not near and not far:
        return "No ping replies. You may be offline, or the network blocks ping."
    if near and (statistics.median(near) > 30 or len(near) < 0.85 * len(samples)):
        return "The Wi-Fi link is slow or dropping packets. Another router may be better."
    if near and far and statistics.median(far) - statistics.median(near) > 100:
        return ("The Wi-Fi link is fine, but the internet line is slow. "
                "Switching routers may not help.")
    return "Response times look normal."


# ----------------------------------------------------------------------- window
VERSION = "1.0.1"
AUTHOR = "Numan Jafar"
LINKEDIN = "https://www.linkedin.com/in/numan-jafar/"
GITHUB = "https://github.com/NumanJafar0"

THEMES = {
    "light": dict(bg="#ffffff", bar="#eef1f5", pan="#ffffff", ink="#17202c", mut="#566273",
                  line="#e3e7ed", line2="#c6cdd7", sel="#e4edfb", acc="#1d5bbf", on="#ffffff",
                  good="#1b8a50", fair="#c98500", poor="#cc3b33", trk="#dde2ea",
                  card="#e8f5ee", edge="#1b8a50"),
    "dark": dict(bg="#171c24", bar="#10141a", pan="#212833", ink="#e8ecf2", mut="#9ca8b8",
                 line="#2a323e", line2="#3e4857", sel="#223553", acc="#6ea5f5", on="#0b1a30",
                 good="#45b87a", fair="#e0a52e", poor="#ee6f66", trk="#36414f",
                 card="#18332a", edge="#45b87a"),
}
STYLE = """
* { font-size: 14px; color: @ink; }
QMainWindow, QMessageBox, QInputDialog, #support, #mid, #inspector { background: @bg; }
#side { background: @bar; }
#inspector { border: 0; border-left: 1px solid @line; }
QLabel { background: transparent; }
.mut { color: @mut; }
#title { font-size: 19px; font-weight: 600; }
#cardname { font-size: 20px; font-weight: 600; }
#badge { background: @edge; color: @on; border-radius: 4px; padding: 3px 10px; font-weight: 600; }
#card { background: @card; border: 1px solid @edge; border-radius: 6px; }
#value { font-size: 16px; font-weight: 600; }
QPushButton { background: @pan; border: 1px solid @line2; border-radius: 5px; padding: 7px 14px; }
QPushButton:hover, QPushButton:focus { border-color: @acc; }
QPushButton:disabled { color: @mut; }
QPushButton#primary { background: @acc; border-color: @acc; color: @on; font-weight: 600; }
QPushButton#primary:disabled { background: @trk; border-color: @trk; color: @mut; }
QLineEdit { background: @pan; border: 1px solid @line2; border-radius: 5px; padding: 7px 10px; }
QLineEdit:focus { border-color: @acc; }
#support QPushButton { padding: 0; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 15px; height: 15px; background: @pan;
    border: 1px solid @mut; border-radius: 4px; }
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color: @acc; }
QCheckBox::indicator:checked { background: @acc; border-color: @acc; }
QListWidget { background: transparent; border: 0; outline: 0; }
QListWidget::item { padding: 8px 10px; border-radius: 5px; color: @ink; }
QListWidget::item:selected { background: @sel; color: @ink; }
QTableWidget { background: @bg; border: 0; outline: 0; }
QHeaderView { background: @bg; }
QHeaderView::section { background: @bg; color: @mut; border: 0;
    border-bottom: 1px solid @line2; padding: 8px 10px; font-size: 13px; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: @line2; border-radius: 5px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; }
QScrollBar::handle:horizontal { background: @line2; border-radius: 5px; min-width: 30px; }
QAbstractScrollArea::corner { background: transparent; border: 0; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
"""
# key, heading, width, right-aligned
COLUMNS = [("name", "Router", 0, False), ("bssid", "BSSID", 152, False),
           ("score", "Quality", 84, False), ("rssi", "Signal", 86, False),
           ("busy", "Busy", 116, False), ("clients", "Devices", 76, True),
           ("speed", "Speed", 98, True)]


def quality(ap):
    return (("good", "Good") if ap["score"] >= 55 else
            ("fair", "Fair") if ap["score"] >= 30 else ("poor", "Poor"))


def percent(value):
    return "Unknown" if value is None else "%d%%" % value


def mbps(value):
    return "Not tested" if value is None else "%.1f Mbps" % value


def resource(name):
    """Path of a bundled file, both as a script and inside the .exe."""
    return os.path.join(
        getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


class Table(QTableWidget):
    """Router column fills the spare width, and scrolls sideways if there is none."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        others = sum(c[2] for c in COLUMNS)
        self.setColumnWidth(0, max(150, self.viewport().width() - others))


class CheckBox(QCheckBox):
    """A checkbox whose tick follows the theme."""

    def __init__(self, text, tick):
        super().__init__(text)
        self.tick = QColor(tick)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            box = self.style().subElementRect(
                QStyle.SubElement.SE_CheckBoxIndicator, option, self)
            x, y = box.x() + box.width() / 2, box.y() + box.height() / 2
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(self.tick, 2))
            p.drawPolyline([QPointF(x - 4, y), QPointF(x - 1, y + 3), QPointF(x + 4, y - 3)])
            p.end()


class Row(QStyledItemDelegate):
    """Draws the table cells."""

    def __init__(self, window):
        super().__init__(window)
        self.w = window

    def paint(self, p, option, index):
        ap = index.data(Qt.ItemDataRole.UserRole)
        c = {k: QColor(v) for k, v in THEMES[self.w.theme].items()}
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & QStyle.StateFlag.State_Selected:
            p.fillRect(r, c["sel"])
        p.fillRect(QRect(r.left(), r.bottom(), r.width(), 1), c["line"])
        key, _, _, right = COLUMNS[index.column()]
        box = r.adjusted(10, 0, -10, 0)
        middle = Qt.AlignmentFlag.AlignVCenter
        side = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft

        def text(rect, value, colour="ink", bold=False, small=False):
            font = QFont(option.font)
            font.setPixelSize(12 if small else 14)
            font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
            p.setFont(font)
            p.setPen(c[colour])
            value = p.fontMetrics().elidedText(
                str(value), Qt.TextElideMode.ElideRight, rect.width())
            p.drawText(rect, side | middle, value)

        if key == "name":
            text(box.adjusted(0, 8, 0, -box.height() // 2), self.w.name(ap), bold=True)
            text(box.adjusted(0, box.height() // 2, 0, -8), self.w.where(ap), "mut", small=True)
        elif key == "bssid":
            text(box, ap["bssid"])
        elif key == "score":
            colour, label = quality(ap)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c[colour])
            p.drawEllipse(box.left(), box.center().y() - 4, 9, 9)
            text(box.adjusted(17, 0, 0, 0), label)
        elif key == "rssi":
            text(box, "%d dBm" % ap["rssi"])
        elif key == "busy":
            if ap["busy"] is None:
                text(box, "Unknown", "mut")
            else:
                y = box.center().y() - 2
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c["trk"])
                p.drawRoundedRect(box.left(), y, 50, 6, 3, 3)
                p.setBrush(c["mut"])
                p.drawRoundedRect(box.left(), y, max(6, ap["busy"] // 2), 6, 3, 3)
                text(box.adjusted(58, 0, 0, 0), percent(ap["busy"]))
        elif key == "clients":
            text(box, "–" if ap["clients"] is None else ap["clients"])
        elif key == "speed":
            speed = self.w.speeds.get(ap["bssid"])
            text(box, mbps(speed), "mut" if speed is None else "ink")
        p.restore()


class Signals(QObject):
    done = Signal(object, object)
    failed = Signal(str)
    progress = Signal(str, object)
    ping = Signal(object)
    scanned = Signal(object)


class Window(QMainWindow):
    def __init__(self, wifi, pinger, settings):
        super().__init__()
        self.wifi, self.pinger, self.settings = wifi, pinger, settings
        self.names = json.loads(settings.value("names", "{}"))
        self.theme = settings.value("theme", "light")
        self.aps, self.speeds, self.samples = {}, {}, deque(maxlen=20)
        self.now = self.wifi.current()
        self.support_due = settings.contains("launched")  # skip the very first launch
        settings.setValue("launched", True)
        self.busy, self.sort, self.moved_from = False, ("score", True), None
        self.signals = Signals()
        self.signals.done.connect(self.finish)
        self.signals.failed.connect(self.fail)
        self.signals.progress.connect(self.on_progress)
        self.signals.ping.connect(self.on_ping)
        self.signals.scanned.connect(self.on_background_scan)
        self.missed = {}  # BSSID -> how many full scans in a row did not see it
        self.scanning, self.jobs = False, 0
        self.chosen, self.offered = None, False  # BSSID of the selected router
        self.setWindowTitle("Wi-Fi Picker")
        self.setWindowIcon(QIcon(resource("wifi_picker.ico")))
        room = QApplication.primaryScreen().availableGeometry().width()
        self.resize(min(1300, room), 800)
        self.setMinimumSize(min(1280, room), 620)
        self.build()
        self.apply_theme()
        self.draw()
        self.watch = QTimer(self, interval=3000, timeout=self.check)
        self.watch.start()
        self.refresher = QTimer(self, interval=15000, timeout=self.refresh)
        self.refresher.start()
        self.scanner = QTimer(self, interval=60000, timeout=self.background_scan)
        self.scanner.start()
        threading.Thread(target=self.ping_loop, daemon=True).start()

    # -- layout
    def label(self, text="", mut=False, name="", wrap=False):
        w = QLabel(text)
        w.setTextFormat(Qt.TextFormat.PlainText)
        w.setObjectName(name)
        w.setWordWrap(wrap)
        if mut:
            w.setProperty("class", "mut")
        return w

    def button(self, text, action, primary=False):
        b = QPushButton(text)
        b.setObjectName("primary" if primary else "")
        b.clicked.connect(lambda: action())
        return b

    def build(self):
        body = QWidget()
        self.setCentralWidget(body)
        across = QHBoxLayout(body)
        across.setContentsMargins(0, 0, 0, 0)
        across.setSpacing(0)

        side = QFrame(objectName="side")
        side.setFixedWidth(180)
        col = QVBoxLayout(side)
        col.setContentsMargins(12, 16, 12, 16)
        self.filters = QListWidget()
        self.filters.currentRowChanged.connect(lambda _: self.draw())
        self.theme_button = self.button("", self.switch_theme)
        col.addWidget(self.filters, 1)
        col.addWidget(self.theme_button)
        col.addWidget(self.button("Support", self.support))
        col.addWidget(self.button("About", self.about))

        mid = QFrame(objectName="mid")
        col = QVBoxLayout(mid)
        col.setContentsMargins(16, 14, 16, 12)
        col.setSpacing(12)
        bar = QHBoxLayout()
        self.test_all = self.button("Test best 5", self.test_best, True)
        self.scan_button = self.button("Scan", self.scan)
        self.search = QLineEdit(placeholderText="Search name, SSID or BSSID")
        self.search.setMaximumWidth(280)
        self.search.textChanged.connect(lambda _: self.draw())
        for w in (self.test_all, self.scan_button, self.search):
            bar.addWidget(w)
        bar.addStretch()
        col.addLayout(bar)
        col.addWidget(self.build_card())
        self.heading = self.label()
        f = self.heading.font()
        f.setWeight(QFont.Weight.DemiBold)
        self.heading.setFont(f)
        col.addWidget(self.heading)

        self.table = Table(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([c[1] for c in COLUMNS])
        self.table.setItemDelegate(Row(self))
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(56)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        head = self.table.horizontalHeader()
        head.setHighlightSections(False)
        head.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        head.setSectionsClickable(True)
        head.sectionClicked.connect(self.sort_by)
        for i, (_, _, width, right) in enumerate(COLUMNS):
            if width:
                self.table.setColumnWidth(i, width)
            side_flag = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
            self.table.horizontalHeaderItem(i).setTextAlignment(
                side_flag | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemSelectionChanged.connect(self.choose)
        self.table.cellDoubleClicked.connect(lambda *_: self.connect_selected())
        col.addWidget(self.table, 1)
        foot = QHBoxLayout()
        self.status = self.label(mut=True, wrap=True)
        self.back = self.button("Go back", self.go_back)
        self.back.hide()
        foot.addWidget(self.status, 1)
        foot.addWidget(self.back)
        col.addLayout(foot)

        across.addWidget(side)
        across.addWidget(mid, 1)
        across.addWidget(self.build_inspector())

    def build_card(self):
        card = QFrame(objectName="card")
        col = QVBoxLayout(card)
        col.setContentsMargins(18, 14, 18, 14)
        col.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(12)
        self.badge = self.label(name="badge")
        self.card_name = self.label(name="cardname")
        self.rename_now = self.button("Rename", lambda: self.rename(self.now))
        self.test_now = self.button("Test speed", self.test_current)
        top.addWidget(self.badge)
        top.addWidget(self.card_name, 1)
        top.addWidget(self.rename_now)
        top.addWidget(self.test_now)
        col.addLayout(top)
        self.card_where = self.label(mut=True)
        col.addWidget(self.card_where)
        stats = QHBoxLayout()
        self.stats = {}
        for key, title in (("signal", "Signal"), ("busy", "Channel busy"),
                           ("clients", "Devices"), ("speed", "Speed"),
                           ("near", "Router ping"), ("far", "Internet ping")):
            cell = QVBoxLayout()
            cell.setSpacing(1)
            self.stats[key] = self.label("–", name="value")
            cell.addWidget(self.label(title, mut=True))
            cell.addWidget(self.stats[key])
            stats.addLayout(cell, 1)
        col.addLayout(stats)
        self.advice = self.label(wrap=True)
        col.addWidget(self.advice)
        return card

    def build_inspector(self):
        box = QFrame(objectName="inspector")
        box.setFixedWidth(286)
        col = QVBoxLayout(box)
        col.setContentsMargins(20, 20, 20, 20)
        col.setSpacing(6)
        self.title = self.label(name="title", wrap=True)
        self.subtitle = self.label(mut=True, wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.subtitle)
        grid = QGridLayout()
        grid.setVerticalSpacing(9)
        grid.setContentsMargins(0, 12, 0, 14)
        grid.setColumnStretch(1, 1)
        self.facts = {}
        for i, title in enumerate(("SSID", "BSSID", "Band", "Channel", "Signal",
                                   "Channel busy", "Devices", "Overlapping", "Speed")):
            self.facts[title] = self.label()
            grid.addWidget(self.label(title, mut=True), i, 0)
            grid.addWidget(self.facts[title], i, 1, Qt.AlignmentFlag.AlignRight)
        col.addLayout(grid)
        self.connect_button = self.button("Connect", self.connect_selected, True)
        self.rename_button = self.button(
            "Rename", lambda: self.rename(self.chosen))
        col.addWidget(self.connect_button)
        col.addWidget(self.rename_button)
        col.addStretch()
        return box

    # -- small helpers
    def name(self, ap):
        return self.names.get(ap["bssid"]) or ap["ssid"] or "Hidden network"

    def where(self, ap):
        place = "%s, ch %d" % (ap["band"], ap["channel"])
        return ap["ssid"] + ", " + place if ap["bssid"] in self.names else place

    def called(self, bssid):
        ap = self.aps.get(bssid)
        return "%s (%s)" % (self.name(ap), bssid) if ap else bssid

    def selected(self):
        """The router the user chose. Kept by BSSID, because rows move."""
        return self.aps.get(self.chosen)

    def choose(self):
        rows = self.table.selectionModel().selectedRows()
        self.chosen = rows[0].data(Qt.ItemDataRole.UserRole)["bssid"] if rows else None
        self.draw_inspector()

    def others(self):
        """Routers of saved networks, without the connected one."""
        return [a for a in self.aps.values() if a["profile"] and a["bssid"] != self.now]

    def say(self, text):
        self.status.setText(text)

    # -- theme
    def apply_theme(self):
        css = STYLE
        colours = THEMES[self.theme]
        for key in sorted(colours, key=len, reverse=True):
            css = css.replace("@" + key, colours[key])
        QApplication.instance().setStyleSheet(css)
        self.theme_button.setText(
            "Use dark theme" if self.theme == "light" else "Use light theme")
        self.table.viewport().update()

    def switch_theme(self):
        self.theme = "dark" if self.theme == "light" else "light"
        self.settings.setValue("theme", self.theme)
        self.apply_theme()

    def pop(self, dialog):
        """Show a dialog without blocking, so the rest of the window keeps updating."""
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def about(self):
        link = '<a style="color:%s" href="%%s">%%s</a>' % THEMES[self.theme]["acc"]
        box = QMessageBox(self)
        box.setWindowTitle("About Wi-Fi Picker")
        box.setIconPixmap(self.windowIcon().pixmap(64, 64))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        box.setText(
            "<h3>Wi-Fi Picker %s</h3><p>Shows every router on your saved networks and "
            "connects you to the one you choose.</p><p><b>Created by %s</b></p>"
            "<p>LinkedIn: %s<br>GitHub: %s</p>"
            "<p>Built with Python and Qt for Python (PySide6, LGPL v3).</p>" % (
                VERSION, AUTHOR, link % (LINKEDIN, LINKEDIN[len("https://www."):].rstrip("/")),
                link % (GITHUB, GITHUB[len("https://"):])))
        self.pop(box)

    def support(self):
        box = QDialog(self, objectName="support")
        box.setWindowTitle("Support Wi-Fi Picker")
        message = QLabel(
            "<style>p { margin: 0; line-height: 17px; -qt-line-height-type: fixed; }</style>"
            "<p>Wi-Fi Picker is free software made by a student, Numan Jafar.</p>"
            "<p style='margin-top: 17px'>If it helped you, please support the project with a "
            "GitHub star or a like on LinkedIn.</p>")
        message.setWordWrap(True)
        message.setFixedWidth(250)
        star = self.button("Star on GitHub", lambda: self.browse(GITHUB_REPO), True)
        view = self.button("View LinkedIn", lambda: self.browse(LINKEDIN_POST))
        close = self.button("Close", box.close)
        close.setDefault(True)
        right = QVBoxLayout()
        right.setSpacing(8)
        for b in (star, view, close):
            b.setFixedSize(129, 33)
            right.addWidget(b)
        never = CheckBox("Don't show this again", THEMES[self.theme]["on"])
        never.setChecked(self.settings.value("support_never", False, type=bool))
        never.toggled.connect(lambda on: self.settings.setValue("support_never", on))
        top = QHBoxLayout()
        top.addWidget(message, 0, Qt.AlignmentFlag.AlignTop)
        top.addStretch()
        top.addLayout(right)
        col = QVBoxLayout(box)
        col.setContentsMargins(20, 18, 20, 15)
        col.setSpacing(15)
        col.addLayout(top)
        col.addWidget(never, 0, Qt.AlignmentFlag.AlignLeft)
        box.setFixedSize(459, 182)
        self.colour_title_bar(box)
        self.pop(box)
        box.setFocus()  # so that no button starts out highlighted

    def colour_title_bar(self, box):
        """Match a popup's title bar to the theme. Windows 10 ignores the colours."""
        c = THEMES[self.theme]
        values = {20: int(self.theme == "dark")}  # DWMWA_USE_IMMERSIVE_DARK_MODE
        for attribute, key in ((34, "line2"), (35, "bar"), (36, "ink")):  # border, bar, text
            r, g, b, _ = QColor(c[key]).getRgb()
            values[attribute] = r | g << 8 | b << 16
        for attribute, value in values.items():
            C.windll.dwmapi.DwmSetWindowAttribute(
                C.c_void_p(box.winId()), attribute, C.byref(U32(value)), 4)

    def browse(self, link):
        QDesktopServices.openUrl(QUrl(link))

    def remind_support(self):
        """After the first scan, show the support popup at most once a day."""
        due, self.support_due = self.support_due, False
        today = datetime.date.today().isoformat()
        if (not due or self.settings.value("support_never", False, type=bool)
                or self.settings.value("support_shown") == today
                or QApplication.activeModalWidget()):
            return
        self.settings.setValue("support_shown", today)
        self.support()

    # -- drawing
    def sort_by(self, column):
        key = COLUMNS[column][0]
        better_high = key in ("score", "rssi", "speed")
        self.sort = (key, not self.sort[1] if key == self.sort[0] else better_high)
        self.draw()

    def draw_filters(self):
        aps = self.others()
        entries = [("All saved", None)]
        entries += [(b, ("band", b)) for b in ("6 GHz", "5 GHz", "2.4 GHz")
                    if any(a["band"] == b for a in aps)]
        entries += [(s, ("ssid", s)) for s in sorted({a["ssid"] for a in aps})]
        item = self.filters.currentItem()
        chosen = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.filters.blockSignals(True)
        self.filters.clear()
        row = 0
        for i, (text, rule) in enumerate(entries):
            n = sum(1 for a in aps if not rule or a[rule[0]] == rule[1])
            entry = QListWidgetItem("%s  (%d)" % (text, n))
            entry.setData(Qt.ItemDataRole.UserRole, rule)
            self.filters.addItem(entry)
            if chosen and tuple(chosen) == rule:
                row = i
        self.filters.setCurrentRow(row)
        self.filters.blockSignals(False)

    def draw(self):
        self.draw_filters()
        self.draw_card()
        rule = self.filters.currentItem().data(Qt.ItemDataRole.UserRole)
        find = self.search.text().strip().lower()
        aps = [a for a in self.others()
               if (not rule or a[rule[0]] == rule[1])
               and find in (self.name(a) + a["ssid"] + " " + a["bssid"]).lower()]
        key, down = self.sort

        def value(ap):
            return (self.name(ap).lower() if key == "name" else
                    self.speeds.get(ap["bssid"]) if key == "speed" else ap[key])
        known = sorted((a for a in aps if value(a) is not None), key=value, reverse=down)
        aps = known + [a for a in aps if value(a) is None]
        sideways = self.table.horizontalScrollBar().value()
        self.table.blockSignals(True)
        self.table.setRowCount(len(aps))
        for i, ap in enumerate(aps):
            for j in range(len(COLUMNS)):
                item = QTableWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, ap)
                self.table.setItem(i, j, item)
        self.table.clearSelection()
        ids = [a["bssid"] for a in aps]
        if ids and not self.offered:  # suggest the first router once, when the app opens
            self.chosen, self.offered = ids[0], True
        if self.chosen in ids:
            self.table.selectRow(ids.index(self.chosen))
        else:
            self.chosen = None  # it disappeared, and only the user may choose another
        self.table.blockSignals(False)
        self.table.horizontalScrollBar().setValue(sideways)
        self.heading.setText("Other routers on your saved networks (%d)" % len(aps))
        self.draw_inspector()

    def draw_card(self):
        ap = self.aps.get(self.now)
        self.badge.setText("Connected" if self.now else "Not connected")
        self.rename_now.setVisible(bool(ap))
        self.test_now.setVisible(bool(self.now))
        if ap:
            self.card_name.setText(self.name(ap))
            self.card_where.setText("SSID %s    BSSID %s    %s, channel %d" % (
                ap["ssid"], ap["bssid"], ap["band"], ap["channel"]))
            self.stats["signal"].setText("%d dBm" % ap["rssi"])
            self.stats["busy"].setText(percent(ap["busy"]))
            self.stats["clients"].setText(
                "Unknown" if ap["clients"] is None else str(ap["clients"]))
        else:
            self.card_name.setText("" if self.now else "Choose a router below")
            self.card_where.setText("BSSID " + self.now if self.now else "")
            for key in ("signal", "busy", "clients"):
                self.stats[key].setText("–")
        self.stats["speed"].setText(mbps(self.speeds.get(self.now)))
        self.draw_ping()

    def draw_ping(self):
        for i, key in enumerate(("near", "far")):
            good = [s[i] for s in self.samples if s[i] is not None]
            self.stats[key].setText("%d ms" % statistics.median(good) if good else "–")
        self.advice.setText(diagnose(self.samples) if self.now else "")

    def draw_inspector(self):
        ap = self.selected()
        self.connect_button.setEnabled(bool(ap) and not self.busy)
        self.rename_button.setEnabled(bool(ap))
        if not ap:
            self.title.setText("No router selected")
            self.subtitle.setText(
                "Select a router in the list." if self.table.rowCount() else
                "Only networks saved in Windows appear here. To add one, "
                "join it once from the Windows Wi-Fi list, then press Scan.")
            for w in self.facts.values():
                w.setText("–")
            return
        best = max(self.others(), key=lambda a: a["score"])
        speeds = {b: v for b, v in self.speeds.items() if b in self.aps and v is not None}
        self.title.setText(self.name(ap))
        self.subtitle.setText(
            "Fastest router tested" if speeds and max(speeds, key=speeds.get) == ap["bssid"]
            else "Best estimate right now" if ap["bssid"] == best["bssid"] else self.where(ap))
        for key, text in (
                ("SSID", ap["ssid"]), ("BSSID", ap["bssid"]), ("Band", ap["band"]),
                ("Channel", ap["channel"]), ("Signal", "%d dBm" % ap["rssi"]),
                ("Channel busy", percent(ap["busy"])),
                ("Devices", "Unknown" if ap["clients"] is None else ap["clients"]),
                ("Overlapping", ap["neighbours"]),
                ("Speed", mbps(self.speeds.get(ap["bssid"])))):
            self.facts[key].setText(str(text))

    # -- background work
    def run(self, message, work, done):
        if self.busy:
            return
        self.busy = True
        self.jobs += 1
        self.back.hide()
        self.say(message)
        self.enable(False)

        def job():
            try:
                self.signals.done.emit(done, work())
            except Exception as err:
                self.signals.failed.emit(str(err))
        threading.Thread(target=job, daemon=True).start()

    def enable(self, on):
        for b in (self.test_all, self.scan_button, self.test_now):
            b.setEnabled(on)
        self.connect_button.setEnabled(on and bool(self.selected()))

    def finish(self, done, result):
        self.busy = False
        self.set_now(self.wifi.current())
        self.enable(True)
        done(result)

    def fail(self, message):
        self.busy = False
        self.set_now(self.wifi.current())
        self.enable(True)
        self.say(message)

    def on_progress(self, message, speed):
        """Live updates while a longer test is running."""
        self.say(message)
        if speed:
            self.speeds[speed[0]] = speed[1]
        self.set_now(self.wifi.current())

    def ping_loop(self):
        while True:
            if not self.busy and self.now:
                bssid = self.now
                try:
                    self.signals.ping.emit((bssid, self.pinger.sample()))
                except RuntimeError:  # the window has closed
                    return
            time.sleep(2)

    def on_ping(self, result):
        if result[0] == self.now and not self.busy:
            self.samples.append(result[1])
            self.draw_ping()

    # -- keeping up with Windows
    def set_now(self, bssid):
        """Move a newly connected router into the top section."""
        if bssid != self.now:
            self.now = bssid
            self.samples.clear()
            if bssid and bssid not in self.aps:
                self.merge()
        self.draw()

    def merge(self):
        try:
            for ap in self.wifi.read():
                self.aps[ap["bssid"]] = ap
        except WifiError as err:
            self.say(str(err))

    def absorb(self, aps):
        """Take in a full scan, and drop routers that two scans in a row have missed."""
        fresh = {a["bssid"]: a for a in aps}
        self.aps.update(fresh)
        for bssid in list(self.aps):
            if bssid in fresh or bssid == self.now:
                self.missed.pop(bssid, None)
                continue
            self.missed[bssid] = self.missed.get(bssid, 0) + 1
            if self.missed[bssid] >= 2:
                del self.aps[bssid], self.missed[bssid]
        if self.moved_from not in self.aps:
            self.back.hide()

    def background_scan(self):
        """Scan quietly, without the busy state that disables the buttons."""
        if self.busy or self.scanning:
            return
        self.scanning = True
        started = self.jobs

        def job():
            try:
                aps = self.wifi.scan()
            except Exception:  # silent: the next scan will try again
                aps = None
            try:
                self.signals.scanned.emit((started, aps))
            except RuntimeError:  # the window has closed
                pass
        threading.Thread(target=job, daemon=True).start()

    def on_background_scan(self, result):
        started, aps = result
        self.scanning = False
        # A connection, test or scan began meanwhile, so this list may be incomplete
        if aps is None or self.busy or started != self.jobs:
            return
        self.check()
        self.absorb(aps)
        self.draw()

    def refresh(self):
        if not self.busy:
            self.merge()
            self.draw()

    def check(self):
        """Notice when Windows changes router by itself."""
        if self.busy:
            return
        now, before = self.wifi.current(), self.now
        if now == before:
            return
        self.set_now(now)
        if now and before:
            self.moved_from = before
            self.say("Windows moved you from %s to %s." % (
                self.called(before), self.called(now)))
            self.back.setVisible(before in self.aps)
        else:
            self.say("Connected to %s." % self.called(now) if now else "Wi-Fi disconnected.")

    # -- actions
    def scan(self):
        def done(aps):
            self.absorb(aps)
            if self.now and self.now not in self.aps:
                self.merge()
            self.draw()
            hidden = sum(1 for a in aps if not a["profile"])
            self.say("Scan finished. Hidden because the network isn't saved: %d." % hidden)
            self.remind_support()
        self.run("Scanning...", self.wifi.scan, done)

    def connect_selected(self):
        ap = self.selected()
        if ap:
            self.connect_to(ap)

    def go_back(self):
        self.connect_to(self.aps[self.moved_from])

    def connect_to(self, ap):
        before = self.aps.get(self.now)

        def work():
            got = self.wifi.connect(ap)
            if not got and before and before["profile"]:
                self.wifi.connect(before)
            return got

        def done(got):
            if got == ap["bssid"]:
                self.say("Connected to %s." % self.called(got))
            elif got:
                self.say("Windows used a different router: %s." % self.called(got))
            elif self.now:
                self.say("Could not connect to %s, so you are back on %s." % (
                    self.called(ap["bssid"]), self.called(self.now)))
            else:
                self.say("Could not connect to %s. Its signal may be too weak."
                         % self.called(ap["bssid"]))
        self.run("Connecting to %s..." % self.called(ap["bssid"]), work, done)

    def rename(self, bssid):
        if bssid not in self.aps:
            return

        def save(text):
            if text.strip():
                self.names[bssid] = text.strip()
            else:
                self.names.pop(bssid, None)
            self.settings.setValue("names", json.dumps(self.names))
            self.draw()
        box = QInputDialog(self)
        box.setWindowTitle("Rename router")
        box.setLabelText("Name for %s, such as 2nd floor stairs:" % bssid)
        box.setTextValue(self.names.get(bssid, ""))
        box.textValueSelected.connect(save)
        self.pop(box)

    def test_current(self):
        bssid = self.now

        def done(speed):
            self.speeds[bssid] = speed
            self.draw()
            self.say("%s: %.1f Mbps download." % (self.called(bssid), speed))
        self.run("Testing speed (uses up to 25 MB)...",
                 lambda: watched_speed_test(self.wifi, bssid, 25), done)

    def test_best(self):
        aps = [a for a in self.aps.values() if a["profile"]]
        best = sorted(aps, key=lambda a: -a["score"])[:5]
        if not best:
            self.say("No saved networks in range. Press Scan to look again.")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Test best 5")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            "This connects to %d routers one after another, then stays on the fastest.\n\n"
            "Your internet will drop for a few seconds each time, and it uses up to "
            "%d MB of data." % (len(best), 10 * len(best)))
        box.addButton("Start test", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.accepted.connect(lambda: self.run_tests(best))
        self.pop(box)

    def run_tests(self, best):
        start = self.aps.get(self.now)

        def work():
            results, moved = {}, 0
            for i, ap in enumerate(best, 1):
                self.signals.progress.emit("Testing %d of %d: %s..." % (
                    i, len(best), self.called(ap["bssid"])), None)
                try:
                    if self.wifi.connect(ap) != ap["bssid"]:
                        continue
                    results[ap["bssid"]] = watched_speed_test(self.wifi, ap["bssid"], 10)
                    self.signals.progress.emit(
                        "Tested %d of %d." % (i, len(best)),
                        (ap["bssid"], results[ap["bssid"]]))
                except RouterChanged as err:
                    moved += 1
                    self.signals.progress.emit(str(err), None)
                except WifiError:
                    continue
            if results:
                fastest = max(results, key=results.get)
                target = next(a for a in best if a["bssid"] == fastest)
            else:
                target = start
            if target and target["profile"]:
                self.wifi.connect(target)
            return results, moved

        def done(result):
            results, moved = result
            note = (" Windows switched routers during %d of the tests, so those results "
                    "were not saved." % moved) if moved else ""
            if results:
                top = max(results, key=results.get)
                text = "Fastest: %s at %.1f Mbps. Tested %d of %d routers." % (
                    self.called(top), results[top], len(results), len(best))
                if self.now != top:
                    text += (" But you are on %s." % self.called(self.now) if self.now
                             else " But you are not connected now.")
                self.say(text + note)
            elif moved:
                self.say("No router could be measured." + note)
            else:
                self.say("None of the routers could be tested. The network may need you "
                         "to sign in from a browser.")
        self.run("Starting the test...", work, done)


def main():
    if sys.platform != "win32":
        sys.exit("This program only works on Windows.")
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    try:
        window = Window(Wifi(), Pinger(), QSettings("WifiPicker", "WifiPicker"))
    except (WifiError, OSError) as err:
        box = QMessageBox(QMessageBox.Icon.Critical, "Wi-Fi Picker", str(err))
        box.setWindowIcon(QIcon(resource("wifi_picker.ico")))
        box.show()
        sys.exit(app.exec())
    window.show()
    window.scan()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
