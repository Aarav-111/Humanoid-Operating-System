# HOS X for Windows

[**Download HOS-X-Setup.exe**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-X-Setup.exe), version 1.0.0 (17 December 2026).

You need a 64-bit PC with Windows 10 or 11 and your own OpenAI API key. Python is included.

## Install

1. Open `HOS-X-Setup.exe`. Windows may say "Windows protected your PC", because the app is not signed. Click **More info**, then **Run anyway**.
2. Follow the installer. It needs no administrator password.
3. Plug in the camera, then open **HOS X** from the Start menu.

If the camera does not open, go to **Settings > Privacy & security > Camera** in Windows and allow desktop apps to use it.

## Add your API key

Without a key, HOS X shows **Add your API key**. Click **Paste API key**, paste the key and press **Save key**. You can make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys). It is saved only on your PC. To change it later, go to **Settings > Providers and keys**.

## Good to know

- This is the first Windows version. It was installed and opened on Windows Server 2022 with a test picture in place of a camera. It has not been tried with a real camera or the robot yet.
- It uses the small outline model. The large one and Depth AI are not in this app.
- Settings, the key and saved boards are in `%LOCALAPPDATA%\HOS X Files`.
