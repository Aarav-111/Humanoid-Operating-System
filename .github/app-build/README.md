# How the HOS Pro apps are built

The three HOS Pro apps in [Apps/HOS-Pro](../../Apps/HOS-Pro) carry their own Python, so nobody has to install anything.

| App | Built | With |
| --- | --- | --- |
| Windows, `HOS-Pro-Setup.exe` | on GitHub, by the "Build the HOS Pro apps" workflow | the files in this folder |
| Linux, `HOS-Pro.deb` | on GitHub, by the same workflow | the files in this folder |
| Mac, `HOS-Pro.dmg` | on a Mac | a Mac with the HOS Pro Python setup |

## To build the Windows and Linux apps again

1. Put the new `S-Pro-SRC.py` in `Software/`.
2. Change `date:` (and `version:` for a new release) in [BUILD](BUILD) and commit to main. That starts the build.
3. The build opens each app once with a made-up camera picture and keeps its notes and a picture of the window in `last-result/`.
4. With `publish: yes` in `BUILD`, the two apps are then put in `Apps/HOS-Pro`. With `publish: no` nothing is published: use it to check first.

## The files

| File | What it does |
| --- | --- |
| `BUILD` | Version, date and whether to publish. A change here starts the build |
| `port.py` | Makes the copy of `S-Pro-SRC.py` the apps carry: empties the saved run history, and gives the Mac-only parts (fonts, camera list, copy and paste, the outline model's engine) a second way for Windows and Linux |
| `make.py` | Puts Python, the packages, the script and the data files together, then makes the installer or the package |
| `start.py` | What the app runs first: sets up HOS Pro's files in the user's own folder, then starts it |
| `probe.py`, `look.py`, `sitecustomize.py` | The checks: HOS Pro loads and outlines a picture, and its window opens |
| `app.iss` | The Windows installer's settings |

The apps are checked on GitHub's machines with a made-up camera picture. They have not been tried there with a real camera or robot.
