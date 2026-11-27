"""Pure helper functions (no ROS, no torch) so they can be unit tested anywhere.

Conventions match what the perception pipeline consumes from the Multisense:
  * depth images are 16UC1 in millimeters, 0 = no measurement (``KalmanCore`` divides by 1000),
  * color images are bgr8,
  * intrinsics describe the (rectified) image that is actually published.
"""

from dataclasses import dataclass, field
import math
from typing import List, Optional

import numpy as np

MAX_UINT16_MM = 65535


@dataclass
class CameraIntrinsics:
    """Pinhole intrinsics plus optional distortion of the raw camera image."""

    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    distortion_model: str = 'plumb_bob'
    distortion: List[float] = field(default_factory=list)

    @property
    def k(self) -> List[float]:
        """Row-major 3x3 camera matrix, as in ``sensor_msgs/CameraInfo.k``."""
        return [self.fx, 0.0, self.cx, 0.0, self.fy, self.cy, 0.0, 0.0, 1.0]

    @property
    def p(self) -> List[float]:
        """Row-major 3x4 projection matrix for a monocular camera (no baseline)."""
        return [self.fx, 0.0, self.cx, 0.0, 0.0, self.fy, self.cy, 0.0, 0.0, 0.0, 1.0, 0.0]

    def has_distortion(self) -> bool:
        return any(abs(d) > 1e-12 for d in self.distortion)

    def scaled(self, width: int, height: int) -> 'CameraIntrinsics':
        """Return intrinsics for the same camera at another resolution (same aspect assumed)."""
        sx = width / float(self.width)
        sy = height / float(self.height)
        return CameraIntrinsics(
            width=width, height=height,
            fx=self.fx * sx, fy=self.fy * sy,
            # Pixel-center convention: (c + 0.5) * s - 0.5
            cx=(self.cx + 0.5) * sx - 0.5, cy=(self.cy + 0.5) * sy - 0.5,
            distortion_model=self.distortion_model,
            distortion=list(self.distortion))

    def undistorted(self) -> 'CameraIntrinsics':
        return CameraIntrinsics(self.width, self.height, self.fx, self.fy, self.cx, self.cy,
                                'plumb_bob', [0.0] * 5)


def intrinsics_from_fov(width: int, height: int, hfov_deg: float,
                        vfov_deg: Optional[float] = None) -> CameraIntrinsics:
    """Approximate pinhole intrinsics from the horizontal field of view.

    Used when no calibration is available. With square pixels ``fy == fx`` unless a vertical FOV
    is given explicitly.
    """
    if width <= 0 or height <= 0:
        raise ValueError('width and height must be positive')
    if not 0.0 < hfov_deg < 180.0:
        raise ValueError('hfov_deg must be in (0, 180)')
    fx = (width / 2.0) / math.tan(math.radians(hfov_deg) / 2.0)
    if vfov_deg is not None and vfov_deg > 0.0:
        fy = (height / 2.0) / math.tan(math.radians(vfov_deg) / 2.0)
    else:
        fy = fx
    return CameraIntrinsics(width, height, fx, fy, (width - 1) / 2.0, (height - 1) / 2.0,
                            'plumb_bob', [0.0] * 5)


def intrinsics_from_calibration(calib: dict) -> CameraIntrinsics:
    """Parse a standard ROS camera calibration YAML (``camera_calibration`` / camera_info_manager).

    Expected keys: ``image_width``, ``image_height``, ``camera_matrix.data`` and optionally
    ``distortion_model`` and ``distortion_coefficients.data``.
    """
    try:
        k = [float(v) for v in calib['camera_matrix']['data']]
        width = int(calib['image_width'])
        height = int(calib['image_height'])
    except (KeyError, TypeError) as e:
        raise ValueError(f'invalid calibration file, missing key: {e}') from e
    if len(k) != 9:
        raise ValueError('camera_matrix.data must have 9 entries')
    dist = [float(v) for v in (calib.get('distortion_coefficients') or {}).get('data', [])]
    return CameraIntrinsics(width, height, k[0], k[4], k[2], k[5],
                            calib.get('distortion_model', 'plumb_bob'), dist)


def depth_m_to_mm_u16(depth_m: np.ndarray, min_depth_m: float = 0.0,
                      max_depth_m: float = float('inf'), scale: float = 1.0) -> np.ndarray:
    """Convert a float depth map in meters to the pipeline's 16UC1 millimeter format.

    Values outside ``(min_depth_m, max_depth_m)``, non-finite values and values that do not fit
    in uint16 become 0 (= invalid), the same convention ``openni_depth`` uses.
    """
    d = np.asarray(depth_m, dtype=np.float32) * np.float32(scale)
    valid = np.isfinite(d) & (d > min_depth_m) & (d < max_depth_m)
    mm = np.where(valid, np.rint(d * 1000.0), 0.0)
    mm[mm > MAX_UINT16_MM] = 0.0
    return mm.astype(np.uint16)


def model_input_size(height: int, width: int, target: int, multiple: int = 14):
    """Size fed to the ViT: shorter side ~= ``target``, both sides multiples of ``multiple``.

    Mirrors the Depth Anything preprocessing (keep aspect ratio, lower bound, ensure multiple).
    """
    scale = target / float(min(height, width))
    new_h = max(multiple, int(round(height * scale / multiple)) * multiple)
    new_w = max(multiple, int(round(width * scale / multiple)) * multiple)
    return new_h, new_w


def depth_to_colored_points(depth_mm: np.ndarray, bgr: np.ndarray, intr: CameraIntrinsics,
                            stride: int = 1):
    """Back-project valid depth pixels into the camera optical frame (x right, y down, z fwd).

    Returns ``(xyz, rgb)``: ``xyz`` is Nx3 float32 in meters, ``rgb`` is N uint32 packed as
    0x00RRGGBB (PCL / ROS ``rgb`` field convention). Every ``stride``-th pixel is used.
    """
    stride = max(1, int(stride))
    d = depth_mm[::stride, ::stride]
    v, u = np.nonzero(d)
    z = d[v, u].astype(np.float32) / 1000.0
    u = (u * stride).astype(np.float32)
    v = (v * stride).astype(np.float32)
    x = (u - intr.cx) * z / intr.fx
    y = (v - intr.cy) * z / intr.fy
    xyz = np.stack([x, y, z], axis=1).astype(np.float32)
    c = bgr[::stride, ::stride][d > 0].astype(np.uint32)
    rgb = (c[:, 2] << 16) | (c[:, 1] << 8) | c[:, 0]
    return xyz, rgb


def colorize_depth(depth_mm: np.ndarray) -> np.ndarray:
    """Return a bgr8 visualization (near = bright), auto-scaled to the 2nd-98th percentile of
    the valid depths of this frame. Invalid pixels are black."""
    import cv2  # local import: keeps the rest of the module importable without OpenCV
    d = depth_mm.astype(np.float32)
    valid = d[depth_mm > 0]
    if valid.size == 0:
        return np.zeros(depth_mm.shape + (3,), dtype=np.uint8)
    lo, hi = np.percentile(valid, (2, 98))
    norm = np.clip(1.0 - (d - lo) / max(hi - lo, 1.0), 0.0, 1.0)
    vis = cv2.applyColorMap((norm * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
    vis[depth_mm == 0] = 0
    return vis
