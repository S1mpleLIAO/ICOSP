"""Legacy terrain and authored scene definitions shared by both robot runtimes."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .scene_objects import Coordinate, SceneObject, Span


Environment = Literal["flat", "obstacles", "custom"]

# Preset obstacle centre coordinates and half-extents in MuJoCo world space.
BLOCKS = [((1.35, 0.0, .10), (.12, .45, .10)), ((2.1, .35, .18), (.22, .30, .18))]


class TerrainBox(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: Coordinate
    y: Coordinate
    length: Span
    width: Span
    height: float = Field(ge=.05, le=5, allow_inf_nan=False)


class Terrain(BaseModel):
    environment: Environment
    boxes: list[TerrainBox] = Field(default_factory=list, max_length=32)
    objects: list[SceneObject] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def check_environment(self):
        if self.environment != "custom" and (self.boxes or self.objects):
            raise ValueError("只有自定义地形支持添加场景对象")
        if len(self.boxes) + len(self.objects) > 32:
            raise ValueError("每个场景最多支持 32 个对象")
        return self


def terrain_blocks(world):
    """Return (centre, half-extents) for collision and rendering in world space."""
    if world["environment"] == "obstacles":
        return BLOCKS
    if world["environment"] == "flat":
        return []
    return [((box["x"], box["y"], box["height"] / 2),
             (box["length"] / 2, box["width"] / 2, box["height"] / 2))
            for box in world.get("boxes", [])]


def display_blocks(blocks):
    return [dict(position=position, half_size=size) for position, size in blocks]
