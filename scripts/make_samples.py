"""Generate demo images (authentic-like, spliced, cloned, AI-tagged) into samples/."""
import os
import numpy as np
from PIL import Image, ImageDraw, PngImagePlugin, ImageFilter

out = os.path.join(os.path.dirname(__file__), "..", "samples")
os.makedirs(out, exist_ok=True)
rng = np.random.default_rng(7)


def scene(w=640, h=480):
    y, x = np.mgrid[:h, :w]
    base = np.stack([90 + 80 * np.sin(x / 70), 110 + 70 * np.cos(y / 55), 140 + 50 * np.sin((x + y) / 90)], -1)
    base += rng.normal(0, 6, base.shape)  # camera-like sensor noise
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for i in range(14):
        cx, cy, r = rng.integers(40, w - 40), rng.integers(40, h - 40), rng.integers(15, 50)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=tuple(int(c) for c in rng.integers(30, 230, 3)))
    return img


ASSETS = os.path.join(os.path.dirname(__file__), "assets")


def photo(name="coffee.png", sigma=5.0):
    """A real photograph plus camera-like sensor noise (our stand-in for 'a picture taken with a phone')."""
    im = Image.open(os.path.join(ASSETS, name)).convert("RGB")
    a = np.asarray(im, dtype=np.float64) + rng.normal(0, sigma, (im.height, im.width, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


a = photo()
a.save(os.path.join(out, "1_authentic_like.jpg"), quality=92)

b = photo()  # spliced: a smooth, noise-free patch from another photo pasted in
other = Image.open(os.path.join(ASSETS, "chelsea.png")).convert("RGB").crop((90, 30, 290, 190)).filter(ImageFilter.GaussianBlur(1.0))
b.paste(other, (330, 150))
b.save(os.path.join(out, "2_spliced.jpg"), quality=92)

c = photo()  # clone-stamped region
c.paste(c.crop((60, 60, 220, 200)), (380, 230))
c.save(os.path.join(out, "3_cloned_region.png"))

e = scene(512, 512).filter(ImageFilter.GaussianBlur(1.2))  # smooth, 512x512, AI-tagged
info = PngImagePlugin.PngInfo()
info.add_text("parameters", "a dreamy landscape, Steps: 30, Sampler: Euler a, Model: stable diffusion xl")
e.save(os.path.join(out, "4_ai_generated_tagged.png"), pnginfo=info)
print("Samples written to", os.path.abspath(out))
