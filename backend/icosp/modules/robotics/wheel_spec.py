"""Geometry supported by the four-wheel primitive chassis (metres and kilograms)."""
from math import isfinite

WHEELS = ("front_left_wheel", "front_right_wheel", "rear_left_wheel", "rear_right_wheel")
BOUNDS = {
    "length": (.04, 5), "width": (.02, 4), "height": (.01, 3),
    "wheel_radius": (.01, 1), "wheelbase": (.025, 5), "track": (.025, 5),
    "mass": (.05, 1000), "wheel_mass": (.005, 100),
}


def wheel_dimensions(config):
    """Extract SI parameters only after checking the complete supported topology."""
    if config.get("robot_type") != "wheeled":
        raise ValueError("当前物理模型需要四轮差速底盘")
    joints = config.get("joints") or []
    if len(joints) != 4 or {j.get("name") for j in joints} != set(WHEELS):
        raise ValueError("四个轮关节应分别命名为 " + "、".join(WHEELS))
    for joint in joints:
        if (joint.get("parent") != "base" or joint.get("axis") != "Y" or
                joint.get("lower") is not None or joint.get("upper") is not None):
            raise ValueError(f"{joint['name']} 必须直接连接 base，沿局部 Y 轴连续转动，两端限位应留空")
        if any(key in joint for key in ("offset", "origin", "position", "xyz")):
            raise ValueError("此底盘根据轴距和轮距确定安装位置，无法加载自定义关节偏移")
    dimensions = {}
    for key, (low, high) in BOUNDS.items():
        param = (config.get("parameters") or {}).get(key)
        value = param.get("value") if isinstance(param, dict) else None
        if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
            raise ValueError(f"物理模型参数 {key} 的有效范围为 {low}–{high}（m 或 kg）")
        dimensions[key] = float(value)
    if dimensions["track"] <= dimensions["width"]:
        raise ValueError("外置车轮的轮距必须大于底盘宽度")
    if dimensions["wheelbase"] <= 2 * dimensions["wheel_radius"]:
        raise ValueError("轴距必须大于轮子直径，避免同侧车轮相交")
    return dimensions
