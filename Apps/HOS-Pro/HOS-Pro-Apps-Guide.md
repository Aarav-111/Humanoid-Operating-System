# HOS Pro Apps: Downloads and Setup

Version 1.0.0 (22 December 2026). Each app needs your own OpenAI API key.

## Downloads

| Platform | File | Download |
|---|---|---|
| Windows | HOS-Pro-Setup.exe | [Download HOS-Pro-Setup.exe](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-Pro/HOS-Pro-Setup.exe) |
| Linux | HOS-Pro.deb | [Download HOS-Pro.deb](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-Pro/HOS-Pro.deb) |
| Mac | HOS-Pro.dmg | [Download HOS-Pro.dmg](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-Pro/HOS-Pro.dmg) |

The apps run [S-Pro-SRC.py](https://github.com/Aarav-111/Humanoid-Operating-System/blob/main/Software/S-Pro-SRC.py), the released HOS Pro. Python is included, so there is nothing else to install.

The robot needs the [Shell-Pro firmware](https://github.com/Aarav-111/Humanoid-Operating-System/blob/main/Hardware/Firmware/Shell-Pro.ino) and the G2 gripper.

---

## HOS Pro for Windows

**Requirements:** 64-bit PC with Windows 10 or 11, and your own OpenAI API key. Python is included.

### Install

1. Download and open `HOS-Pro-Setup.exe`. Windows may say "Windows protected your PC", because the app is not signed. Click **More info**, then **Run anyway**.
2. Follow the installer. It needs no administrator password.
3. Plug in the camera, then open **HOS Pro** from the Start menu.

If the camera does not open, go to **Settings > Privacy & security > Camera** in Windows and allow desktop apps to use it.

### Add your API key

1. Without a key, HOS Pro shows **Add your API key**.
2. Click **Paste API key**, paste the key with **Ctrl+V** and press **Save key**.
3. Make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys).

The key is saved only on your PC. To change it later, go to **Settings > Providers and keys**.

### Good to know

- This is the first Windows version. It was installed and opened on Windows Server 2022 and on Windows Server 2025, with a test picture in place of a camera. Typing, the keys used with Ctrl, and copy and paste were checked there with real key presses. It has not been tried with a real camera or the robot yet.
- Shortcuts that HOS Pro shows with **Cmd** use **Ctrl** on Windows.
- On a Windows N edition, first add Microsoft's [Media Feature Pack](https://support.microsoft.com/en-us/windows/experience/platform-variants/media-feature-pack-for-windows-n).
- It uses the small outline model. The large one and Depth AI are not in this app.
- Settings, the key and saved boards are in `%LOCALAPPDATA%\HOS Pro Files`.

---

## HOS Pro for Linux

**Requirements:** 64-bit Intel or AMD PC with Ubuntu 22.04 or newer, or Debian 12 or newer, and your own OpenAI API key. Python is included.

### Install

1. In the folder with the download, run:

   ```bash
   sudo apt install ./HOS-Pro.deb
   ```

2. To control the robot over USB, allow your user to use the serial port, then log out and in again:

   ```bash
   sudo usermod -aG dialout $USER
   ```

3. Plug in the camera, then open **HOS Pro** from the app menu, or run `hos-pro`.

### Add your API key

1. Without a key, HOS Pro shows **Add your API key**.
2. Click **Paste API key**, paste the key with **Ctrl+V** and press **Save key**.
3. Make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys).

The key is saved only on your PC. To change it later, go to **Settings > Providers and keys**.

If the key does not appear when you paste it, save it in a text file instead. Run this in a terminal with your key in place of `YOUR-KEY`, then open HOS Pro again:

```bash
mkdir -p ~/.local/share/hos-pro/"HOS Pro data"
echo "YOUR-KEY" > ~/.local/share/hos-pro/"HOS Pro data"/openai.txt
```

### Good to know

- The first start needs the internet: HOS Pro downloads its outline model (24 MB).
- This is the first Linux version. It was installed and opened on Ubuntu 22.04, 24.04 and 26.04 and on Debian 12 and 13, each with nothing else installed, with a test picture in place of a camera. Typing, the keys used with Ctrl, and copy and paste were checked there with real key presses. It has not been tried with a real camera or the robot yet.
- Shortcuts that HOS Pro shows with **Cmd** use **Ctrl** on Linux.
- HOS Pro's window is an X11 window. On a Wayland desktop it runs through XWayland. The checks ran on X11 only: a Wayland desktop was not tried.
- It uses the small outline model. The large one and Depth AI are not in this app.
- Settings, the key and saved boards are in `~/.local/share/hos-pro`.

---

## HOS Pro for Mac

**Requirements:** Mac with Apple Silicon (M1 or newer), macOS 14 or newer, and your own OpenAI API key. Python is included.

### Install

1. Open `HOS-Pro.dmg` and drag **HOS Pro** into **Applications**.
2. Open HOS Pro. The first time, macOS stops it, because the app is not signed with an Apple developer account. Go to **System Settings > Privacy & Security** and click **Open Anyway**.
3. Allow the camera when macOS asks.

### Add your API key

1. Without a key, HOS Pro shows **Add your API key**.
2. Click **Paste API key**, paste the key and press **Save key**.
3. Make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys).

The key is saved only on your Mac. To change it later, go to **Settings > Providers and keys**.

### Good to know

- On the first start, HOS Pro downloads its large outline model (about 79 MB). Until you open it again, it uses the small one.
- The app was opened on an M1 Mac with a test picture in place of a camera. It has not been tried from the app with the robot yet.
- Settings, the key and saved boards are in `~/Library/Application Support/HOS Pro`. Installing a new version keeps them.
- Depth AI does not work in the app, because its packages are too large for GitHub. To use it, run [S-Pro-SRC.py](https://github.com/Aarav-111/Humanoid-Operating-System/blob/main/Software/S-Pro-SRC.py) with Python.
