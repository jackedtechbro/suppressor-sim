"""Draws the stair-step vs cut-cell comparison for a bullet in a baffle bore, from the real dimensions."""
import math
import sys

out = sys.argv[1]
rb, ro = 4.51, 5.01   # bullet radius, baffle-bore radius (mm): 0.5 mm radial gap
h = float(sys.argv[2]) if len(sys.argv) > 2 else 0.25   # cell size (mm)
n = math.ceil(5.5 / h)  # cells per side, about 5.5 mm
S = round(528 / n)      # px per cell
sub = 24              # subsamples per cell edge for the exact fraction

exact_area = math.pi / 4 * (ro**2 - rb**2)
cells = []
stair_area = 0.0
for j in range(n):
    for i in range(n):
        x0, y0 = i * h, j * h
        c = 0
        for a in range(sub):
            for b in range(sub):
                r = math.hypot(x0 + (a + 0.5) * h / sub, y0 + (b + 0.5) * h / sub)
                c += rb <= r <= ro
        frac = c / sub / sub
        rc = math.hypot(x0 + h / 2, y0 + h / 2)
        fluid = rb <= rc <= ro
        if fluid:
            stair_area += h * h
        cells.append((i, j, frac, fluid, rc))

# Share of directions where no stair-step gas cell lies across the gap.
blocked, N = 0, 2000
for k in range(N):
    th = (k + 0.5) / N * math.pi / 2
    open_here = False
    for m in range(50):
        r = rb + (m + 0.5) / 50 * (ro - rb)
        i, j = int(r * math.cos(th) / h), int(r * math.sin(th) / h)
        rc = math.hypot((i + 0.5) * h, (j + 0.5) * h)
        if rb <= rc <= ro:
            open_here = True
            break
    blocked += not open_here

# Stair-step gas cells met along each radial line, to show how the gap width jumps around the circle.
fluid_set = {(i, j) for (i, j, _, fl, _) in cells if fl}
widths = []
for k in range(N):
    th = (k + 0.5) / N * math.pi / 2
    seen = set()
    for m in range(400):
        r = rb - 2 * h + (m + 0.5) / 400 * (ro - rb + 4 * h)
        ij = (int(r * math.cos(th) / h), int(r * math.sin(th) / h))
        if ij in fluid_set:
            seen.add(ij)
    widths.append(len(seen))
print(f"h={h}: stair gas cells across the gap: min {min(widths)}, max {max(widths)}, true {(ro-rb)/h:.1f}")

ratio = stair_area / exact_area
blk = blocked / N

BUL, BAF, GAS, INK = "#5b6b7a", "#a7afb6", "#f0a24a", "#1d2730"
W = n * S
pad, top, gutter = 40, 70, 60


def panel(ox, title, mode):
    s = [f'<g transform="translate({ox},{top})">',
         f'<text x="0" y="-34" font-size="18" font-weight="600" fill="{INK}">{title}</text>']
    for (i, j, frac, fluid, rc) in cells:
        x, y = i * S, W - (j + 1) * S
        body = BUL if rc < (rb + ro) / 2 else BAF
        if mode == "stair":
            s.append(f'<rect x="{x}" y="{y}" width="{S}" height="{S}" fill="{GAS if fluid else body}"/>')
        else:
            s.append(f'<rect x="{x}" y="{y}" width="{S}" height="{S}" fill="{body}"/>')
            if frac > 0:
                s.append(f'<rect x="{x}" y="{y}" width="{S}" height="{S}" fill="{GAS}" fill-opacity="{frac:.3f}"/>')
    for k in range(n + 1):
        s.append(f'<line x1="{k*S}" y1="0" x2="{k*S}" y2="{W}" stroke="#fff" stroke-opacity=".4"/>')
        s.append(f'<line x1="0" y1="{k*S}" x2="{W}" y2="{k*S}" stroke="#fff" stroke-opacity=".4"/>')
    for r in (rb, ro):
        R = r / h * S
        s.append(f'<path d="M {R:.1f} {W} A {R:.1f} {R:.1f} 0 0 0 0 {W-R:.1f}" fill="none" stroke="{INK}" stroke-width="1.6"/>')
    s.append(f'<rect width="{W}" height="{W}" fill="none" stroke="{INK}"/>')
    s.append('</g>')
    return "\n".join(s)


x2 = pad + W + gutter
Wt, Ht = x2 + W + pad, top + W + 150
svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {Wt} {Ht}" width="{Wt}" height="{Ht}" font-family="-apple-system, Segoe UI, Helvetica, Arial, sans-serif">
<rect width="100%" height="100%" fill="#fff"/>
{panel(pad, "Stair-step cells: each cell is all gas or all solid", "stair")}
{panel(x2, "Cut cells: each cell keeps its exact open fraction", "cut")}
<text x="{pad}" y="{top+W+28}" font-size="15" fill="{INK}">Average gas area {ratio*100:.0f}% of the true gap, but the gap is</text>
<text x="{pad}" y="{top+W+48}" font-size="15" fill="{INK}">{min(widths)} to {max(widths)} cells wide where it should be {(ro-rb)/h:.0f}.</text>
<text x="{x2}" y="{top+W+28}" font-size="15" fill="{INK}">Each cell stores how much of it is open,</text>
<text x="{x2}" y="{top+W+48}" font-size="15" fill="{INK}">so the gap's area and shape are kept.</text>
<g transform="translate({pad},{top+W+94})" font-size="14" fill="{INK}">
<rect y="-12" width="16" height="16" fill="{BUL}"/><text x="24" y="1">Bullet, 9.02 mm</text>
<rect x="170" y="-12" width="16" height="16" fill="{BAF}"/><text x="194" y="1">Baffle, 10.02 mm bore</text>
<rect x="370" y="-12" width="16" height="16" fill="{GAS}"/><text x="394" y="1">Gas in the 0.5 mm gap</text>
<text y="30" fill="#5b6b7a">A quarter of the bore seen down the axis, on a {h} mm grid. Black arcs are the true surfaces.</text>
</g>
</svg>'''
with open(out, "w") as f:
    f.write(svg)
print(f"stair/exact gas area = {ratio:.3f}; blocked share of circle = {blk:.3f}")
