"""Read Noetix E1 motion formats into MuJoCo qpos (metres, wxyz, radians)."""
from io import BytesIO
from math import prod
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

import numpy as np
from numpy.lib import format as npy


CSV_FPS = 30
# Measured against the paired IsaacLab base_link poses in dance1.npz.
CSV_ROOT_HEIGHT_OFFSET = 0.0975
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_FRAMES = 120_000
# Indices of the 24 MJCF joints in upstream sim2sim_mimic.py's IsaacLab order.
# Legs (left, right), waist, arms (left, right), each from proximal to distal.
ISAAC_TO_MUJOCO = [
    0, 3, 6, 10, 14, 18, 1, 4, 7, 11, 15, 19, 2, 5,
    8, 12, 16, 20, 22, 9, 13, 17, 21, 23,
]


def _read_csv(blob: bytes) -> tuple[np.ndarray, float]:
    stream = BytesIO(blob.removeprefix(b"\xef\xbb\xbf"))
    count = 0
    for row in stream:
        if row.isspace():
            continue
        count += 1
        if len(row) > 4096 or row.count(b",") != 30:
            raise ValueError(f"CSV 第 {count} 帧需要 31 个数值")
        if count > MAX_FRAMES:
            raise ValueError("CSV 帧数超过上限")
    if not count:
        raise ValueError("CSV 缺少动作帧")
    stream.seek(0)
    try:
        qpos = np.loadtxt(stream, delimiter=",", comments=None, ndmin=2)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("CSV 包含无法读取的数值") from exc
    qpos[:, 3:7] = qpos[:, [6, 3, 4, 5]]
    qpos[:, 2] -= CSV_ROOT_HEIGHT_OFFSET
    return qpos, float(CSV_FPS)


def _numeric_array(archive: ZipFile, name: str, shape_tail: tuple | None) -> np.ndarray:
    """Bound the declared shape and payload before NumPy allocates the array."""
    info = archive.getinfo(name + ".npy")
    if info.file_size > MAX_INPUT_BYTES:
        raise ValueError("NPZ 数组超过大小上限")
    with archive.open(info) as stream:
        version = npy.read_magic(stream)
        if version == (1, 0):
            shape, _, dtype = npy.read_array_header_1_0(stream)
        elif version == (2, 0):
            shape, _, dtype = npy.read_array_header_2_0(stream)
        else:
            raise ValueError("NPZ 包含不支持的 NPY 版本")
        if dtype.kind not in "fiu" or dtype.itemsize > 8:
            raise ValueError(f"NPZ 的 {name} 需要实数数组")
        if shape_tail is None:
            valid = shape in ((), (1,))
        else:
            valid = len(shape) == len(shape_tail) + 1 and 1 <= shape[0] <= MAX_FRAMES and shape[1:] == shape_tail
        if not valid or prod(shape) * dtype.itemsize != info.file_size - stream.tell():
            raise ValueError(f"NPZ 的 {name} 数组形状或长度无效")
    with archive.open(info) as stream:
        return npy.read_array(stream, allow_pickle=False)


def _read_npz(blob: bytes) -> tuple[np.ndarray, float]:
    try:
        with ZipFile(BytesIO(blob)) as archive:
            names = archive.namelist()
            if len(names) > 64 or len(set(names)) != len(names):
                raise ValueError("NPZ 包含过多或重复的数组")
            fps = float(_numeric_array(archive, "fps", None).item())
            if not np.isfinite(fps) or not 0 < fps <= 1000:
                raise ValueError("NPZ 帧率必须在 0 至 1000 Hz 之间")
            joints = _numeric_array(archive, "joint_pos", (24,))
            position = _numeric_array(archive, "body_pos_w", (25, 3))[:, 0]
            orientation = _numeric_array(archive, "body_quat_w", (25, 4))[:, 0]
            if not len(position) == len(orientation) == len(joints):
                raise ValueError("NPZ 的关节和本体帧数不一致")
            qpos = np.empty((len(joints), 31), dtype=np.float64)
            qpos[:, :3] = position
            qpos[:, 3:7] = orientation
            qpos[:, 7:] = joints[:, ISAAC_TO_MUJOCO]
    except (BadZipFile, EOFError, KeyError, OSError, RuntimeError, ZlibError) as exc:
        raise ValueError("NPZ 文件损坏或缺少 E1 动作数组") from exc
    return qpos, fps


def load_motion(blob: bytes) -> tuple[np.ndarray, float]:
    """Return a contiguous (frames, 31) E1 replay trajectory and native fps."""
    if not blob or len(blob) > MAX_INPUT_BYTES:
        raise ValueError("动作文件为空或超过 64 MiB")
    qpos, fps = _read_npz(blob) if blob.startswith(b"PK") else _read_csv(blob)
    if not np.isfinite(qpos).all():
        raise ValueError("动作数据包含非有限数值")
    quats = qpos[:, 3:7]
    if np.max(np.abs(quats)) > 2:
        raise ValueError("根节点四元数无效")
    norms = np.linalg.norm(quats, axis=1)
    if np.any(np.abs(norms - 1) > 0.1):
        raise ValueError("根节点需要单位四元数")
    quats /= norms[:, None]
    return qpos, fps
