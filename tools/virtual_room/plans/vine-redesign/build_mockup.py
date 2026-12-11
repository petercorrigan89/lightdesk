"""Build the vine redesign mock-up page (one self-contained HTML file).

Usage:  python -I build_mockup.py <walls_dir> <before_dir> <out.html>
  walls_dir   folder holding dj.jpg and dining.jpg (500 px per metre, full wall)
  before_dir  folder holding before-djwall.jpg and before-diningwall.jpg
Prints the strand budget (lengths, LEDs, frame rate) so the plan and page agree.
Geometry lives here; the page only renders it. The page holds photos of the home, so it stays out of git
(photos/mockup.html, gitignored).
"""
import base64, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
STEP = 0.02          # one light sample every 2 cm along the strand
PX_PER_M = 160       # COB WS2812, 160 pixels per metre
WIRE_FPS = 800000 / 24  # WS2812 frames per second per pixel, before overhead


def catmull(pts, per=40):
    out = []
    P = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(per):
            t = k / per
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t
                                    + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    out.append(tuple(pts[-1]))
    return out


def resample(line, step):
    out, acc = [line[0]], 0.0
    for a, b in zip(line, line[1:]):
        seg = math.dist(a, b)
        while acc + seg >= step:
            t = (step - acc) / seg
            a = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            out.append(a)
            seg = math.dist(a, b)
            acc = 0.0
        acc += seg
    return out


def build_route():
    route = json.load(open(os.path.join(HERE, "route.json"), encoding="utf-8"))
    art = route["art"]
    over = set(route["over"])

    def inside(s, h):
        for name, s0, s1, h0, h1 in art:
            if s0 <= s <= s1 and h0 <= h <= h1:
                return name
        return None

    strands = []
    for st in route["strands"]:
        samples = resample(catmull(st["pts"]), STEP)
        rows, crossed = [], []
        for s, h in samples:
            name = inside(s, h)
            flag = 0 if name is None else (2 if name in over else 1)  # 0 open wall, 1 behind art (off), 2 over art (on)
            rows.append([round(s, 4), round(h, 4), flag])
            if name and (not crossed or crossed[-1][0] != name):
                crossed.append((name, "over" if flag == 2 else "behind"))
        length = (len(samples) - 1) * STEP
        hidden = sum(1 for r in rows if r[2] == 1) * STEP
        strands.append({"out": st["out"], "name": st["name"], "len": round(length, 2),
                        "hidden": round(hidden, 2), "crossed": crossed, "samples": rows,
                        "parent": st.get("parent"), "pts": st["pts"]})

    # colour position u: continuous along the main runner, branches pick up where they leave it
    by_out = {s["out"]: s for s in strands}
    for st in strands:
        st["u0"] = 0.0
    for st in strands:
        if st["out"] in (2, 3, 4):
            parent = by_out[1 if st["out"] in (2, 3) else 2]
            s0, h0 = st["samples"][0][:2]
            k = min(range(len(parent["samples"])),
                    key=lambda i: (parent["samples"][i][0] - s0) ** 2 + (parent["samples"][i][1] - h0) ** 2)
            st["u0"] = round(parent["u0"] + k * STEP, 3)
    route["strands"] = strands
    return route


def b64(path):
    return "data:image/jpeg;base64," + base64.b64encode(open(path, "rb").read()).decode()


def main():
    walls_dir, before_dir, out_path = sys.argv[1:4]
    route = build_route()
    total = 0.0
    print("Out  length  LEDs  behind-art  fps(theory)  crosses")
    for st in route["strands"]:
        px = round(st["len"] * PX_PER_M)
        total += st["len"]
        st["px"] = px
        st["fps"] = int(WIRE_FPS / px)
        print(f"{st['out']:>3}  {st['len']:5.2f} m  {px:4d}  {st['hidden']:4.2f} m     {st['fps']:3d}        "
              + ", ".join(f"{n} ({k})" for n, k in st["crossed"]))
    print(f"total {total:.2f} m, {round(total * PX_PER_M)} LEDs")
    html = open(os.path.join(HERE, "photos", "mockup.html"), encoding="utf-8").read()
    html = (html.replace("/*ROUTE*/null", json.dumps(route, separators=(",", ":")))
                .replace("__DJ__", b64(os.path.join(walls_dir, "dj.jpg")))
                .replace("__DINING__", b64(os.path.join(walls_dir, "dining.jpg")))
                .replace("__BEFORE_DJ__", b64(os.path.join(before_dir, "before-djwall.jpg")))
                .replace("__BEFORE_DINING__", b64(os.path.join(before_dir, "before-diningwall.jpg"))))
    open(out_path, "w", encoding="utf-8").write(html)
    print("wrote", out_path, f"{len(html) // 1024} KB")


if __name__ == "__main__":
    main()
