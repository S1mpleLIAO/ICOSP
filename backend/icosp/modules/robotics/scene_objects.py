"""Authored warehouse objects, in metres and degrees around world Z."""
from math import cos, radians, sin, tan
from typing import Annotated, Literal

import mujoco as mj
from pydantic import BaseModel, ConfigDict, Field, model_validator


Coordinate = Annotated[float, Field(ge=-25, le=25, allow_inf_nan=False)]
Span = Annotated[float, Field(ge=.05, le=10, allow_inf_nan=False)]
Height = Annotated[float, Field(ge=.05, le=5, allow_inf_nan=False)]
Radius = Annotated[float, Field(ge=.05, le=2, allow_inf_nan=False)]
Mass = Annotated[float, Field(ge=.05, le=100, allow_inf_nan=False)]
Friction = Annotated[float, Field(ge=.05, le=2, allow_inf_nan=False)]


class Placement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: Coordinate = 0
    y: Coordinate = 0
    yaw: float = Field(default=0, ge=-360, le=360, allow_inf_nan=False)


class Wall(Placement):
    kind: Literal["wall"]
    length: Span = 2
    width: Span = .15
    height: Height = 1


class Post(Placement):
    kind: Literal["post"]
    radius: Radius = .15
    height: Height = 1


class Gate(Placement):
    kind: Literal["gate"]
    length: Span = 2
    width: Span = .25
    height: Height = 1.8
    opening: float = Field(default=1.4, ge=.05, le=9.9, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_posts(self):
        if round(self.length - self.opening, 12) < .1:
            raise ValueError("门洞两侧的立柱各需至少 0.05 米宽")
        return self


class Box(Placement):
    kind: Literal["box"]
    length: Span = .5
    width: Span = .5
    height: Height = .5
    movable: bool = False
    mass: Mass = 2
    friction: Friction = .8


class Ramp(Placement):
    kind: Literal["ramp"]
    length: Span = 1.5
    width: Span = 1
    slope: float = Field(default=15, ge=1, le=45, allow_inf_nan=False)


class Step(Placement):
    kind: Literal["step"]
    length: Span = .6
    width: Span = 1
    height: Height = .15


class Stairs(Placement):
    kind: Literal["stairs"]
    width: Span = 1
    steps: int = Field(default=4, ge=2, le=12)
    rise: float = Field(default=.12, ge=.025, le=.5, allow_inf_nan=False)
    tread: float = Field(default=.3, ge=.1, le=1, allow_inf_nan=False)


class Ball(Placement):
    kind: Literal["ball"]
    radius: Radius = .2
    mass: Mass = 1
    friction: Friction = .8


class Goal(Placement):
    kind: Literal["goal"]
    length: Span = 1
    width: Span = 1

    def contains(self, position):
        dx, dy = position[0] - self.x, position[1] - self.y
        angle = radians(self.yaw)
        c, s = cos(angle), sin(angle)
        return bool(abs(c * dx + s * dy) <= self.length / 2
                    and abs(-s * dx + c * dy) <= self.width / 2)


SceneObject = Annotated[Wall | Post | Gate | Box | Ramp | Step | Stairs | Ball | Goal,
                        Field(discriminator="kind")]


def is_dynamic(obj):
    return isinstance(obj, Ball) or isinstance(obj, Box) and obj.movable


def add_objects(spec, objects):
    """Append after the robot, keeping all robot joint and body indices stable."""
    for index, obj in enumerate(objects):
        if isinstance(obj, Goal):
            continue  # A planar trigger has no contact geometry.
        name = f"scene_object_{index}"
        half_angle = radians(obj.yaw) / 2
        z = 0
        if isinstance(obj, Ball):
            z = obj.radius
        elif isinstance(obj, Box) and obj.movable:
            z = obj.height / 2
        body = spec.worldbody.add_body(name=name, pos=[obj.x, obj.y, z],
                                       quat=[cos(half_angle), 0, 0, sin(half_angle)])
        if is_dynamic(obj):
            body.add_freejoint()
        surface = {}
        if isinstance(obj, (Box, Ball)):
            surface = dict(mass=obj.mass, friction=[obj.friction, .005, .0001], priority=1)
        if isinstance(obj, Ball):
            body.add_geom(name=name, type=mj.mjtGeom.mjGEOM_SPHERE, size=[obj.radius], **surface)
        elif isinstance(obj, Post):
            body.add_geom(name=name, type=mj.mjtGeom.mjGEOM_CYLINDER, pos=[0, 0, obj.height/2],
                          size=[obj.radius, obj.height/2])
        elif isinstance(obj, Ramp):
            x, y = obj.length/2, obj.width/2
            h = obj.length * tan(radians(obj.slope))
            # MuJoCo builds the convex hull of these six prism vertices.
            spec.add_mesh(name=name, uservert=[-x,-y,0, -x,y,0, x,-y,0, x,y,0, x,-y,h, x,y,h])
            body.add_geom(name=name, type=mj.mjtGeom.mjGEOM_MESH, meshname=name)
        elif isinstance(obj, Gate):
            width = (obj.length - obj.opening) / 2
            for side in (-1, 1):
                body.add_geom(name=f"{name}_{side}", type=mj.mjtGeom.mjGEOM_BOX,
                              pos=[side * (obj.opening + width)/2, 0, obj.height/2],
                              size=[width/2, obj.width/2, obj.height/2])
            body.add_geom(name=f"{name}_lintel", type=mj.mjtGeom.mjGEOM_BOX,
                          pos=[0, 0, obj.height + .05], size=[obj.length/2, obj.width/2, .05])
        elif isinstance(obj, Stairs):
            for stair in range(obj.steps):
                x = (stair + .5 - obj.steps/2) * obj.tread
                h = (stair + 1) * obj.rise
                body.add_geom(name=f"{name}_{stair}", type=mj.mjtGeom.mjGEOM_BOX,
                              pos=[x, 0, h/2], size=[obj.tread/2, obj.width/2, h/2])
        else:
            body.add_geom(name=name, type=mj.mjtGeom.mjGEOM_BOX, pos=[0, 0, obj.height/2-z],
                          size=[obj.length/2, obj.width/2, obj.height/2], **surface)


class SceneState:
    def __init__(self, model, objects):
        self.dynamic = [(i, model.body(f"scene_object_{i}").id) for i, obj in enumerate(objects)
                        if is_dynamic(obj)]
        self.goals = [(i, obj)
                      for i, obj in enumerate(objects) if isinstance(obj, Goal)]

    def sample(self, data):
        poses = [dict(index=i, pose=[*data.xpos[body].tolist(), *data.xquat[body].tolist()])
                 for i, body in self.dynamic]
        goals = []
        for index, goal in self.goals:
            goals.append(dict(index=index, robot=goal.contains(data.qpos),
                              objects=[p["index"] for p in poses if goal.contains(p["pose"])]))
        return dict(object_poses=poses, goals=goals)
