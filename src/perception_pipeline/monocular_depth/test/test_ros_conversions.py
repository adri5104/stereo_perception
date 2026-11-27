import numpy as np
import pytest

sensor_msgs = pytest.importorskip('sensor_msgs.msg')  # only available in a sourced ROS env

from std_msgs.msg import Header  # noqa: E402

from monocular_depth.depth_utils import intrinsics_from_fov  # noqa: E402
from monocular_depth.ros_conversions import (image_msg_to_bgr, make_camera_info,  # noqa: E402
                                             numpy_to_image_msg)


def test_bgr_roundtrip():
    img = np.random.randint(0, 255, (4, 5, 3), dtype=np.uint8)
    msg = numpy_to_image_msg(img, 'bgr8', Header(frame_id='cam'))
    assert (msg.width, msg.height, msg.step) == (5, 4, 15)
    np.testing.assert_array_equal(image_msg_to_bgr(msg), img)


def test_rgb_and_mono_to_bgr():
    img = np.random.randint(0, 255, (3, 2, 3), dtype=np.uint8)
    msg = numpy_to_image_msg(img, 'rgb8', Header())
    np.testing.assert_array_equal(image_msg_to_bgr(msg), img[:, :, ::-1])
    mono = np.random.randint(0, 255, (3, 2), dtype=np.uint8)
    out = image_msg_to_bgr(numpy_to_image_msg(mono, 'mono8', Header()))
    assert out.shape == (3, 2, 3)
    np.testing.assert_array_equal(out[:, :, 1], mono)


def test_depth_message_layout():
    depth = np.array([[1000, 65535]], dtype=np.uint16)
    msg = numpy_to_image_msg(depth, '16UC1', Header())
    assert msg.step == 4 and msg.is_bigendian == 0
    np.testing.assert_array_equal(np.frombuffer(msg.data, dtype='<u2').reshape(1, 2), depth)


def test_camera_info():
    info = make_camera_info(intrinsics_from_fov(640, 480, 90.0), Header(frame_id='cam'))
    assert info.header.frame_id == 'cam'
    assert info.k[0] == pytest.approx(320.0) and info.k[4] == pytest.approx(320.0)
    assert len(info.d) == 5 and len(info.p) == 12


def test_colored_pointcloud_layout():
    from monocular_depth.ros_conversions import make_pointcloud
    xyz = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], dtype=np.float32)
    rgb = np.array([0x00FF0000, 0x000000FF], dtype=np.uint32)
    msg = make_pointcloud(xyz, Header(frame_id='cam'), rgb)
    assert (msg.width, msg.height, msg.point_step, msg.row_step) == (2, 1, 16, 32)
    assert [f.name for f in msg.fields] == ['x', 'y', 'z', 'rgb']
    raw = np.frombuffer(msg.data, dtype=[('x', '<f4'), ('y', '<f4'), ('z', '<f4'), ('rgb', '<u4')])
    np.testing.assert_allclose(raw['z'], [3.0, 6.0])
    np.testing.assert_array_equal(raw['rgb'], rgb)


def test_xyz_pointcloud_layout():
    from monocular_depth.ros_conversions import make_pointcloud
    xyz = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], dtype=np.float32)
    msg = make_pointcloud(xyz, Header(frame_id='cam'))
    assert (msg.width, msg.point_step, msg.row_step) == (2, 12, 24)
    assert [f.name for f in msg.fields] == ['x', 'y', 'z']
    np.testing.assert_array_equal(np.frombuffer(msg.data, '<f4').reshape(2, 3), xyz)
