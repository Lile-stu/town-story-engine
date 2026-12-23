"""Convert a real Roblox model (a free Creator Store asset, .rbxm) into render-ready geometry.

    python -m rbx.model <asset id> [more ids...]        -> assets/models/<id>/model.npz (+ textures), prints a summary

Handles Parts (block, ball, cylinder), WedgeParts, CornerWedgeParts, MeshParts, SpecialMeshes, neon and glass.
UnionOperations (Roblox's boolean-carved parts) are approximated by their bounding box unless skip_unions is set;
Decals are projected onto part faces. Output is already in Blender space (x, -z, y), in studs, with the
model's base centred on the origin and resting on z = 0.
"""
import io
import json
import math
import os
import sys

import numpy as np
from PIL import Image

from . import fetch, rbxm
from .mesh import parse_mesh

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "models")
NEON, GLASS = 288, 1568
BRICK = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "brickcolors.json")))

_BOX_V = np.array([[x, y, z] for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)])
_BOX_F = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
# wedge: full base, vertical back face at +Z, slope facing -Z
_WEDGE_V = np.array([[-0.5, -0.5, -0.5], [0.5, -0.5, -0.5], [-0.5, -0.5, 0.5], [0.5, -0.5, 0.5], [-0.5, 0.5, 0.5], [0.5, 0.5, 0.5]])
_WEDGE_F = np.array([[0, 1, 3], [0, 3, 2], [2, 3, 5], [2, 5, 4], [0, 4, 5], [0, 5, 1], [0, 2, 4], [1, 5, 3]])
_CORNER_V = np.array([[-0.5, -0.5, -0.5], [0.5, -0.5, -0.5], [-0.5, -0.5, 0.5], [0.5, -0.5, 0.5], [0.5, 0.5, -0.5]])
_CORNER_F = np.array([[0, 1, 3], [0, 3, 2], [0, 4, 1], [1, 4, 3], [3, 4, 2], [2, 4, 0]])


def _cyl(n=20):
    v, f = [], []
    for i in range(n):
        a = 2 * math.pi * i / n
        v += [[-0.5, 0.5 * math.cos(a), 0.5 * math.sin(a)], [0.5, 0.5 * math.cos(a), 0.5 * math.sin(a)]]
    v += [[-0.5, 0, 0], [0.5, 0, 0]]
    for i in range(n):
        a, b, c, d = 2 * i, 2 * i + 1, 2 * ((i + 1) % n), 2 * ((i + 1) % n) + 1
        f += [[a, c, d], [a, d, b], [2 * n, c, a], [2 * n + 1, b, d]]
    return np.array(v), np.array(f)


def _ball(n=12):
    v, f = [], []
    for i in range(n + 1):
        th = math.pi * i / n
        for j in range(2 * n):
            ph = math.pi * j / n
            v.append([0.5 * math.sin(th) * math.cos(ph), 0.5 * math.cos(th), 0.5 * math.sin(th) * math.sin(ph)])
    for i in range(n):
        for j in range(2 * n):
            a, b = i * 2 * n + j, i * 2 * n + (j + 1) % (2 * n)
            c, d = a + 2 * n, b + 2 * n
            f += [[a, b, d], [a, d, c]]
    return np.array(v), np.array(f)


_CYL, _BALL = _cyl(), _ball()


class Builder:
    def __init__(self):
        self.groups = {k: dict(v=[], f=[], c=[], n=0) for k in ("solid", "glass", "neon")}
        self.ranges = {}
        self.owner = None
        self.textured = []                 # dict(v, f, uv, tex_id, color)
        self.stats = dict(parts=0, wedges=0, meshes=0, unions=0, skipped=0, mesh_fail=0)

    def add(self, verts, faces, color, group="solid"):
        faces = np.asarray(faces).reshape(-1, 3)
        if len(faces) == 0 or len(verts) == 0:
            return
        g = self.groups[group]
        g["v"].append(verts)
        g["f"].append(faces + g["n"])
        g["c"].append(np.tile(np.array(color, dtype=np.float32), (len(faces), 1)))
        self.ranges.setdefault(group, []).append((self.owner, g["n"], len(verts)))
        g["n"] += len(verts)


def _xf(v, size, cf, scale=(1, 1, 1), offset=(0, 0, 0)):
    pos, rot = cf
    local = v * np.array(size) * np.array(scale) + np.array(offset)
    return local @ np.array(rot).reshape(3, 3).T + np.array(pos)


def _mesh_geo(ref):
    m = parse_mesh(fetch.fetch(ref))
    return np.array(m["verts"], dtype=np.float64), np.array(m["faces"], dtype=np.int64), np.array(m["uvs"], dtype=np.float64)


def _classic_head(segments=48):
    """Rounded Roblox SpecialMesh Head, unit dimensions before mesh Scale."""
    profile = [(0, -.5), (.34, -.5), (.42, -.48), (.48, -.42), (.5, -.34),
               (.5, .34), (.48, .42), (.42, .48), (.34, .5), (0, .5)]
    vertices, faces = [], []
    for layer, (radius, y) in enumerate(profile):
        for i in range(segments):
            angle = i * 2 * np.pi / segments
            vertices.append((radius*np.sin(angle), y, radius*np.cos(angle)))
            if layer:
                a = (layer-1)*segments + i
                b = (layer-1)*segments + (i+1) % segments
                if layer > 1:
                    faces.append((a,b,a+segments))
                if layer < len(profile)-1:
                    faces.append((b,b+segments,a+segments))
    return np.asarray(vertices), np.asarray(faces)


_HEAD = _classic_head()


def _walk(inst, B, skip_unions):
    for x in inst.children:
        cls, p = x.class_name, x.props
        B.owner = getattr(x, "ref", None)
        start = len(B.textured)
        size = p.get("size") or p.get("Size")
        cf = p.get("CFrame")
        if cls in ("Part", "WedgePart", "CornerWedgePart", "TrussPart", "MeshPart", "UnionOperation", "Seat", "SpawnLocation", "VehicleSeat") and size and cf:
            tr = p.get("Transparency", 0.0) or 0.0
            color = p.get("Color3uint8") or p.get("Color")
            if color is None:                       # older models only store a BrickColor code
                rgb = BRICK.get(str(p.get("BrickColor", 194)), [163, 162, 165])
                color = (rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)
            mat = p.get("Material", 256)
            group = "neon" if mat == NEON else ("glass" if (tr > 0.15 or mat == GLASS) else "solid")
            if tr >= 0.98:
                B.stats["skipped"] += 1
            elif cls == "MeshPart":
                try:
                    v, f, uv = _mesh_geo(p.get("MeshId") or p.get("MeshID") or p.get("MeshContent"))
                    init = p.get("InitialSize") or size
                    sc = [s / i if i else 1.0 for s, i in zip(size, init)]
                    w = _xf(v, (1, 1, 1), cf, sc)
                    tex = p.get("TextureID") or p.get("TextureId") or p.get("TextureContent")
                    if tex and fetch.asset_id(tex):
                        if len(f):
                            B.textured.append(dict(v=w, f=f.reshape(-1, 3), uv=uv, tex=fetch.asset_id(tex), color=color))
                    else:
                        B.add(w, f, color, group)
                    B.stats["meshes"] += 1
                except Exception:
                    B.stats["mesh_fail"] += 1
            elif cls == "UnionOperation":
                B.stats["unions"] += 1
                if not skip_unions:
                    B.add(_xf(_BOX_V, size, cf), _BOX_F, color, group)
            else:
                sm = next((c for c in x.children if c.class_name in ("SpecialMesh", "BlockMesh", "CylinderMesh")), None)
                done = False
                if sm is not None:
                    sc, off = sm.props.get("Scale", (1, 1, 1)), sm.props.get("Offset", (0, 0, 0))
                    mt = sm.props.get("MeshType", 6 if sm.class_name == "BlockMesh" else 4)
                    try:
                        if sm.class_name == "SpecialMesh" and mt == 5 and (sm.props.get("MeshId") or sm.props.get("MeshContent")):
                            v, f, uv = _mesh_geo(sm.props.get("MeshId") or sm.props["MeshContent"])
                            w = _xf(v, (1, 1, 1), cf, sc, off)
                            tex = sm.props.get("TextureId") or sm.props.get("TextureContent")
                            vc = sm.props.get("VertexColor", (1, 1, 1))
                            if tex and fetch.asset_id(tex):
                                B.textured.append(dict(v=w, f=f, uv=uv, tex=fetch.asset_id(tex), color=vc))
                            else:
                                B.add(w, f, color, group)
                            B.stats["meshes"] += 1
                            done = True
                        elif mt == 0 and sm.class_name == "SpecialMesh":
                            B.add(_xf(_HEAD[0], (1,1,1), cf, sc, off), _HEAD[1], color, group)
                            done = True
                        elif mt in (3, 4, 6, 2):
                            base = {3: _BALL, 4: _CYL, 6: (_BOX_V, _BOX_F), 2: (_WEDGE_V, _WEDGE_F)}[mt]
                            B.add(_xf(base[0], size, cf, sc, off), base[1], color, group)
                            done = True
                    except Exception:
                        B.stats["mesh_fail"] += 1
                        done = True
                if not done:
                    if cls == "WedgePart":
                        B.add(_xf(_WEDGE_V, size, cf), _WEDGE_F, color, group); B.stats["wedges"] += 1
                    elif cls == "CornerWedgePart":
                        B.add(_xf(_CORNER_V, size, cf), _CORNER_F, color, group); B.stats["wedges"] += 1
                    else:
                        shape = p.get("shape", 1)
                        if shape == 0:
                            d = min(size)
                            B.add(_xf(_BALL[0], (d, d, d), cf), _BALL[1], color, group)
                        elif shape == 2:
                            d = min(size[1], size[2])
                            B.add(_xf(_CYL[0], (size[0], d, d), cf), _CYL[1], color, group)
                        else:
                            B.add(_xf(_BOX_V, size, cf), _BOX_F, color, group)
                        B.stats["parts"] += 1
            if tr < 0.98:
                _decals(x, B, size, cf, start)
            for item in B.textured[start:]:
                item["owner"] = B.owner
        _walk(x, B, skip_unions)


def _surface(builder, start):
    if len(builder.textured) > start:
        item = builder.textured[start]
        return item["v"], item["f"]
    for kind, group in builder.groups.items():
        spans = builder.ranges.get(kind)
        if spans and spans[-1][0] == builder.owner and builder.owner is not None:
            return group["v"][-1], group["f"][-1] - spans[-1][1]
    return None


def _decals(part, builder, size, cf, start):
    # Roblox NormalId order. UV origin is top left as for mesh textures.
    surface = _surface(builder, start)
    for child in part.children:
        if child.class_name != "Decal":
            continue
        props = child.props
        tex = fetch.asset_id(props.get("Texture") or props.get("TextureContent") or props.get("ColorMapContent"))
        alpha = 1 - props.get("Transparency", 0)
        if not tex or alpha <= 0:
            continue
        face = props.get("Face", 5)
        normal = np.eye(3)[face % 3] * (1 if face < 3 else -1)
        up = np.array([0, 1, 0]) if face % 3 != 1 else np.array([0, 0, -normal[1]])
        right = np.cross(up, normal)
        uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=float)
        quad = np.array([normal*.502 + right*(u-.5) + up*(.5-v) for u,v in uv])
        verts = _xf(quad, size, cf)
        faces = np.array([[0,2,1],[0,3,2]])
        if surface is not None:
            # Only project onto triangles facing this NormalId. Adjacent faces
            # can carry independent decals even on a single curved mesh.
            world, triangles = surface
            rotation = np.reshape(cf[1], (3, 3))
            local = (world - cf[0]) @ rotation
            extents = np.maximum(np.ptp(local, axis=0), 1e-6)
            unit = (local - (local.min(0) + local.max(0)) / 2) / extents
            a, b, c = local[np.asarray(triangles).reshape(-1, 3)].transpose(1, 0, 2)
            normals = np.cross(b-a, c-a)
            mask = (normals @ normal > 0) & (np.argmax(abs(normals), axis=1) == face % 3)
            head = face == 5 and any(c.class_name == "SpecialMesh" and c.props.get("MeshType") == 0
                                     for c in part.children)
            if head:
                mask = normals @ normal > 0
            if not mask.any():
                continue
            faces = np.asarray(triangles).reshape(-1, 3)[mask]
            uv = np.column_stack((.5 + unit @ right, .5 - unit @ up))
            if head:
                uv[:,0] = .5 + np.arctan2(unit @ right, unit @ normal) / np.pi
            verts = world + (rotation @ normal) * min(.005, max(extents)*.002)
        builder.textured.append(dict(v=verts, f=faces,
                                     uv=uv, tex=tex, color=props.get("Color3", (1,1,1)), decal=True, alpha=alpha))


def _rig(holder, centre):
    nodes = {o.ref: o for o in holder.descendants() if hasattr(o, "ref")}
    joints, effects = [], []
    for obj in nodes.values():
        p = obj.props
        if obj.class_name in ("Motor6D", "Weld", "WeldConstraint") and p.get("Enabled", True):
            a,b = p.get("Part0"),p.get("Part1")
            if a not in nodes or b not in nodes or not nodes[a].props.get("CFrame"):
                continue
            cf = nodes[a].props["CFrame"]
            pos, rot = p.get("C0", ((0,0,0),np.eye(3).ravel()))
            pivot = _xf(np.array(pos), (1,1,1), cf) - centre
            axes = np.reshape(cf[1], (3,3)) @ np.reshape(rot, (3,3))
            joints.append(dict(parent=a, child=b, part=nodes[b].name, pivot=pivot.tolist(),
                               axes=axes.tolist(), motor=obj.class_name=="Motor6D"))
        elif obj.class_name in ("Fire","Smoke") and p.get("Enabled",True) and obj.parent:
            host = obj.parent
            if host.props.get("CFrame"):
                effects.append(dict(kind=obj.class_name, owner=host.ref,
                                    pos=(np.array(host.props["CFrame"][0])-centre).tolist(),
                                    color=p.get("Color",(0.4,0.4,0.4)), size=p.get("size_xml",4)))
    return dict(joints=joints, effects=effects)


def convert(asset, skip_unions=False, drop_big_flat=True):
    """Returns the output folder. drop_big_flat removes a baseplate-like slab (very wide, thin, at the bottom)."""
    aid = fetch.asset_id(asset)
    out = os.path.join(OUT, str(aid))
    os.makedirs(out, exist_ok=True)
    roots = rbxm.load(fetch.fetch(aid))
    B = Builder()
    holder = rbxm.Instance("root")
    holder.children = roots
    _walk(holder, B, skip_unions)
    allv = [v for g in B.groups.values() for v in g["v"]] + [t["v"] for t in B.textured]
    if not allv:
        raise ValueError("model %s has no geometry I can read" % aid)
    cat = np.concatenate(allv)
    lo, hi = cat.min(0), cat.max(0)
    centre = np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])

    def to_blender(v):
        w = v - centre
        return np.stack([w[:, 0], -w[:, 2], w[:, 1]], axis=1).astype(np.float32)

    data = {}
    for name, g in B.groups.items():
        if g["v"]:
            data[name + "_v"] = to_blender(np.concatenate(g["v"]))
            data[name + "_f"] = np.concatenate(g["f"]).astype(np.int32)
            data[name + "_c"] = np.concatenate(g["c"]).astype(np.float32)
    tex_meta = []
    for i, t in enumerate(B.textured):
        try:
            img = Image.open(io.BytesIO(fetch.fetch(t["tex"]))).convert("RGBA")
            img.save(os.path.join(out, "tex_%d.png" % t["tex"]))
        except Exception:
            B.stats["mesh_fail"] += 1
            if not t.get("decal"):
                # Preserve readable geometry when just the texture is unavailable.
                data[f"fallback{i}_v"] = to_blender(t["v"])
                data[f"fallback{i}_f"] = t["f"].astype(np.int32)
                tex_meta.append(dict(index=i, fallback=True, owner=t.get("owner"), color=list(t["color"])))
            continue
        data["t%d_v" % i] = to_blender(t["v"])
        data["t%d_f" % i] = t["f"].astype(np.int32)
        data["t%d_uv" % i] = t["uv"].astype(np.float32)
        tex_meta.append(dict(index=i, owner=t.get("owner"), decal=t.get("decal", False), alpha=t.get("alpha", 1), tex="tex_%d.png" % t["tex"], color=[float(c) for c in t["color"]]))
    np.savez_compressed(os.path.join(out, "model.npz"), **data)
    size = (hi - lo)
    meta = dict(id=aid, name=getattr(roots[0], "name", str(aid)) if roots else str(aid), size_studs=[float(size[0]), float(size[2]), float(size[1])],
                textured=tex_meta, stats=B.stats, ranges=B.ranges, **_rig(holder, centre))
    json.dump(meta, open(os.path.join(out, "model.json"), "w"), indent=1)
    return out, meta


if __name__ == "__main__":
    for a in sys.argv[1:]:
        out, meta = convert(a)
        s = meta["stats"]
        print("%s  %-28s  %.0f x %.0f x %.0f studs (w,d,h) | parts %d wedges %d meshes %d unions(boxed) %d failed %d" % (
            meta["id"], str(meta["name"])[:28].encode("ascii", "replace").decode(), *meta["size_studs"], s["parts"], s["wedges"], s["meshes"], s["unions"], s["mesh_fail"]))
