"""Threaded webcam grabber that always hands out the newest frame (drops stale ones)."""

import threading
import time
from typing import Callable, Optional, Tuple

import cv2
import numpy as np


class WebcamSource:
    """Reads frames from a V4L2 device in a background thread.

    Inference is usually slower than the camera, so keeping only the latest frame avoids building
    up latency. Each frame is stamped by ``now_fn`` right after it is grabbed.
    """

    def __init__(self, device: str, width: int, height: int, fps: float, fourcc: str,
                 now_fn: Callable, logger=None):
        self._logger = logger
        self._now_fn = now_fn
        dev = int(device) if str(device).isdigit() else device
        self._cap = cv2.VideoCapture(dev, cv2.CAP_V4L2)
        if not self._cap.isOpened():
            raise RuntimeError(f'could not open camera device {device!r}')
        if fourcc:
            self._cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc[:4]))
        if width > 0 and height > 0:
            self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        if fps > 0:
            self._cap.set(cv2.CAP_PROP_FPS, fps)
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        self.width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.fps = float(self._cap.get(cv2.CAP_PROP_FPS))

        self._cond = threading.Condition()
        self._frame: Optional[np.ndarray] = None
        self._stamp = None
        self._seq = 0
        self._running = True
        self._thread = threading.Thread(target=self._loop, name='webcam_grabber', daemon=True)
        self._thread.start()

    def _loop(self):
        failures = 0
        while self._running:
            ok, frame = self._cap.read()
            if not ok or frame is None:
                failures += 1
                if failures % 30 == 1 and self._logger:
                    self._logger.warning('failed to read frame from camera')
                time.sleep(0.01)
                continue
            failures = 0
            stamp = self._now_fn()
            with self._cond:
                self._frame, self._stamp = frame, stamp
                self._seq += 1
                self._cond.notify_all()

    def wait_for_frame(self, last_seq: int, timeout: float = 1.0
                       ) -> Optional[Tuple[np.ndarray, object, int]]:
        """Block until a frame newer than ``last_seq`` exists. Returns (frame, stamp, seq)."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._seq != last_seq or not self._running,
                                       timeout=timeout):
                return None
            if not self._running:
                return None
            return self._frame, self._stamp, self._seq

    def close(self):
        self._running = False
        with self._cond:
            self._cond.notify_all()
        self._thread.join(timeout=1.0)
        self._cap.release()
