# Wi-Fi Picker

A free Windows app that shows every router on your saved Wi-Fi networks and
connects you to the exact one you choose.

In places like hostels, universities and offices, many routers share the same
Wi-Fi name. Windows picks one for you, and it is not always the best one.
Wi-Fi Picker lets you see them all and decide for yourself.

## What it does

- Lists each router in range that belongs to a Wi-Fi network saved in Windows.
- Ranks routers by signal strength and how busy their channel is.
- Connects to the exact router you select.
- Tests download speed, or tries the best 5 routers and stays on the fastest.
- Shows router and internet ping, to help tell a weak Wi-Fi link from a slow
  internet line.
- Tells you when Windows switches routers by itself, and lets you go back.
- Lets you name routers, such as "2nd floor stairs".
- Has light and dark themes.

## Download and run

You need Windows 10 or 11 and a Wi-Fi adapter. You don't need Python.

1. Open the [Releases page](https://github.com/NumanJafar0/wifi-picker/releases) and download
   `WiFiPicker.exe`.
2. Double-click it. There is nothing to install.

**If Windows shows a "Windows protected your PC" message:** the app is not
code-signed, so Windows may warn you. If you downloaded it from this repository
and trust it, choose **More info**, then **Run anyway**.

**If the app says Windows blocked Wi-Fi scanning:** open **Settings > Privacy &
security > Location**, then turn on Location services and "Let desktop apps
access your location". Windows requires this for any app that scans for Wi-Fi.

**If a network is missing:** only networks saved in Windows appear. Join it once
from the Windows Wi-Fi list, then press **Scan**.

### Data use

- **Test speed** downloads up to 25 MB from Cloudflare (`speed.cloudflare.com`).
- **Test best 5** downloads up to 50 MB in total, and your internet drops for a
  few seconds each time it changes router.
- While you are connected, the app pings your router and `1.1.1.1` every few
  seconds.

## Run from the source code

You need [Python 3](https://www.python.org) and [Git](https://git-scm.com).

```
git clone https://github.com/NumanJafar0/wifi-picker
cd wifi-picker
python -m pip install -r requirements.txt
python wifi_picker.py
```

## Build the .exe

```
python -m pip install -r requirements.txt
python build_exe.py
```

The finished app is `dist/WiFiPicker.exe`.

## Credits

Created by **Numan Jafar**

- LinkedIn: https://www.linkedin.com/in/numan-jafar/
- GitHub: https://github.com/NumanJafar0
- Project: https://github.com/NumanJafar0/wifi-picker

Built with [Python](https://www.python.org),
[Qt for Python (PySide6, LGPL v3)](https://www.qt.io/qt-for-python) and
[PyInstaller](https://pyinstaller.org).

## License

Wi-Fi Picker is released under the [MIT License](LICENSE).
