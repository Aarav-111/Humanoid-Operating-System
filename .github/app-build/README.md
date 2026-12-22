# How the HOS Pro apps are built

The three HOS Pro apps in [Apps/HOS-Pro](../../Apps/HOS-Pro) carry their own Python, so nobody has to install anything.

| App | Built | With |
| --- | --- | --- |
| Windows, `HOS-Pro-Setup.exe` | on GitHub, by the "Build the HOS Pro apps" workflow | the files in this folder |
| Linux, `HOS-Pro.deb` | on GitHub, by the same workflow | the files in this folder |
| Mac, `HOS-Pro.dmg` | on a Mac | a Mac with the HOS Pro Python setup |

## To build the Windows and Linux apps again

1. Put the new `S-Pro-SRC.py` in `Software/`.
2. Change `date:` (and `version:` for a new release, or the `build:` number to build the same release again) in [BUILD](BUILD) and commit to main. That starts the build.
3. The build opens each app once with a made-up camera picture and types real keys into it: on the machine that built it, the Linux package also on Ubuntu 22.04, 24.04 and 26.04 and Debian 12 and 13 with nothing else installed, and the Windows installer also on Windows Server 2025. Its notes and a picture of each window are kept in `last-result/`.
4. With `publish: yes` in `BUILD`, and only when every one of those checks passed, the two apps are then put in `Apps/HOS-Pro`. With `publish: no` nothing is published: use it to check first.

The apps in `Apps/HOS-Pro` are from the last build that ran with `publish: yes`; the commit that put them there names its build number. `last-result/` is from the last build of either kind.

## The files

| File | What it does |
| --- | --- |
| `BUILD` | Version, date and whether to publish. A change here starts the build |
| `port.py` | Makes the copy of `S-Pro-SRC.py` the apps carry: empties the saved run history, and gives the Mac-only parts (fonts, camera list, keys, copy and paste, the outline model's engine) a second way for Windows and Linux |
| `make.py` | Puts Python, the packages, the script and the data files together, then makes the installer or the package |
| `start.py` | What the app runs first: sets up HOS Pro's files in the user's own folder, then starts it |
| `probe.py`, `look.py`, `sitecustomize.py` | The checks: HOS Pro loads and outlines a picture, and its window opens |
| `keys_check.py` | Types real key presses into a window of the app: capitals, Ctrl+V, Ctrl+C, Ctrl+S, the arrows and Shift+Enter must arrive. Copies to the clipboard and back, also to and from another program. It also notes what OpenCV's window hands on by itself, without the port's key code |
| `pe_needs.py` | Finds which Windows system files the app's parts ask for, so `make.py` can put Microsoft's C++ runtime inside the app: a PC without it can then still run HOS Pro |
| `app.iss` | The Windows installer's settings |

The apps are checked on GitHub's machines with a made-up camera picture. They have not been tried there with a real camera or robot.
