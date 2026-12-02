"""E1 Lab sim2sim walking and motion-tracking observation contracts."""
from math import atan2, cos, prod, sin

import mujoco as mj
import numpy as np
import onnx
import onnxruntime as ort
from google.protobuf.message import DecodeError

from .motion import ISAAC_TO_MUJOCO


LEG_JOINTS = ["hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle_pitch", "ankle_roll"]
ARM_JOINTS = ["shoulder_pitch", "shoulder_roll", "shoulder_yaw", "elbow_pitch", "elbow_yaw"]
MJ_NAMES = (
    [f"{side}_leg_{part}_joint" for side in ("l", "r") for part in LEG_JOINTS]
    + ["waist_yaw_joint", "waist_roll_joint"]
    + [f"{side}_arm_{part}_joint" for side in ("l", "r") for part in ARM_JOINTS]
)
WALK_ORDER = np.array([j for i in range(6) for j in (i, i + 6)])
MIMIC_ORDER = np.argsort(ISAAC_TO_MUJOCO)
ACTIVATIONS = {"Identity", "Relu", "Elu", "LeakyRelu", "Tanh", "Sigmoid"}
ELEMENTWISE = {"Add", "Sub", "Mul", "Div"}
FLOAT = onnx.TensorProto.FLOAT


def _describe(value):
    tensor = value.type.tensor_type
    shape = [d.dim_value if d.HasField("dim_value") else d.dim_param[:64] or None for d in tensor.shape.dim[:8]]
    return {"name": value.name[:128], "shape": shape}


def _validate_graph(model, width, outputs):
    """Admit only a bounded, single-row, feed-forward float MLP."""
    graph = model.graph
    if (model.functions or model.training_info or graph.sparse_initializer or len(graph.initializer) > 128
            or not 1 <= len(graph.node) <= 64 or len(graph.value_info) > 256):
        raise ValueError("仅支持不超过 64 层的静态全连接网络")
    if len(model.opset_import) != 1 or model.opset_import[0].domain or not 9 <= model.opset_import[0].version <= 22:
        raise ValueError("仅支持标准 ONNX 算子集 9–22")
    if any(t.type.tensor_type.elem_type != FLOAT for t in [graph.input[0], graph.output[0]]):
        raise ValueError("输入输出必须是 float32")
    weights = {}
    for tensor in graph.initializer:
        shape = tuple(tensor.dims)
        if (tensor.data_type != FLOAT or len(shape) > 2 or any(d < 1 or d > 2048 for d in shape)
                or tensor.data_location or tensor.external_data or tensor.HasField("segment")):
            raise ValueError("权重必须是内嵌、静态且尺寸受限的 float32 数组")
        count = prod(shape)
        if (len(tensor.raw_data) != count * 4 if tensor.raw_data else len(tensor.float_data) != count):
            raise ValueError("ONNX 权重长度不匹配")
        if not np.isfinite(onnx.numpy_helper.to_array(tensor)).all():
            raise ValueError("ONNX 权重包含非有限数值")
        weights[tensor.name] = shape

    live = graph.input[0].name
    cost = 0
    for node in graph.node:
        if node.domain or len(node.output) != 1 or len(node.attribute) > 5:
            raise ValueError("仅支持单输出标准全连接网络算子")
        op = node.op_type
        if op not in ACTIVATIONS | ELEMENTWISE | {"Gemm", "MatMul"}:
            raise ValueError(f"当前执行器不支持算子 {op[:64]}")
        if any(a.type not in (onnx.AttributeProto.FLOAT, onnx.AttributeProto.INT) for a in node.attribute):
            raise ValueError("不支持含张量或子图的算子属性")
        if not node.input or node.input[0] != live:
            raise ValueError("仅支持依次执行的全连接网络")
        operands = [weights.get(key) for key in node.input[1:]]
        if op in {"Gemm", "MatMul"}:
            if not operands or operands[0] is None or len(operands[0]) != 2:
                raise ValueError("全连接层需要二维常量权重")
            attr = {a.name: onnx.helper.get_attribute_value(a) for a in node.attribute}
            if attr.get("transA", 0) or attr.get("transB", 0) not in (0, 1):
                raise ValueError("不支持该矩阵转置方式")
            k, n = operands[0][::-1] if attr.get("transB") else operands[0]
            if k != width or (len(operands) > 1 and operands[1] not in [(), (n,), (1, n)]):
                raise ValueError("全连接层宽度不匹配")
            cost += k * n
            width = n
        elif op in ELEMENTWISE:
            if len(operands) != 1 or operands[0] not in [(), (1,), (width,), (1, width)]:
                raise ValueError("逐元素运算仅支持与当前层匹配的常量")
        elif operands:
            raise ValueError("激活层需要单一输入")
        live = node.output[0]
    if cost > 8_000_000 or live != graph.output[0].name or width != outputs:
        raise ValueError("网络计算量超出上限或输出尺寸不匹配")
    try:
        onnx.checker.check_model(model, full_check=True)
    except (onnx.checker.ValidationError, onnx.shape_inference.InferenceError) as exc:
        raise ValueError("ONNX 图结构校验失败") from exc


def _load(blob):
    if not blob or len(blob) > 32 * 1024 * 1024:
        raise ValueError("策略文件为空或超过 32 MiB")
    try:
        model = onnx.load_model_from_string(blob)
    except (DecodeError, ValueError) as exc:
        raise ValueError("无法读取 ONNX 文件") from exc
    if not model.HasField("graph") or not model.ir_version:
        raise ValueError("ONNX 文件缺少模型图")
    return model


def _profile(model):
    graph = model.graph
    if len(graph.input) != 1 or len(graph.output) != 1:
        raise ValueError("E1 策略需要一个观测输入和一个动作输出")
    obs, actions = _describe(graph.input[0])["shape"], _describe(graph.output[0])["shape"]
    if (obs, actions) == ([1, 225], [1, 12]):
        name, order = "walk", WALK_ORDER
    elif (obs, actions) == ([1, 645], [1, 24]):
        name, order = "mimic", MIMIC_ORDER
    else:
        raise ValueError("E1 支持五帧历史的步行 [1,225]→[1,12] 或动作跟随 [1,645]→[1,24] 策略")
    _validate_graph(model, obs[1], actions[1])
    if len(model.metadata_props) > 64 or any(len(m.value) > 16384 for m in model.metadata_props):
        raise ValueError("ONNX 策略元数据超过大小上限")
    meta = {m.key: m.value for m in model.metadata_props}
    names = [s.strip() for s in meta.get("joint_names", "").split(",")]
    if names != [MJ_NAMES[i] for i in order]:
        raise ValueError("缺少官方 joint_names 元数据或 E1 关节顺序不匹配")
    vectors = {}
    for key, lo, hi in [("default_joint_pos", -6.3, 6.3), ("action_scale", 0, 10),
                        ("joint_stiffness", 0, 2000), ("joint_damping", 0, 100)]:
        try:
            values = np.array([float(v) for v in meta.get(key, "").split(",")])
        except ValueError as exc:
            raise ValueError(f"策略元数据 {key} 需要数值列表") from exc
        if values.shape != (len(order),) or not np.all((lo <= values) & (values <= hi)):
            raise ValueError(f"策略元数据 {key} 的关节数或数值无效")
        vectors[key] = values
    return name, order, vectors


def inspect_policy(blob: bytes) -> dict:
    model = _load(blob)
    result = {"inputs": [_describe(v) for v in model.graph.input[:16]],
              "outputs": [_describe(v) for v in model.graph.output[:16]], "compatible": False}
    try:
        name, _, _ = _profile(model)
    except ValueError as exc:
        return {**result, "compatibility": str(exc)}
    text = "E1 双腿策略 · 12 关节 · 速度指令 0.3 m/s" if name == "walk" else "E1 全身动作跟随 · 24 关节"
    return {**result, "compatible": True, "compatibility": text, "profile": name}


def _rotation(quat):
    out = np.empty(9)
    mj.mju_quat2Mat(out, quat)
    return out.reshape(3, 3)


def _yaw(rotation):
    theta = atan2(rotation[1, 0], rotation[0, 0])
    c, s = cos(theta), sin(theta)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


class E1Controller:
    def __init__(self, blob, model, trajectory, fps):
        policy = _load(blob)
        self.profile, self.order, meta = _profile(policy)
        if [model.joint(i).name for i in range(1, min(25, model.njnt))] != MJ_NAMES:
            raise ValueError("仿真模型关节顺序与 E1 策略不匹配")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        try:
            self.session = ort.InferenceSession(blob, sess_options=opts, providers=["CPUExecutionProvider"])
        except Exception as exc:
            raise ValueError("ONNX Runtime 无法初始化此策略") from exc
        self.input = policy.graph.input[0].name
        self.model, self.trajectory, self.fps = model, trajectory, fps
        self.default = meta["default_joint_pos"]
        self.scale = meta["action_scale"]
        self.stance = np.zeros(24)
        self.stance[[15, 20]] = [0.262, -0.262]
        self.stance[self.order] = self.default
        self.kp = np.full(24, 35.)
        self.kd = np.full(24, 2.)
        self.kp[self.order] = meta["joint_stiffness"]
        self.kd[self.order] = meta["joint_damping"]
        self.action = np.zeros(len(self.order))
        self.history = np.zeros((5, 45 if self.profile == "walk" else 129), dtype=np.float32)
        self.command_velocity = (0.3, 0., 0.) if self.profile == "walk" else None
        self.alignment = None
        if self.profile == "mimic":
            self.ref_data = mj.MjData(model)
            self.anchor = model.body("waist_roll_link").id
            self.ref_vel = (np.gradient(trajectory[:, 7:], axis=0) * fps if len(trajectory) > 1
                            else np.zeros((1, 24)))

    def initialize(self, data):
        if self.profile == "walk":
            # Start the locomotion policy upright at the selected origin and heading.
            yaw = _yaw(_rotation(data.qpos[3:7]))
            mj.mju_mat2Quat(data.qpos[3:7], yaw.ravel())
            data.qpos[7:31] = self.stance
        mj.mj_forward(self.model, data)

    def __call__(self, data, frame_index):
        angular = data.sensor("angular-velocity").data
        if self.profile == "walk":
            gravity = -_rotation(data.sensor("orientation").data)[2]
            prefix = [self.command_velocity, angular, gravity]
        else:
            ref = self.trajectory[frame_index]
            self.ref_data.qpos[:31] = ref
            mj.mj_kinematics(self.model, self.ref_data)
            current = data.xmat[self.anchor].reshape(3, 3)
            desired = self.ref_data.xmat[self.anchor].reshape(3, 3)
            if self.alignment is None:
                self.alignment = _yaw(current) @ _yaw(desired).T
            relative = current.T @ self.alignment @ desired
            prefix = [ref[7:][self.order], self.ref_vel[frame_index, self.order], relative[:, :2].ravel(), angular]
        self.history[:-1] = self.history[1:]
        self.history[-1] = np.concatenate([*prefix, data.qpos[7:31][self.order] - self.default,
                                           data.qvel[6:30][self.order], self.action])
        action = self.session.run(None, {self.input: self.history.reshape(1, -1)})[0][0]
        if not np.isfinite(action).all():
            raise ValueError("ONNX 策略产生了非有限动作")
        self.action = np.clip(action, -18., 18.)
        target = self.stance.copy()
        target[self.order] = self.default + self.action * self.scale
        return target


def make_mimic_controller(blob, model, trajectory, fps):
    return E1Controller(blob, model, trajectory, fps)
