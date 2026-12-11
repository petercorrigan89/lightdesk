"""Draws the app icon (the ring: three glowing bulbs, like the Sofa light) as PNGs.
Needs numpy and OpenCV (pip install opencv-python, which the desk itself does not use).
Run from app/:  python tools/make_icon.py"""
import cv2
import numpy as np

BG = (13, 14, 18)
# (x, y, glow radius, core colour, glow colour, dot radius, dot colour) on a 160-unit tile, from the v5 sketch
BULBS = [
    (80, 40, 34, (255, 243, 220), (255, 176, 74), 7, (255, 248, 236)),   # amber, brightest, at the top
    (45, 100, 30, (232, 255, 251), (47, 211, 192), 6, (217, 255, 249)),  # teal, mid, bottom left
    (115, 100, 28, (255, 217, 238), (208, 54, 138), 5, (255, 208, 232)),  # magenta, darkest, bottom right
]

def render(size, scale=1.0, background=True):
    u = size / 160 * scale
    off = size / 2 - 80 * u
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) + 0.5
    rgb = np.zeros((size, size, 3), np.float32)
    alpha = np.zeros((size, size), np.float32)
    if background:
        rgb[:] = np.array(BG, np.float32) / 255
        alpha[:] = 1
    def over(colour, a):
        nonlocal rgb, alpha
        c = np.array(colour, np.float32) / 255
        rgb = rgb * (1 - a[..., None]) + c * a[..., None]
        alpha = a + alpha * (1 - a)
    def screen(colour, a):
        nonlocal rgb, alpha
        c = np.array(colour, np.float32) / 255 * a[..., None]
        rgb = 1 - (1 - rgb) * (1 - c)
        alpha = np.maximum(alpha, a)
    # the faint ring the bulbs sit on
    d = np.hypot(xx - (off + 80 * u), yy - (off + 80 * u))
    over((38, 42, 52), np.clip(1.5 * u - np.abs(d - 44 * u), 0, 1))
    for x, y, r, core, glow, _, _ in BULBS:
        t = np.hypot(xx - (off + x * u), yy - (off + y * u)) / (r * u)
        # gradient: core at the centre, glow colour at 35%, fading out by the edge
        k = np.clip(t / 0.35, 0, 1)[..., None]
        col = np.array(core, np.float32) * (1 - k) + np.array(glow, np.float32) * k
        a = np.where(t < 0.35, 1.0, np.clip((1 - t) / 0.65, 0, 1)) ** 1.4
        c = col / 255 * a[..., None]
        rgb = 1 - (1 - rgb) * (1 - c)
        alpha = np.maximum(alpha, a)
    for x, y, _, _, _, dr, dot in BULBS:
        t = np.hypot(xx - (off + x * u), yy - (off + y * u))
        over(dot, np.clip(dr * u - t + 0.5, 0, 1))
    if not background:
        # the glows were built up from black, so divide out the coverage to store plain colour
        rgb = np.where(alpha[..., None] > 0.002, np.clip(rgb / np.maximum(alpha[..., None], 0.002), 0, 1), 0)
    img = np.dstack([rgb[..., ::-1], alpha]) * 255
    return np.clip(img, 0, 255).round().astype(np.uint8)

cv2.imwrite("assets/icon/icon.png", render(1024))                                   # full tile
cv2.imwrite("assets/icon/foreground.png", render(1024, scale=0.65, background=False))  # Android adaptive, inside the safe zone
print("done")
