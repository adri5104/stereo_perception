import math

import numpy as np
import pytest

from monocular_depth.depth_utils import (CameraIntrinsics, depth_m_to_mm_u16,
                                         intrinsics_from_calibration, intrinsics_from_fov,
                                         model_input_size)


def test_depth_conversion_units_and_invalid_values():
    d = np.array([[1.0, 2.5, np.nan], [np.inf, 0.05, 30.0]], dtype=np.float32)
    mm = depth_m_to_mm_u16(d, min_depth_m=0.1, max_depth_m=20.0)
    assert mm.dtype == np.uint16
    np.testing.assert_array_equal(mm, [[1000, 2500, 0], [0, 0, 0]])


def test_depth_conversion_scale_and_overflow():
    d = np.array([[2.0, 70.0]], dtype=np.float32)
    np.testing.assert_array_equal(depth_m_to_mm_u16(d, scale=0.5), [[1000, 35000]])
    # 70 m * 1000 = 70000 does not fit into uint16 -> invalid, never wrapped around
    np.testing.assert_array_equal(depth_m_to_mm_u16(d), [[2000, 0]])


def test_intrinsics_from_fov():
    intr = intrinsics_from_fov(640, 480, 90.0)
    assert intr.fx == pytest.approx(320.0)
    assert intr.fy == pytest.approx(320.0)
    assert (intr.cx, intr.cy) == (319.5, 239.5)
    assert intr.k[0] == intr.fx and intr.k[8] == 1.0
    assert not intr.has_distortion()
    with pytest.raises(ValueError):
        intrinsics_from_fov(640, 480, 180.0)


def test_intrinsics_scaling_keeps_fov():
    intr = intrinsics_from_fov(1280, 720, 70.0).scaled(640, 360)
    expected = intrinsics_from_fov(640, 360, 70.0)
    for a in ('fx', 'fy', 'cx', 'cy'):
        assert getattr(intr, a) == pytest.approx(getattr(expected, a))


def test_calibration_parsing():
    calib = {
        'image_width': 640, 'image_height': 480,
        'camera_matrix': {'rows': 3, 'cols': 3,
                          'data': [600.0, 0, 320.0, 0, 610.0, 240.0, 0, 0, 1]},
        'distortion_model': 'plumb_bob',
        'distortion_coefficients': {'rows': 1, 'cols': 5, 'data': [0.1, -0.2, 0, 0, 0]},
    }
    intr = intrinsics_from_calibration(calib)
    assert (intr.fx, intr.fy, intr.cx, intr.cy) == (600.0, 610.0, 320.0, 240.0)
    assert intr.has_distortion()
    assert not intr.undistorted().has_distortion()
    with pytest.raises(ValueError):
        intrinsics_from_calibration({'image_width': 640})


def test_model_input_size_multiple_of_14():
    h, w = model_input_size(480, 640, 518)
    assert h % 14 == 0 and w % 14 == 0
    assert abs(h - 518) <= 7
    assert w / h == pytest.approx(640 / 480, rel=0.03)


def test_projection_roundtrip():
    """A pixel back-projected with depth and re-projected lands on itself."""
    intr = CameraIntrinsics(640, 480, 500.0, 500.0, 320.0, 240.0)
    u, v, z = 400.0, 100.0, 3.0
    x, y = (u - intr.cx) * z / intr.fx, (v - intr.cy) * z / intr.fy
    assert intr.fx * x / z + intr.cx == pytest.approx(u)
    assert intr.fy * y / z + intr.cy == pytest.approx(v)
    assert math.isclose(intr.p[0], intr.fx) and intr.p[3] == 0.0


def test_colored_points_backprojection():
    from monocular_depth.depth_utils import depth_to_colored_points
    intr = CameraIntrinsics(4, 2, 2.0, 2.0, 1.5, 0.5)
    depth = np.array([[0, 2000, 0, 0], [0, 0, 0, 4000]], dtype=np.uint16)
    bgr = np.zeros((2, 4, 3), dtype=np.uint8)
    bgr[0, 1] = (10, 20, 30)       # B, G, R
    xyz, rgb = depth_to_colored_points(depth, bgr, intr)
    assert xyz.shape == (2, 3) and xyz.dtype == np.float32
    np.testing.assert_allclose(xyz[0], [(1 - 1.5) * 2 / 2, (0 - 0.5) * 2 / 2, 2.0])
    np.testing.assert_allclose(xyz[1], [(3 - 1.5) * 4 / 2, (1 - 0.5) * 4 / 2, 4.0])
    assert rgb[0] == (30 << 16) | (20 << 8) | 10
    # stride 2 samples only pixels (0,0) and (0,2), both invalid -> empty cloud
    xyz2, _ = depth_to_colored_points(depth, bgr, intr, stride=2)
    assert xyz2.shape == (0, 3)
