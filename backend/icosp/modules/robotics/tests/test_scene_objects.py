"""Exercise collision surfaces, movable props, triggers, and E1 controller layout."""
from math import tan, radians

import mujoco as mj
import numpy as np
import pytest
from pydantic import ValidationError

from icosp.modules.robotics.router import World
from icosp.modules.robotics.viewer import MODEL_PATH, Playback, PlaybackSpec
from icosp.modules.robotics.wheels import Command, WheelSession
from icosp.modules.robotics.tests.test_wheels import body


def world(objects):
    return dict(environment="custom", objects=objects, position=[0, 0, 0], yaw=0)


@pytest.mark.parametrize("objects", [
    [dict(kind="wall", radius=.5)], [dict(kind="box", mass=0)], [dict(kind="ball", friction=float("inf"))],
    [dict(kind="gate", length=1, opening=.95)], [dict(kind="stairs", steps=2.5)],
    [dict(kind="ramp", slope=46)], [dict(kind="goal", x=26)], [dict(kind="post", yaw=361)],
    [dict(kind="unknown")], [dict(kind="goal")] * 33,
])
def test_reject_invalid_scene_objects_on_both_apis(objects):
    with pytest.raises(ValidationError):
        World(name="invalid", **world(objects))
    with pytest.raises(ValidationError):
        PlaybackSpec(**world(objects))


def test_objects_share_legacy_box_budget_and_only_belong_to_custom_worlds():
    box = dict(x=0, y=0, length=1, width=1, height=1)
    with pytest.raises(ValidationError):
        PlaybackSpec(environment="custom", objects=[dict(kind="goal")], boxes=[box]*32)
    with pytest.raises(ValidationError):
        PlaybackSpec(environment="flat", objects=[dict(kind="ball")])


def test_physical_surface_profiles_and_gate_clearance():
    # Probe the real compiled collision geometry from above, including a 90° yaw.
    objects = [dict(kind=k, x=2*i+3, yaw=90) for i, k in
               enumerate(["wall", "gate", "post", "ramp", "step", "stairs", "box", "goal"])]
    sim = WheelSession("test", body(), world(objects))

    def height(x, y):
        dist = mj.mj_ray(sim.model, sim.data, [x, y, 6], [0, 0, -1], None, True, -1, None)
        return 6 - dist

    assert height(3, .8) == pytest.approx(1)
    assert height(3.2, 0) == pytest.approx(0)
    assert height(5, 0) == pytest.approx(1.9)
    # From inside the opening, the header underside is 1.8 m above the floor
    # and each post is 0.7 m from the centre along the rotated span.
    for direction, expected in [([0, 0, 1], 1.3), ([0, 1, 0], .7), ([0, -1, 0], .7)]:
        dist = mj.mj_ray(sim.model, sim.data, [5, 0, .5], direction, None, True, -1, None)
        assert dist == pytest.approx(expected)
    assert height(7, 0) == pytest.approx(1)
    assert height(7.16, 0) == pytest.approx(0)
    for y in (-.5, 0, .6):
        assert height(9, y) == pytest.approx((y + .75) * tan(radians(15)), abs=1e-6)
    assert height(11, 0) == pytest.approx(.15)
    for i in range(4):
        assert height(13, -.45+i*.3) == pytest.approx(.12*(i+1))
    assert height(15, 0) == pytest.approx(.5)
    assert height(17, 0) == pytest.approx(0)


@pytest.mark.parametrize("prop", [dict(kind="ball", radius=.2), dict(kind="box", movable=True,
                          length=.25, width=.2, height=.25)])
def test_four_wheels_push_prop_through_rotated_goal_and_reset(prop):
    objects = [dict(**prop, mass=.5, friction=.8, x=.5), dict(kind="goal", x=1, yaw=90, length=.35, width=.6)]
    sim = WheelSession("test", body(), world(objects))
    initial = sim.state()
    assert initial["goals"] == [dict(index=1, robot=False, objects=[])]
    states = [sim.step(Command(mode="forward")) for _ in range(55)]
    assert any(s["goals"][0]["objects"] == [0] for s in states)
    assert any(s["goals"][0]["robot"] for s in states)
    assert states[-1]["goals"] == initial["goals"]
    assert states[-1]["object_poses"][0]["pose"][0] > 1.5
    assert len(states[-1]["angles"]) == len(states[-1]["speeds"]) == 4
    sim.reset()
    assert sim.state() == initial


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="requires provisioned E1 model")
def test_e1_contact_and_object_state_are_independent_of_reference_overlay():
    objects = [dict(kind="ball", x=.2, y=.1, radius=.12), dict(kind="goal", length=.6, width=.6)]
    trajectory = np.zeros((12, 31))
    trajectory[:, 2:4] = [.85, 1]
    sim = Playback("owner", PlaybackSpec(**world(objects), mode="tracking"), trajectory, 30, None)
    ball = sim.model.geom("scene_object_0").id
    assert any(ball in pair and 0 not in pair for pair in sim.dynamics.contact.geom)
    states = sim.frames(0, 12)["frames"]
    assert states[0]["goals"] == [dict(index=1, robot=True, objects=[0])]
    assert states[-1]["object_poses"][0]["pose"][0] > .4
    assert states[-1]["goals"][0]["objects"] == []
    assert all(len(s["pose"]) == 25*7 and len(s["actual"]) == len(s["reference"]) == 24 for s in states)
    assert sim.frames(2, 3)["frames"] == states[2:5]
