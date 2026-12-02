import mujoco as mj
import numpy as np
import pytest
from pydantic import ValidationError

from icosp.modules.robotics.router import World
from icosp.modules.robotics.terrain import BLOCKS, terrain_blocks
from icosp.modules.robotics.viewer import MODEL_PATH, Playback, PlaybackSpec
from icosp.modules.robotics.wheels import make_model


BOX = dict(x=.6, y=0, length=.12, width=1.6, height=.6)
DIMS = dict(length=.56, width=.32, height=.12, wheel_radius=.08, wheelbase=.42,
            track=.43, mass=7, wheel_mass=.3)


def world(environment="custom", boxes=None):
    spec = dict(name="试验地形", environment=environment, position=[0, 0, 0], yaw=0)
    if boxes is not None:
        spec["boxes"] = boxes
    return World.model_validate(spec).model_dump()


@pytest.mark.parametrize("change", [
    {"x": 25.001}, {"y": -25.001}, {"length": .049}, {"width": 10.001}, {"height": 5.001},
    {"height": float("nan")}, {"length": float("inf")}, {"z": 1}
])
def test_box_fields_are_bounded_on_both_entry_points(change):
    box = dict(BOX, **change)
    with pytest.raises(ValidationError):
        world(boxes=[box])
    with pytest.raises(ValidationError):
        PlaybackSpec(environment="custom", boxes=[box])


def test_terrain_limits_and_presets():
    boundary = dict(x=25, y=-25, length=.05, width=10, height=5)
    assert len(terrain_blocks(world(boxes=[boundary] * 32))) == 32
    for environment, boxes in (("custom", [BOX] * 33), ("flat", [BOX]), ("obstacles", [BOX])):
        with pytest.raises(ValidationError):
            world(environment, boxes)
    assert terrain_blocks(world("flat")) == terrain_blocks(world()) == []
    assert terrain_blocks(world("obstacles")) == BLOCKS


def test_wheels_hit_the_visible_custom_wall():
    model, geometry = make_model(DIMS, world(boxes=[BOX]))
    wall = model.geom("obstacle_0")
    assert geometry["blocks"] == [dict(position=(.6, 0, .3), half_size=(.06, .8, .3))]
    np.testing.assert_allclose(wall.pos, geometry["blocks"][0]["position"])
    np.testing.assert_allclose(wall.size, geometry["blocks"][0]["half_size"])
    data = mj.MjData(model)
    data.ctrl[:] = 5.
    hit = False
    for _ in range(120):
        mj.mj_step(model, data, nstep=10)
        hit |= wall.id in data.contact.geom
    assert hit and data.qpos[0] < BOX["x"]


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="requires provisioned E1 model")
def test_e1_custom_terrain_has_contact_at_world_coordinates():
    spec = PlaybackSpec(mode="tracking", environment="custom", boxes=[
        dict(x=2, y=3, length=1, width=1, height=.5)])
    trajectory = np.zeros((3, 31))
    trajectory[:, :4] = [2, 3, .85, 1]
    run = Playback("author", spec, trajectory, 30, None)
    block = run.model.geom("terrain_0")
    np.testing.assert_allclose(block.pos, [2, 3, .25])
    np.testing.assert_allclose(block.size, [.5, .5, .25])
    assert block.id in run.dynamics.contact.geom
    assert run.frames(0, 3)["computed"] == 2
