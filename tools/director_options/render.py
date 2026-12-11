"""Draws an option's frames as a dark, captioned, silent virtual-room clip (H.264 .mp4, no audio track).
numpy draws the room; ffmpeg adds the text and encodes. Nothing opens on screen."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from tools.director_options.options import BAR_N, LIGHTS

W, H = 960, 540
BG = np.array([0.012, 0.012, 0.016])
POS = {"ceiling1": (300, 110), "ceiling2": (480, 110), "ceiling3": (660, 110),
       "sconceL": (160, 228), "sconceR": (800, 228),
       "island": (330, 318), "island2": (470, 318), "hall1": (700, 318), "hall2": (830, 318)}
LABEL = {"ceiling1": "ceiling 1", "ceiling2": "ceiling 2", "ceiling3": "ceiling 3", "sconceL": "sconce left",
         "sconceR": "sconce right", "island": "island", "island2": "island 2", "hall1": "hall 1", "hall2": "hall 2"}
BAR_X0, BAR_X1, BAR_Y = 330, 630, 250
TL_X0, TL_X1, TL_Y0, TL_Y1 = 40, 920, 400, 448
CORE, SIG = 15, 30
FONT = "C\\:/Windows/Fonts/segoeui.ttf"
_FFMPEG_FALLBACK = (Path.home() / "AppData/Local/Microsoft/WinGet/Packages/"
                    "Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.1-full_build/bin/ffmpeg.exe")


def ffmpeg() -> str:
    return shutil.which("ffmpeg") or str(_FFMPEG_FALLBACK)


def _kernel():
    r = 3 * SIG
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    d = np.hypot(x, y)
    glow = 0.45 * np.exp(-(d ** 2) / (2 * SIG ** 2))
    core = np.clip(CORE + 0.5 - d, 0, 1)
    return np.maximum(glow, core), (d >= CORE + 1) & (d < CORE + 2.2), r


KERNEL, RING, KR = _kernel()
KERNEL = KERNEL.astype(np.float32)
LUT = (np.linspace(0, 1, 4096) ** (1 / 2.2) * 255).astype(np.uint8)


def _static(trace, build, drops, t0, t1):
    """The frame's fixed parts: background, light outlines, TV, timeline traces."""
    img = np.tile(BG, (H, W, 1)).astype(np.float32)
    for cx, cy in POS.values():
        sl = img[cy - KR:cy + KR + 1, cx - KR:cx + KR + 1]
        sl[RING] = 0.05
    img[178:236, 390:571] = 0.02                                  # TV
    img[178:236, [390, 570]] = 0.06
    img[[178, 235], 390:571] = 0.06
    img[BAR_Y - 1:BAR_Y + 9, BAR_X0 - 1:BAR_X1 + 1] = 0.025
    img[TL_Y0:TL_Y1 + 1, TL_X0:TL_X1] = 0.02
    n = len(trace)
    xs = np.linspace(TL_X0, TL_X1 - 1, n).astype(int)
    for arr, shade in ((build, 0.3), (trace, 0.85)):           # dim line = build amount, bright line = room brightness
        ys = (TL_Y1 - np.clip(arr, 0, 1) * (TL_Y1 - TL_Y0 - 2)).astype(int)
        for k in range(n - 1):
            lo, hi = sorted((ys[k], ys[k + 1]))
            img[lo:hi + 2, xs[k]:xs[k + 1] + 1] = shade
    for d in drops:
        x = int(TL_X0 + (d - t0) / (t1 - t0) * (TL_X1 - TL_X0))
        img[TL_Y0 - 6:TL_Y1 + 1, x:x + 2] = 1.0
    return img


def _wrap(s: str, width=112):
    words, lines, cur = s.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    return lines[:2]


class _Texts:
    """drawtext filters reading each text from its own file, so no caption needs filter escaping."""

    def __init__(self, folder: Path):
        self.folder, self.n, self.filters = folder, 0, []

    def add(self, txt, x, y, size, shade=0.85, enable=None):
        self.n += 1
        f = self.folder / f"t{self.n}.txt"
        f.write_text(txt, encoding="utf-8")
        path = f.as_posix().replace(":", r"\:")
        c = f"0x{int(shade * 255):02x}{int(shade * 255):02x}{int(shade * 255):02x}"
        en = f":enable='{enable}'" if enable else ""
        self.filters.append(f"drawtext=fontfile='{FONT}':expansion=none:textfile='{path}':x={x}:y={y}"
                            f":fontsize={size}:fontcolor={c}{en}")


def render(out: Path, title: str, subtitle: str, frames, results, build, drops, fps: int, legend: str):
    """frames: analyse.Frame list; results: (lights dict, bar array, caption) per frame."""
    t0, t1 = frames[0].t, frames[-1].t
    trace = np.array([max(max(v.max() for v in lt.values()), bar.max()) for lt, bar, _ in results])
    base = _static(trace, build, drops, t0, t1)
    tmp = Path(tempfile.mkdtemp(prefix="director-options-"))
    tx = _Texts(tmp)
    put = tx.add
    put(title, 20, 10, 22, 0.95)
    put(subtitle, 20, 38, 14, 0.6)
    put("sketch, not to scale - top row ceiling, middle row walls and the bar under the TV, "
        "bottom row kitchen and hall", 20, 58, 13, 0.5)
    put("TV", 470, 196, 14, 0.4)
    put("bar (108 LEDs)", 436, 262, 13, 0.55)
    for n, (cx, cy) in POS.items():
        put(LABEL[n], cx - 4 * len(LABEL[n]), cy + 36, 13, 0.6)
    put("bright line = room brightness, dim line = build amount", TL_X0, TL_Y0 - 22, 13, 0.6)
    for d in drops:
        x = int(TL_X0 + (d - t0) / (t1 - t0) * (TL_X1 - TL_X0))
        put("DROP", x + 5, TL_Y0 - 6, 13, 0.95)
    s = int(t0 // 10 + 1) * 10
    while s < t1:
        x = int(TL_X0 + (s - t0) / (t1 - t0) * (TL_X1 - TL_X0))
        put(f"{s // 60}:{s % 60:02d}", x - 12, TL_Y1 + 3, 11, 0.45)
        s += 10
    put(legend, 20, 506, 13, 0.55)
    # caption segments
    seg_start, cur = 0, results[0][2]
    for i in range(1, len(results) + 1):
        cap = results[i][2] if i < len(results) else None
        if cap != cur:
            a, b = seg_start / fps, i / fps
            for k, line in enumerate(_wrap(cur)):
                put(line, 20, 462 + 20 * k, 17, 0.95, f"between(t,{a:.3f},{b - 0.001:.3f})")
            seg_start, cur = i, cap
    script = tmp / "filters.txt"
    script.write_text(",\n".join(tx.filters), encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(fps), "-i", "-", "-/vf", str(script), "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-crf", "20", "-movflags", "+faststart", str(out)]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=flags)
    xs = np.linspace(TL_X0, TL_X1 - 1, len(results)).astype(int)
    bar_idx = np.linspace(0, BAR_N - 1e-6, BAR_X1 - BAR_X0).astype(int)
    try:
        for i, (lights, bar, _) in enumerate(results):
            img = base.copy()
            for n in LIGHTS:
                cx, cy = POS[n]
                col = np.clip(lights[n], 0, 1)
                img[cy - KR:cy + KR + 1, cx - KR:cx + KR + 1] += KERNEL[..., None] * col
            strip = np.clip(bar, 0, 1)[bar_idx]
            img[BAR_Y:BAR_Y + 8, BAR_X0:BAR_X1] = strip[None]
            for dy in range(1, 22):                              # the bar's glow on the floor and the wall
                g = 0.35 * np.exp(-dy / 7)
                img[BAR_Y - dy, BAR_X0:BAR_X1] += strip * g
                img[BAR_Y + 7 + dy, BAR_X0:BAR_X1] += strip * g
            img[TL_Y0:TL_Y1 + 1, xs[i]:xs[i] + 2] = 0.95           # cursor
            q = (np.clip(img, 0, 1) * 4095).astype(np.uint16)
            proc.stdin.write(LUT[q].tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
        shutil.rmtree(tmp, ignore_errors=True)
    if proc.returncode:
        raise RuntimeError(f"ffmpeg failed for {out.name}")
