# HOS X Apps: Downloads and Setup

Version 1.0.0 (17 December 2026). Each app needs your own OpenAI API key.

## Downloads

| Platform | File | Download |
|---|---|---|
| Windows | HOS-X-Setup.exe | [Download HOS-X-Setup.exe](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-x/HOS-X-Setup.exe) |
| Linux | HOS-X.deb | [Download HOS-X.deb](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-x/HOS-X.deb) |
| Mac | HOS-X.dmg | [Download HOS-X.dmg](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-x/HOS-X.dmg) |

---

## HOS X for Windows

**Requirements:** 64-bit PC with Windows 10 or 11, and your own OpenAI API key. Python is included.

### Install

1. Download and open `HOS-X-Setup.exe`. Windows may say "Windows protected your PC", because the app is not signed. Click **More info**, then **Run anyway**.
2. Follow the installer. It needs no administrator password.
3. Plug in the camera, then open **HOS X** from the Start menu.

If the camera does not open, go to **Settings > Privacy & security > Camera** in Windows and allow desktop apps to use it.

### Add your API key

1. Without a key, HOS X shows **Add your API key**.
2. Click **Paste API key**, paste the key and press **Save key**.
3. Make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys).

The key is saved only on your PC. To change it later, go to **Settings > Providers and keys**.

### Good to know

- This is the first Windows version. It was installed and opened on Windows Server 2022 with a test picture in place of a camera. It has not been tried with a real camera or the robot yet.
- Shortcuts that HOS X shows with **Cmd** use **Ctrl** on Windows. Some do not reach HOS X there: **Ctrl+C** copies a picture of the window, which replaces what you had copied, **Ctrl+S** opens a window to save a picture, **Ctrl+[** acts as Esc, and Ctrl with a digit or another sign (such as Ctrl+1 or Ctrl+=) does nothing. Use the buttons for these. In [HOS Pro for Windows](../HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-windows) these keys work.
- It uses the small outline model. The large one and Depth AI are not in this app.
- Settings, the key and saved boards are in `%LOCALAPPDATA%\HOS X Files`.
- HOS X needs Microsoft's Visual C++ runtime. Most PCs already have it. If HOS X does not open or finds no objects on a new PC, install the X64 one from [Microsoft](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist), then open HOS X again.
- On a Windows N edition, first add Microsoft's [Media Feature Pack](https://support.microsoft.com/en-us/windows/experience/platform-variants/media-feature-pack-for-windows-n).

---

## HOS X for Linux

**Requirements:** 64-bit Intel or AMD PC with Ubuntu 22.04 or newer (or another Debian-based system of that age or newer), and your own OpenAI API key. Python is included.

### Install

1. In the folder with the download, run:

   ```bash
   sudo apt install ./HOS-X.deb
   ```

2. To control the robot over USB, allow your user to use the serial port, then log out and in again:

   ```bash
   sudo usermod -aG dialout $USER
   ```

3. Plug in the camera, then open **HOS X** from the app menu, or run `hos-x`.

### Add your API key

Pasting with **Ctrl+V** does not work in HOS X on Linux. Save your key in a text file instead:

1. Make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys).
2. In a terminal, run this with your key in place of `YOUR-KEY`:

   ```bash
   mkdir -p ~/.local/share/hos-x/S1-data
   echo "YOUR-KEY" > ~/.local/share/hos-x/S1-data/openai.txt
   ```

3. Open HOS X. If it was open, close it and open it again.

The key is saved only on your PC. To change it later, change that file.

### Good to know

- The first start needs the internet: HOS X downloads its outline model (24 MB).
- This is the first Linux version. It was installed and opened on Ubuntu 22.04 with a test picture in place of a camera. It has not been tried with a real camera or the robot yet.
- In HOS X on Linux, capital letters arrive as small ones, shortcuts with **Cmd** or **Ctrl** do not arrive, and a letter can get lost when you type fast. Use the buttons and **More actions** in place of shortcuts. In [HOS Pro for Linux](../HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-linux) every key arrives.
- It uses the small outline model. The large one and Depth AI are not in this app.
- Settings, the key and saved boards are in `~/.local/share/hos-x`.

---

## HOS X for Mac

**Requirements:** Mac with Apple Silicon (M1 or newer), macOS 14 or newer, and your own OpenAI API key. Python is included.

### Install

1. Open `HOS-X.dmg` and drag **HOS X** into **Applications**.
2. Open HOS X. The first time, macOS stops it, because the app is not signed with an Apple developer account. Go to **System Settings > Privacy & Security** and click **Open Anyway**.
3. Allow the camera when macOS asks.

### Add your API key

1. Without a key, HOS X shows **Add your API key**.
2. Click **Paste API key**, paste the key and press **Save key**.
3. Make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys).

The key is saved only on your Mac. To change it later, go to **Settings > Providers and keys**.

### Good to know

- On the first start, HOS X downloads its large outline model (about 76 MB). Until you open it again, it uses the small one.
- Settings, the key and saved boards are in `~/Library/Application Support/HOS X`. Installing a new version keeps them.
- Depth AI does not work in the app, because its packages are too large for GitHub. To use it, run [Sx-SRC.py](https://github.com/Aarav-111/Humanoid-Operating-System/blob/main/Software/Sx-SRC.py) with Python.
