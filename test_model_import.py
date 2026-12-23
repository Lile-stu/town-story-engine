"""Offline regression checks for the model importer."""
import struct
import unittest

import DracoPy
import numpy as np

from rbx import mesh, model, rbxm


class ImportTests(unittest.TestCase):
    def test_draco_chunk(self):
        points = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
        payload = DracoPy.encode(points, np.array([[0, 1, 2]], dtype=np.uint32))
        data = b"version 7.00\nCOREMESH" + struct.pack("<III", 2, 4+len(payload), len(payload)) + payload
        result = mesh.parse_mesh(data)
        self.assertEqual(len(result["faces"]), 1)
        self.assertEqual(len(result["uvs"]), 3)
        with self.assertRaises(mesh.MeshError):
            mesh.parse_mesh(data[:-1])

    def test_round_face(self):
        root, head, shape, sticker = map(rbxm.Instance, ["Model", "Part", "SpecialMesh", "Decal"])
        root.children = [head]
        head.children = [shape, sticker]
        head.ref = 1
        head.props.update(size=(2, 1, 1), CFrame=((0, 0, 0), np.eye(3).ravel()))
        shape.props.update(MeshType=0, Scale=(1.25,)*3)
        sticker.props.update(TextureContent="rbxassetid://123456", Face=5)
        builder = model.Builder()
        model._walk(root, builder, False)
        layer, = builder.textured
        self.assertEqual(layer["owner"], 1)
        self.assertEqual(layer["tex"], 123456)
        self.assertGreater(len(layer["f"]), 2)
        self.assertTrue(np.allclose(np.ptp(layer["v"], axis=0), 1.25))
        self.assertGreaterEqual(layer["uv"][layer["f"]].min(), -1e-6)
        self.assertLessEqual(layer["uv"][layer["f"]].max(), 1.000001)

    def test_legacy_ascii(self):
        triangle = b"[0,0,0][0,0,1][0,0,0]" * 3
        self.assertEqual(mesh.parse_mesh(b"version 1.00\n1\n" + triangle)["faces"], [(0,1,2)])


if __name__ == "__main__":
    unittest.main()
