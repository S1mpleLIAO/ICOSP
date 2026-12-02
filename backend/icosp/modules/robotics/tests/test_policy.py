from pathlib import Path

import mujoco as mj
import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper, numpy_helper

from icosp.modules.robotics.motion import load_motion
from icosp.modules.robotics.policy import MIMIC_ORDER, MJ_NAMES, inspect_policy, make_mimic_controller


ASSETS = Path("/research/ICOSP/data/robotics/e1")


def mimic_export():
    weight = np.zeros((645, 24), dtype=np.float32)
    weight[-129:-105] = np.eye(24, dtype=np.float32)  # route current reference joint positions to outputs
    graph = helper.make_graph(
        [helper.make_node("MatMul", ["obs", "weight"], ["actions"])], "mimic-test",
        [helper.make_tensor_value_info("obs", TensorProto.FLOAT, [1, 645])],
        [helper.make_tensor_value_info("actions", TensorProto.FLOAT, [1, 24])],
        [numpy_helper.from_array(weight, "weight")],
    )
    model = helper.make_model(graph, ir_version=8, opset_imports=[helper.make_opsetid("", 17)])
    meta = {"joint_names": ",".join(MJ_NAMES[i] for i in MIMIC_ORDER)}
    for key, value in [("default_joint_pos", 0), ("joint_stiffness", 50), ("joint_damping", 2), ("action_scale", 1)]:
        meta[key] = ",".join([str(value)] * 24)
    helper.set_model_props(model, meta)
    return model


def test_unsupported_and_invalid():
    with pytest.raises(ValueError):
        inspect_policy(b"broken")
    for kind in ("dynamic", "custom", "op", "external", "metadata"):
        model = mimic_export()
        if kind == "dynamic":
            model.graph.input[0].type.tensor_type.shape.dim[0].dim_param = "N"
        elif kind == "custom":
            model.graph.node[0].domain = "example"
        elif kind == "op":
            model.graph.node[0].op_type = "Loop"
        elif kind == "external":
            model.graph.initializer[0].data_location = TensorProto.EXTERNAL
        else:
            del model.metadata_props[:]
        report = inspect_policy(model.SerializeToString())
        assert not report["compatible"] and report["compatibility"]


@pytest.mark.skipif(not (ASSETS / "mjcf/e1_24dof.xml").is_file(), reason="requires provisioned E1 model")
def test_mimic_routes_reference_in_official_isaac_order():
    model = mj.MjModel.from_xml_path(str(ASSETS / "mjcf/e1_24dof.xml"))
    traj, rate = load_motion((ASSETS / "dance1.csv").read_bytes())
    blob = mimic_export().SerializeToString()
    assert inspect_policy(blob)["profile"] == "mimic"
    ctrl = make_mimic_controller(blob, model, traj, rate)
    data = mj.MjData(model)
    data.qpos[:] = traj[0]
    ctrl.initialize(data)
    np.testing.assert_allclose(ctrl(data, 0), traj[0, 7:], atol=2e-7)
    assert np.all(ctrl.history[-1, 48:54] == pytest.approx([1, 0, 0, 1, 0, 0], abs=1e-6))
    np.testing.assert_allclose(ctrl(data, 42), traj[42, 7:], atol=2e-7)


@pytest.mark.skipif(not (ASSETS / "policy_walk.onnx").is_file(), reason="requires pinned Noetix SDK policy")
def test_sdk_walk_onnx_closes_loop_in_mujoco():
    blob = (ASSETS / "policy_walk.onnx").read_bytes()
    report = inspect_policy(blob)
    assert report["profile"] == "walk"
    assert report["inputs"] == [{"name": "obs", "shape": [1, 225]}]
    model = mj.MjModel.from_xml_path(str(ASSETS / "mjcf/e1_24dof.xml"))
    traj, rate = load_motion((ASSETS / "dance1.npz").read_bytes())
    ctrl = make_mimic_controller(blob, model, traj, rate)
    data = mj.MjData(model)
    data.qpos[:] = traj[0]
    ctrl.initialize(data)
    ticks = round(0.02 / model.opt.timestep)
    targets = []
    for i in range(ticks * 100):
        if i % ticks == 0:
            target = ctrl(data, i // ticks)
            targets.append(target[:12])
        data.ctrl[:] = np.clip(ctrl.kp * (target - data.qpos[7:]) - ctrl.kd * data.qvel[6:],
                               *model.jnt_actfrcrange[1:].T)
        mj.mj_step(model, data)
    assert data.time == pytest.approx(2)
    assert np.isfinite(data.qpos).all() and data.qpos[2] > 0.6
    assert np.ptp(targets, axis=0).max() > 0.05
    assert np.linalg.norm(data.qpos[7:19] - ctrl.stance[:12]) > 0.05
