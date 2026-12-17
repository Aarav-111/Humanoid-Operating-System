# HOS X for Mac

[**Download HOS-X.dmg**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-X.dmg), version 1.0.0 (17 December 2026).

You need a Mac with Apple Silicon (M1 or newer), macOS 14 or newer, and your own OpenAI API key. Python is included.

## Install

1. Open `HOS-X.dmg` and drag **HOS X** into **Applications**.
2. Open HOS X. The first time, macOS stops it, because the app is not signed with an Apple developer account. Go to **System Settings > Privacy & Security** and click **Open Anyway**.
3. Allow the camera when macOS asks.

## Add your API key

Without a key, HOS X shows **Add your API key**. Click **Paste API key**, paste the key and press **Save key**. You can make a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys). It is saved only on your Mac. To change it later, go to **Settings > Providers and keys**.

## Good to know

- On the first start, HOS X downloads its large outline model (about 76 MB). Until you open it again, it uses the small one.
- Settings, the key and saved boards are in `~/Library/Application Support/HOS X`. Installing a new version keeps them.
- Depth AI does not work in the app, because its packages are too large for GitHub. To use it, run [Sx-SRC.py](../Software/Sx-SRC.py) with Python.
