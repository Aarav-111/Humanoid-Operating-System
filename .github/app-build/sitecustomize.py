"""Only for the build's start check: a made-up camera picture, so HOS Pro opens on a machine
that has no camera. Never part of the app."""
import os
if os.environ.get("HOS_PRO_FAKE_CAMERA"):
    import time
    import cv2
    import numpy as np

    class Fake:
        def __init__(self, k=0, *a):
            self.ok = k == 0

        def isOpened(self):
            return self.ok

        def read(self):
            time.sleep(0.03)
            f = np.full((720, 1280, 3), (190, 205, 225), np.uint8)
            cv2.circle(f, (520, 330), 70, (60, 190, 90), -1)
            cv2.rectangle(f, (700, 300), (860, 460), (40, 60, 200), -1)
            return self.ok, f

        def set(self, *a):
            return True

        def get(self, *a):
            return 0

        def release(self):
            pass

    cv2.VideoCapture = Fake
