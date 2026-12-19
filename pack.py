"""Pack already drawn, aligned PNG cells. Python 3.10+ and Pillow."""
import argparse
import json
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image, ImageChops


def gif_cell(frame):
    # Reserve index 255 for transparent pixels, including in opaque frames.
    indexed = frame.convert("RGB").quantize(255, dither=Image.Dither.NONE)
    indexed.putpalette((indexed.getpalette() + [0] * 768)[:765] + [0, 0, 0])
    indexed.paste(255, mask=frame.getchannel("A").point(lambda a: 255 if a < 128 else 0))
    indexed.info["transparency"] = 255
    return indexed


def animation(frames, durations, once, path):
    cells = [gif_cell(f) for f in frames]
    if any(c.getextrema() == (255, 255) for c in cells):
        raise ValueError("A frame disappears at GIF alpha threshold 128")
    if len(cells) < 2 or len(durations) != len(cells):
        raise ValueError("Provide at least two frames and one duration per frame")
    if any(d < 10 or d > 655350 or d % 10 for d in durations):
        raise ValueError("GIF durations must be 10..655350 ms in steps of 10")
    cells[0].save(path, save_all=True, append_images=cells[1:], duration=durations,
                  optimize=False, disposal=2, transparency=255, background=255,
                  **({} if once else {"loop": 0}))
    with Image.open(path) as check:
        if check.n_frames != len(cells) or check.info.get("loop") != (None if once else 0):
            raise ValueError("GIF frame count or loop changed. Combine duplicate holds")
        for i, cell in enumerate(cells):
            check.seek(i)
            diff = ImageChops.difference(check.convert("RGBA"), cell.convert("RGBA"))
            if any(b.getbbox() for b in diff.split()) or check.info["duration"] != durations[i]:
                raise ValueError(f"GIF playback mismatch at frame {i}")


def grid(frames, rows):
    w, h = frames[0].size
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("Expected rectangular map")
    result = Image.new("RGBA", (len(rows[0]) * w, len(rows) * h))
    for y, row in enumerate(rows):
        for x, index in enumerate(row):
            if type(index) is not int or not 0 <= index < len(frames):
                raise ValueError(f"Invalid tile index {index}")
            result.paste(frames[index], (x*w, y*h))
    return result


def pack(kind, inputs, out, **options):
    out = Path(out)
    if out.exists():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / out.name
        _build(kind, inputs, staged, **options)
        staged.rename(out)


def _build(kind, inputs, out, *, columns=None, pivot=None, ms=None, once=False, layout=None):
    if kind not in ("sprite", "anim", "tiles") or not inputs:
        raise ValueError("Expected sprite, anim or tiles and PNG inputs")
    if kind == "sprite" and len(inputs) != 1:
        raise ValueError("One PNG per sprite")
    if kind != "anim" and (ms is not None or once):
        raise ValueError("Timing applies to anim only")
    if kind != "tiles" and layout is not None:
        raise ValueError("Map applies to tiles only")
    frames = []
    for src in inputs:
        with Image.open(src) as im:
            if im.format != "PNG" or im.n_frames != 1:
                raise ValueError(f"Expected single PNG cell: {src}")
            f = im.convert("RGBA")
        if frames and frames[0].size != f.size:
            raise ValueError(f"Unequal cell size: {src}")
        if not f.getbbox() or (kind != "tiles" and f.getchannel("A").getextrema()[0] != 0):
            raise ValueError(f"Empty cell or missing transparent background: {src}")
        frames.append(f)
    w, h = frames[0].size
    count = len(frames)
    cols = min(8, count) if columns is None else columns
    if not 1 <= cols <= count:
        raise ValueError("Invalid column count")
    if pivot is None:
        pivot = (0, 0) if kind == "tiles" else (w//2, h)
    if not (0 <= pivot[0] <= w and 0 <= pivot[1] <= h):
        raise ValueError("Pivot outside cell")
    rows = (count + cols - 1) // cols
    sheet = Image.new("RGBA", (w*cols, h*rows))
    name = {"sprite": "sprite.png", "anim": "sheet.png", "tiles": "tiles.png"}[kind]
    data = dict(id=out.name, kind=kind, image=name, cell=[w, h], columns=cols,
                rows=rows, count=count, pivot=pivot, units="px from top left, +x right +y down",
                margin=0, spacing=0, cells=[])
    out.mkdir(parents=True, exist_ok=False)
    for i, f in enumerate(frames):
        x, y = i % cols * w, i // cols * h
        sheet.paste(f, (x, y))
        item = dict(index=i, source=Path(inputs[i]).stem, rect=[x, y, w, h])
        data["cells"].append(item)
        if kind == "anim":
            item["file"] = f"frames/{i:03}.png"
            (out / "frames").mkdir(exist_ok=True)
            f.save(out / item["file"])
    sheet.save(out / name)
    with Image.open(out / name) as check:
        for f, item in zip(frames, data["cells"]):
            x, y, _, _ = item["rect"]
            if check.crop((x, y, x+w, y+h)).tobytes() != f.tobytes():
                raise ValueError("Atlas round trip failed")
    if kind == "anim":
        times = [100] if ms is None else ms
        times = times * count if len(times) == 1 else times
        animation(frames, times, once, out / "preview.gif")
        data.update(loop=not once, durations_ms=times)
    if kind == "tiles":
        if layout is None:
            layout = [[0]*3 for _ in range(3)]
        grid(frames, layout).save(out / "preview.png")
        data.update(preview_map=layout)
    (out / "asset.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    with ZipFile(out / (out.name + ".zip"), "x", ZIP_DEFLATED) as z:
        for p in sorted(out.rglob("*")):
            if p.is_file() and p.suffix != ".zip":
                z.write(p, p.relative_to(out))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=["sprite", "anim", "tiles"])
    cli.add_argument("out", type=Path)
    cli.add_argument("inputs", nargs="+", type=Path)
    cli.add_argument("--columns", type=int)
    cli.add_argument("--pivot", nargs=2, type=int)
    cli.add_argument("--ms", type=int, nargs="+")
    cli.add_argument("--once", action="store_true")
    cli.add_argument("--map", type=Path)
    args = vars(cli.parse_args())
    mapping = args.pop("map")
    if mapping:
        args["layout"] = json.loads(mapping.read_text(encoding="utf8"))
    pack(**args)
