from io import BytesIO

import numpy as np
import pytest

from icosp.modules.robotics.motion import load_motion


def as_npz(**arrays):
    stream = BytesIO()
    np.savez_compressed(stream, **arrays)
    return stream.getvalue()


def test_paired_e1_first_frame():
    # Column values are distinct to detect any permutation or unit conversion.
    joints = np.arange(24, dtype=float) / 24
    quat = np.array([1, 2, 3, 4]) / np.sqrt(30)
    csv_pos = [1.2, 0.1, 0.8975]
    csv = BytesIO()
    np.savetxt(csv, [np.r_[csv_pos, quat[[1, 2, 3, 0]], joints]], delimiter=",")
    body_pos = np.zeros((1, 25, 3))
    body_quat = np.zeros((1, 25, 4))
    body_pos[:, 0] = [1.2, 0.1, 0.8]
    body_quat[:, 0] = quat
    isaac = [0, 6, 12, 1, 7, 13, 2, 8, 14, 19, 3, 9, 15, 20, 4, 10, 16, 21, 5, 11, 17, 22, 18, 23]
    npz = as_npz(fps=[50], joint_pos=joints[isaac][None, :], body_pos_w=body_pos, body_quat_w=body_quat)
    a, rate_a = load_motion(csv.getvalue())
    b, rate_b = load_motion(npz)
    assert (rate_a, rate_b) == (30, 50)
    expected = np.r_[body_pos[0, 0], quat, joints].reshape(1, 31)
    np.testing.assert_allclose(a, expected)
    np.testing.assert_allclose(b, expected)


@pytest.mark.parametrize("blob", [
    b"", b"1,2,3", b"PKbad", b",".join([b"0"] * 31), b",".join([b"nan"] * 31),
    as_npz(fps=[30], joint_pos=np.zeros((2, 23))), as_npz(fps=[-50]),
])
def test_invalid_motion(blob):
    with pytest.raises(ValueError):
        load_motion(blob)
