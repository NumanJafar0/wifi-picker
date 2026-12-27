from common import *
import ctypes as C
class API:   # simulated wlanapi with several adapters
    def __init__(s, states):
        s.buf = C.create_string_buffer(8 + len(states)*C.sizeof(w.Interface)); w.U32.from_buffer(s.buf).value = len(states)
        for i, st in enumerate(states):
            x = w.Interface.from_buffer(s.buf, 8 + i*C.sizeof(w.Interface)); x.state = st; x.guid.data[0] = i + 1
        def enum(h, r, out): out._obj.value = C.addressof(s.buf); return 0
        def ok(*a): return 0
        s.WlanEnumInterfaces, s.WlanOpenHandle = enum, ok
        for n in "WlanScan WlanGetNetworkBssList WlanGetAvailableNetworkList WlanGetProfileList WlanGetProfile WlanQueryInterface WlanConnect WlanFreeMemory".split():
            setattr(s, n, lambda *a: None)
real = C.WinDLL
for states, want in (([4],1), ([4,1],2), ([1,4],1), ([4,4,4],1), ([0,4,1],3), ([1,1],1)):
    C.WinDLL = lambda n: API(states)
    assert w.Wifi().guid.data[0] == want, states
C.WinDLL = lambda n: API([])
try: w.Wifi(); assert 0
except w.WifiError as e: assert "No Wi-Fi adapter" in str(e)
C.WinDLL = real
print("adapter OK")
