from math import cos, radians, sin

import numpy as np
import pytest

from icosp.modules.robotics.wheels import BLOCKS, Command, WheelSession
from icosp.modules.robotics.wheel_spec import WHEELS, wheel_dimensions


def body():
    values = dict(length=.56, width=.32, height=.12, wheel_radius=.08, wheelbase=.42,
                  track=.43, mass=7, wheel_mass=.3)
    return dict(status="published", robot_type="wheeled",
                parameters={k: dict(value=v, source="manual", evidence="测试尺寸") for k, v in values.items()},
                joints=[dict(name=n, parent="base", axis="Y", lower=None, upper=None) for n in reversed(WHEELS)])


def sim(environment="flat", position=(2,3,0), yaw=37):
    return WheelSession("test", body(), dict(environment=environment, position=position, yaw=yaw))


def test_physical_pose_mass_axle_placement_and_reset():
    run = sim("obstacles", (2., 3., .1))
    initial = run.state()
    assert initial["pose"][:3] == pytest.approx([2, 3, .24])
    assert initial["yaw"] == pytest.approx(37)
    assert run.model.body_mass.tolist() == pytest.approx([0,7,.3,.3,.3,.3])
    assert run.model.nu == 4
    for i, name in enumerate(WHEELS):
        x = .21 if i < 2 else -.21
        y = .215 if i % 2 == 0 else -.215
        assert run.model.body(name + "_link").pos == pytest.approx([x,y,-.06])
        assert run.model.joint(name).axis == pytest.approx([0,1,0])
    assert len(run.geometry["blocks"]) == len(BLOCKS)
    run.step(Command(mode="forward"))
    run.reset()
    assert run.state() == initial


@pytest.mark.parametrize(("mode", "field", "sign"), [
    ("forward","travel",1), ("backward","travel",-1), ("left","yaw",1), ("right","yaw",-1)])
def test_contact_drive(mode, field, sign):
    run = sim(yaw=0)
    for _ in range(25):
        state = run.step(Command(mode=mode))
    assert sign * state[field] > (.5 if field == "travel" else 10)
    assert all(state["wheel_contacts"])


@pytest.mark.parametrize("wheel", range(4))
def test_independent_actuators(wheel):
    run = sim()
    for _ in range(10):
        state = run.step(Command(mode="wheel", wheel=wheel))
    assert run.data.ctrl.tolist() == [3 if i == wheel else 0 for i in range(4)]
    assert np.argmax(state["angles"]) == wheel


def test_goal_uses_initial_heading_and_stops_on_measured_position():
    run = sim(yaw=123)
    for _ in range(190):
        state = run.step(Command(mode="goal"))
        if state["goal_status"] != "running":
            break
    assert state["target"] == pytest.approx([2 + cos(radians(123)), 3 + sin(radians(123))])
    assert state["goal_status"] == "arrived"
    assert state["distance"] <= .02 and state["speed"] <= .025
    assert run.step(Command(mode="goal")) == state


def test_world_obstacle_prevents_goal_completion():
    run = sim("obstacles", (.55,0,0), yaw=0)
    for _ in range(190):
        state = run.step(Command(mode="goal"))
    assert state["goal_status"] == "timeout"
    assert state["distance"] > .1


@pytest.mark.parametrize("fault", ["axis", "parent", "lower", "offset", "missing", "nan", "track", "not_reviewed"])
def test_rejects_geometry_it_cannot_represent(fault):
    cfg = body()
    if fault in ("axis", "parent", "lower", "offset"):
        cfg["joints"][0][fault] = {"axis":"X", "parent":"other", "lower":0, "offset":[1,2,3]}[fault]
    elif fault == "missing":
        cfg["joints"].pop()
    elif fault == "nan":
        cfg["parameters"]["length"]["value"] = float("nan")
    elif fault == "track":
        cfg["parameters"]["track"]["value"] = .2
    else:
        cfg["parameters"]["wheel_mass"]["value"] = None
    with pytest.raises(ValueError):
        wheel_dimensions(cfg)
