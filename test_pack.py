import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image
from pack import pack


class Export(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.out = root / "v01"
        self.src = []
        for i, color in enumerate(("red", "green", "blue")):
            f = Image.new("RGBA", (8, 8))
            f.paste(color, (i, 1, i+3, 5))
            self.src.append(root / f"{i}.png")
            f.save(self.src[-1])

    def test_sprite(self):
        pack("sprite", self.src[:1], self.out, pivot=(2, 5))
        with ZipFile(self.out / "v01.zip") as z:
            self.assertEqual(json.loads(z.read("asset.json"))["pivot"], [2, 5])
            self.assertEqual(z.testzip(), None)

    def test_animation(self):
        for once in (True, False):
            dest = self.out / str(once)
            pack("anim", self.src, dest, columns=2, once=once, ms=[100, 50, 200])
            with Image.open(dest / "sheet.png") as atlas:
                self.assertEqual(atlas.size, (16, 16))
                self.assertEqual(atlas.getpixel((2, 9)), (0, 0, 255, 255))
            with Image.open(dest / "preview.gif") as gif:
                gif.seek(2)
                self.assertEqual(gif.info["duration"], 200)
                self.assertEqual(gif.convert("RGBA").getpixel((0, 1))[3], 0)

    def test_tiles(self):
        pack("tiles", self.src, self.out, layout=[[0, 1], [2, 0]])
        with Image.open(self.out / "preview.png") as im:
            self.assertEqual(im.getpixel((2, 9)), (0, 0, 255, 255))

    def test_errors(self):
        for i, (kind, opts) in enumerate([("anim", dict(ms=[12])), ("tiles", dict(layout=[[-1]])),
                                          ("tiles", dict(layout=[[0], [1, 2]])), ("anim", dict(columns=0))]):
            with self.assertRaises(ValueError):
                pack(kind, self.src, self.out / str(i), **opts)
        Image.new("RGBA", (4, 4), "red").save(self.src[1])
        with self.assertRaises(ValueError):
            pack("anim", self.src, self.out / "size")
        with self.assertRaises(ValueError):
            pack("sprite", self.src[1:2], self.out / "opaque")


if __name__ == "__main__":
    unittest.main()
