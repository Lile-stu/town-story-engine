"""Optional rigid-part animation for converted props. Never evaluates asset scripts."""
import bpy
from mathutils import Matrix, Vector

BASIS = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def attach(root, objects, meta, rig, effects):
    pivots = {}
    joints = sorted(meta.get("joints", []), key=lambda j: not j["motor"]) if rig else []
    parents = {}
    for j in joints:
        a, b = j["parent"], j["child"]
        if b in parents:
            continue
        ancestor = a
        while ancestor in parents:
            ancestor = parents[ancestor]
        if ancestor == b:
            continue
        parents[b] = a
        pivot = bpy.data.objects.new(j["part"], None)
        bpy.context.scene.collection.objects.link(pivot)
        pivot.parent = root
        pivot.empty_display_size = .15
        rest = (BASIS @ Matrix(j["axes"])).to_4x4()
        rest.translation = BASIS @ Vector(j["pivot"])
        pivot.matrix_basis = rest
        if j["motor"]:
            pivot["track"] = j["part"]
        pivots[b] = pivot
    for child, parent in parents.items():
        if parent in pivots:
            pivot = pivots[child]
            pivot.parent = pivots[parent]
            pivot.matrix_parent_inverse = pivot.parent.matrix_basis.inverted_safe()

    def bind(obj, owner):
        if owner in pivots:
            obj.parent = pivots[owner]
            obj.matrix_parent_inverse = obj.parent.matrix_basis.inverted_safe()

    n = len(objects) - len(meta["textured"])
    for obj, tex in zip(objects[n:], meta["textured"]):
        bind(obj, tex.get("owner"))
    for obj in objects[:n]:
        kind = obj.data.name.split(".")[0].rsplit("_", 1)[-1]
        for owner, start, count in meta.get("ranges", {}).get(kind, []):
            if owner in pivots:
                hook = obj.modifiers.new("Joint", "HOOK")
                hook.object = pivots[owner]
                hook.vertex_indices_set(list(range(start, start + count)))
                hook.matrix_inverse = pivots[owner].matrix_basis.inverted_safe()
    if effects:
        for effect in meta.get("effects", []):
            cloud = _cloud(root, effect)
            bind(cloud, effect["owner"])


def animate(root, clip, fps=30, first=1):
    """Apply a clip from assets/anims/r15.json or r6.json in joint space."""
    applied = 0
    for ob in root.children_recursive:
        track = clip["tracks"].get(ob.get("track", ""))
        if not track:
            continue
        if "rest_pose" not in ob:
            ob["rest_pose"] = [v for row in ob.matrix_basis for v in row]
        values = ob["rest_pose"]
        rest = Matrix([values[i:i+4] for i in range(0, 16, 4)])
        ob.rotation_mode = 'QUATERNION'
        previous = None
        for time, pose in zip(clip["times"], track):
            delta = Matrix([pose[i:i+3] for i in (3, 6, 9)]).to_4x4()
            delta.translation = Vector(pose[:3])
            ob.matrix_basis = rest @ delta
            if previous and previous.dot(ob.rotation_quaternion) < 0:
                ob.rotation_quaternion.negate()
            previous = ob.rotation_quaternion.copy()
            for path in ("location", "rotation_quaternion"):
                ob.keyframe_insert(path, frame=first + time * fps)
        applied += 1
    return applied


def _cloud(root, effect):
    """A soft noise volume approximating Smoke or Fire, including black fire."""
    mesh = bpy.data.meshes.new("Effect bounds")
    mesh.from_pydata([(x,y,z) for x in (-1,1) for y in (-1,1) for z in (-1,1)], [],
                     [(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)])
    ob = bpy.data.objects.new(effect["kind"], mesh)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = root
    ob.location = BASIS @ Vector(effect["pos"])
    ob.scale = (max(.1, min(50, effect["size"] * .32)),) * 3
    mat = bpy.data.materials.new("Atmosphere")
    mesh.materials.append(mat)
    mat.use_nodes = True
    tree = mat.node_tree
    node, link = tree.nodes.new, tree.links.new
    tree.nodes.remove(tree.nodes.get("Principled BSDF"))
    volume = node("ShaderNodeVolumePrincipled")
    volume.inputs["Color"].default_value = (*effect["color"], 1)
    if effect["kind"] == "Fire":
        volume.inputs["Emission Color"].default_value = (*effect["color"], 1)
    coords = node("ShaderNodeTexCoord").outputs["Generated"]
    noise = node("ShaderNodeTexNoise")
    noise.noise_dimensions = '4D'
    noise.inputs["Scale"].default_value = 5
    for frame, w in ((1, 0), (250, 5)):
        noise.inputs["W"].default_value = w
        noise.inputs["W"].keyframe_insert("default_value", frame=frame)
    link(coords, noise.inputs["Vector"])
    dist = node("ShaderNodeVectorMath")
    dist.operation = "DISTANCE"
    link(coords, dist.inputs[0])
    dist.inputs[1].default_value = (.5, .5, .5)
    def math_op(op, src, value):
        m = node("ShaderNodeMath")
        m.operation = op
        link(src, m.inputs[0])
        if isinstance(value, (float, int)):
            m.inputs[1].default_value = value
        else:
            link(value, m.inputs[1])
        return m.outputs[0]
    cloud = math_op("MAXIMUM", math_op("SUBTRACT", noise.outputs["Fac"], .42), 0)
    fade = math_op("MAXIMUM", math_op("ADD", math_op("MULTIPLY", dist.outputs["Value"], -2), 1), 0)
    density = math_op("MULTIPLY", math_op("MULTIPLY", cloud, fade), 3)
    link(density, volume.inputs["Density"])
    if effect["kind"] == "Fire":
        link(density, volume.inputs["Emission Strength"])
    link(volume.outputs["Volume"], tree.nodes["Material Output"].inputs["Volume"])
    return ob
