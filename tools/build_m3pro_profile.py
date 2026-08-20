#!/usr/bin/env python3
"""Generate compact left-profile M3 Pro artwork from the canonical URDF/STLs."""
from __future__ import annotations

import argparse
import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_URDF = Path.home() / "M3Pro_ws/src/M3Pro/urdf/m3pro.urdf"
DEFAULT_OUTPUT = ROOT / "assets/m3pro-profile"
PIXELS_PER_METER = 1800
MAX_TRIANGLES = 18000
EXCLUDED = {"Camera.STL", "arm_base_Link.STL"}
DYNAMIC_LINKS = {
    "arm1", "arm2", "arm3", "arm4", "arm5", "camera_link", "Gripping",
    "rlink1", "rlink2", "rlink3", "llink1", "llink2", "llink3",
}


def rgba(value: str) -> tuple[int, int, int, int]:
    channels = [float(channel) for channel in value.split()]
    return tuple(round(max(0, min(1, channel)) * 255) for channel in channels[:4])  # type: ignore[return-value]


def read_stl(path: Path) -> np.ndarray:
    raw = path.read_bytes()
    if len(raw) >= 84:
        count = struct.unpack_from("<I", raw, 80)[0]
        if 84 + count * 50 == len(raw):
            data = np.frombuffer(raw, dtype=np.dtype([("normal", "<f4", 3), ("points", "<f4", 9), ("attribute", "<u2")]), offset=84, count=count)
            return data["points"].reshape((-1, 3, 3)).astype(np.float32)
    vertices = []
    for line in raw.decode("utf-8", errors="ignore").splitlines():
        words = line.split()
        if len(words) == 4 and words[0] == "vertex":
            vertices.append([float(value) for value in words[1:]])
    if not vertices or len(vertices) % 3:
        raise ValueError(f"Unsupported STL: {path}")
    return np.asarray(vertices, dtype=np.float32).reshape((-1, 3, 3))


def render_profile(triangles: np.ndarray, color: tuple[int, int, int, int]) -> tuple[Image.Image, dict[str, float]]:
    if len(triangles) > MAX_TRIANGLES:
        triangles = triangles[np.linspace(0, len(triangles) - 1, MAX_TRIANGLES, dtype=np.int32)]
    x = triangles[:, :, 0]
    z = triangles[:, :, 2]
    min_x, max_x = float(x.min()), float(x.max())
    min_z, max_z = float(z.min()), float(z.max())
    pad = 6
    width = max(2, round((max_x - min_x) * PIXELS_PER_METER) + pad * 2)
    height = max(2, round((max_z - min_z) * PIXELS_PER_METER) + pad * 2)
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image, "RGBA")
    # Looking from the robot's left: x is horizontal, z vertical, and depth
    # sorting/shading follow the mesh's y axis. This keeps the real panels,
    # link cut-outs and wheel rollers instead of substituting generic shapes.
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    normals[lengths > 0] /= lengths[lengths > 0, None]
    light = np.asarray((0.35, -0.72, 0.60), dtype=np.float32)
    light /= np.linalg.norm(light)
    shade = np.clip(0.32 + 0.68 * np.abs(normals @ light), 0.22, 1.0)
    order = np.argsort(triangles[:, :, 1].mean(axis=1))
    for index in order:
        points = [
            (round((point[0] - min_x) * PIXELS_PER_METER) + pad,
             round((max_z - point[2]) * PIXELS_PER_METER) + pad)
            for point in triangles[index]
        ]
        factor = float(shade[index])
        fill = (round(color[0] * factor), round(color[1] * factor), round(color[2] * factor), color[3])
        draw.polygon(points, fill=fill)
    return image, {
        "min_x": min_x, "max_x": max_x, "min_z": min_z, "max_z": max_z,
        "origin_x_px": -min_x * PIXELS_PER_METER + pad,
        "origin_y_px": max_z * PIXELS_PER_METER + pad,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--urdf", type=Path, default=DEFAULT_URDF)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    root = ET.parse(args.urdf).getroot()
    mesh_dir = args.urdf.parent.parent / "meshes"
    args.output.mkdir(parents=True, exist_ok=True)
    visuals, joints = [], []
    for link in root.findall("link"):
        visual = link.find("visual")
        mesh = visual.find("geometry/mesh") if visual is not None else None
        if mesh is None or not mesh.get("filename"):
            continue
        mesh_name = Path(mesh.get("filename")).name
        if mesh_name in EXCLUDED:
            continue
        material = visual.find("material/color")
        color = rgba(material.get("rgba") if material is not None else "0.75 0.75 0.75 1")
        triangles = read_stl(mesh_dir / mesh_name)
        art, metrics = render_profile(triangles, color)
        link_name = link.get("name")
        if link_name not in DYNAMIC_LINKS:
            continue
        filename = f"{link_name}.png"
        art.save(args.output / filename, optimize=True)
        visuals.append({"link": link_name, "mesh": mesh_name, "asset": filename, "rgba": color, **metrics})
    for joint in root.findall("joint"):
        origin = joint.find("origin")
        mimic = joint.find("mimic")
        joints.append({
            "name": joint.get("name"), "parent": joint.find("parent").get("link"), "child": joint.find("child").get("link"),
            "type": joint.get("type"), "xyz": (origin.get("xyz") if origin is not None else "0 0 0"),
            "rpy": (origin.get("rpy") if origin is not None else "0 0 0"),
            "axis": (joint.find("axis").get("xyz") if joint.find("axis") is not None else "0 0 0"),
            "mimic": None if mimic is None else {"joint": mimic.get("joint"), "multiplier": mimic.get("multiplier"), "offset": mimic.get("offset", "0")},
        })
    (args.output / "manifest.json").write_text(json.dumps({
        "source_urdf": "m3pro.urdf", "projection": "left_orthographic", "pixels_per_meter": PIXELS_PER_METER,
        "excluded": sorted(EXCLUDED), "fixed_body": "m3pro-chassis-photo-alpha.png",
        "visuals": visuals, "joints": joints,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
