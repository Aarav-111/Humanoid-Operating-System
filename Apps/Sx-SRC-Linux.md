# HOS X for Linux

[**Download HOS-X.deb**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-X.deb), version 1.0.0 (17 December 2026).

You need a 64-bit Intel or AMD PC with Ubuntu 22.04 or newer (or another Debian-based system of that age or newer) and your own OpenAI API key. Python is included.

## Install

1. In the folder with the download, run:

   ```bash
   sudo apt install ./HOS-X.deb
   ```

2. To control the robot over USB, allow your user to use the serial port, then log out and in again:

   ```bash
   sudo usermod -aG dialout $USER
   ```

3. Plug in the camera, then open **HOS X** from the app menu, or run `hos-x`.

## Add your API key

Without a key, HOS X shows **Add your API key**. Click **Paste API key**, paste the key and press **Save key**. You can make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys). It is saved only on your PC. To change it later, go to **Settings > Providers and keys**.

## Good to know

- The first start needs the internet: HOS X downloads its outline model (24 MB).
- This is the first Linux version. It was installed and opened on Ubuntu 22.04 with a test picture in place of a camera. It has not been tried with a real camera or the robot yet.
- It uses the small outline model. The large one and Depth AI are not in this app.
- Settings, the key and saved boards are in `~/.local/share/hos-x`.
