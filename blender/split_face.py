"""Three keyed R6 expressions. Frame values: 0 closed, 1 slit, 2 fully open."""
import bpy
from math import cos, sin, pi, asin
from rbx_import import lin


def attach(rig, keys):
    keys = list(keys)
    if not keys or any(v not in (0, 1, 2) for _, v in keys):
        raise ValueError("split_face needs [frame, 0|1|2] pairs")
    head = rig["parts"]["Head"]
    # Retain the transform for attached accessories and the original materials.
    head.data = head.data.copy()
    head.data.clear_geometry()
    for ob in head.children:
        if ob.type == "MESH":
            base = ob.location.copy()
            ob.data = ob.data.copy()
            if not ob.data.shape_keys:
                ob.shape_key_add(name="Rest")
            lift = ob.shape_key_add(name="Clear jaw")
            for v in lift.data:
                if v.co.y > .2:
                    v.co.z += .32 * min(1, (v.co.y-.2)*3) * max(0, .8-v.co.z)
            for f, state in keys:
                lift.value = (0,.35,1)[state]
                lift.keyframe_insert("value", frame=f)
                ob.location = base
                ob.location.z += (0,.075,.21)[state]
                ob.location.y -= (0,.035,.17)[state]
                ob.scale.z = (1,.94,.78)[state]
                ob.keyframe_insert("scale", frame=f)
                ob.keyframe_insert("location", frame=f)

    def mat(name, color, rough=.48):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        shader = m.node_tree.nodes.get("Principled BSDF")
        shader.inputs["Base Color"].default_value = (*lin(color), 1)
        shader.inputs["Roughness"].default_value = rough
        shader.inputs["Specular IOR Level"].default_value = .2
        return m

    skin = mat("Cheek", rig["data"]["parts"]["Head"]["color"])
    dark = mat("Mouth", (.028,.009,.028), .98)
    gum = mat("Rim", (.29,.035,.081), .32)
    black = mat("Eyes", (.025,.013,.039))
    ivory = mat("Enamel", (1,.968,.887), .34)
    white = mat("Pupil", (1,1,1))

    def surface(name, material, rows, cols, point):
        faces = []
        for j in range(rows):
            for i in range(cols):
                a = j*cols+i
                b = j*cols+(i+1)%cols
                faces.append((a,b,b+cols,a+cols))
        faces.extend([tuple(reversed(range(cols))), tuple(range(rows*cols,(rows+1)*cols))])
        def coords(k):
            return [point(k, 2*j/rows-1, 2*pi*i/cols)
                    for j in range(rows+1) for i in range(cols)]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(coords(0), [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        rig["collection"].objects.link(obj)
        obj.parent = head
        mesh.materials.append(material)
        for poly in mesh.polygons:
            poly.use_smooth = True
        obj.shape_key_add(name="Smile")
        for state, label in [(1,"Slit"),(2,"Open")]:
            key = obj.shape_key_add(name=label)
            for vert, co in zip(key.data, coords(state)):
                vert.co = co
            for frame, value in keys:
                key.value = float(value == state)
                key.keyframe_insert("value", frame=frame)
        return obj

    def oval(name, material, centers, radii):
        def point(k,t,a):
            x,y,z = centers[k]
            w,d,h = radii[k]
            r = cos(t*pi/2)
            return x+w*r*cos(a), y+d*r*sin(a), z+h*sin(t*pi/2)
        surface(name,material,24,40,point)

    oval("Cavity",dark,[(0,0,0),(0,.16,0),(0,.12,0)],
         [(.15,.22,.3),(.31,.39,.57),(.67,.48,.61)])
    for side in (-1,1):
        def edge(k,t):
            wave = 2/pi * asin(sin(6*pi*t))
            return (-.002, .083+side*.033*wave, .54-.094*t*t)[k]

        def cheek(k,t,a):
            # Half a rounded cylinder. The flat cut faces the mouth.
            radius = (.60,.60,.565)[k] * max(.001,1-abs(t)**10)**.16
            u = max(0,cos(a))
            seam = edge(k,t)
            if k == 1:
                seam = .083 + (seam-.083)*max(0, 1-u*4)**2
            x = seam + radius*u
            return side*x, side*radius*sin(a), .55*t
        surface("Cheek",skin,80,64,cheek)

        def rim(k,t,a):
            r = (.001,.024,.041)[k]
            return side*(edge(k,t)+r*cos(a)), (.51,.6,.592)[k]-.064*t**8+side*r*sin(a),t*(.22,.526,.54)[k]
        surface("Lip",gum,72,16,rim)
        for i in range(11):
            def fang(k,t,a):
                u = (t+1)/2
                z = (i-5)*.093+side*.012
                length = (.001,.057,.213+.052*cos(i*3.37+side)+.043*cos(i*1.2))[k]
                radius = (.0001,.028,.049)[k]*(1-u**1.25)
                x = edge(k,z/.54) - length*u
                return (side*x, (.52,.59,.598)[k]+radius*.84*cos(a)-.028*u*u,
                        z+(.012*sin(i*2.4+side)-.11*z)*u*u-side*radius*sin(a))
            surface("Tooth",ivory,8,14,fang)
        eyes = [(side*.197,.555,-.032),(side*.341,.549,-.015),(side*.818,.501,.034)]
        oval("Eye",black,eyes,[(.042,.027,.079),(.048,.04,.055),(.109,.051,.148)])
        oval("White dot",white,[(x,y+(.0,.0,.052)[k],z) for k,(x,y,z) in enumerate(eyes)],
             [(.001,)*3,(.001,)*3,(.025,.014,.025)])

    def smile(k,t,a):
        if k:
            return (.001*t,.1+.001*cos(a),.001*sin(a))
        return .172*t,.595-.025*t*t+.014*cos(a),-.238+.086*t*t+.014*sin(a)
    surface("Smile",black,24,12,smile)
    return head
