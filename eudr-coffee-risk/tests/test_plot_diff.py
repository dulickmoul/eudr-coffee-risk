# -*- coding: utf-8 -*-
"""Tests for before/after inspection comparison. Synthetic plots, no network.

    python tests/test_plot_diff.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from eudr_risk import plot_diff

FAILS = []
CHECKS = [0]


def check(label, got, want):
    CHECKS[0] += 1
    if got != want:
        FAILS.append(f"{label}: got {got!r}, want {want!r}")


DY = 1 / 110_600
DX = 1 / (111_320 * 0.98)
X, Y = 108.05, 11.55


def sq(pid, dx_m=0, dy_m=0, w=100, h=100, **props):
    x0, y0 = X + dx_m * DX, Y + dy_m * DY
    x1, y1 = x0 + w * DX, y0 + h * DY
    return {"type": "Feature", "properties": {"plot_id": pid, **props},
            "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}


OLD = [sq("A"), sq("B", 500), sq("C", 1000), sq("D", 1500), sq("E", 2000), sq("F", 2500)]
NEW = [
    sq("A", 2, 0, trang_thai="giu"),                  # 2 m GPS jitter: unchanged
    sq("B", 500, 0, w=110, trang_thai="sua"),         # one side pushed out 10 m: small fix
    sq("C", 1000 + 60, 0, trang_thai="ve_lai"),       # moved 60 m: large fix
    sq("D", 1500, 0, w=140, trang_thai="giu"),        # says kept, but grew 40%: slip
    sq("G", 3000, trang_thai="moi"),                  # new plot
    sq("F", 2500, 0, trang_thai="bo"),                # removed, recorded
    # E missing entirely
]

r = {x["plot_id"]: x for x in plot_diff.compare(OLD, NEW)}

check("A unchanged", r["A"]["loai"], "giu_nguyen")
check("A no warning", r["A"]["canh_bao"], "")
check("A shift ~2 m", 1.5 <= r["A"]["lech_m"] <= 2.5, True)
check("B small fix", r["B"]["loai"], "sua_nho")
check("B area +10%", r["B"]["doi_dt"], 0.1)
check("B no warning", r["B"]["canh_bao"], "")
check("C large fix", r["C"]["loai"], "sua_lon")
check("C no warning", r["C"]["canh_bao"], "")
check("D geometry says large", r["D"]["loai"], "sua_lon")
check("D status slip flagged", "Ghi 'giu'" in r["D"]["canh_bao"], True)
check("G new", r["G"]["loai"], "moi")
check("G no warning", r["G"]["canh_bao"], "")
check("E missing flagged", (r["E"]["loai"], bool(r["E"]["canh_bao"])), ("mat", True))
check("F removal recorded: no warning", r["F"]["canh_bao"], "")
s = plot_diff.summary(list(r.values()))
check("summary counts", s["dem"], {"giu_nguyen": 2, "sua_nho": 1, "sua_lon": 2, "moi": 1, "mat": 1})
check("removed plot not counted in new area", round(s["ha_moi"], 2), round(1 + 1.1 + 1 + 1.4 + 1, 2))

no_status = plot_diff.compare([sq("A")], [sq("A")])
check("missing status flagged", no_status[0]["canh_bao"], "Chưa ghi trang_thai")

try:
    plot_diff.compare([sq("A"), sq("A", 300)], [sq("A")])
    check("duplicate id raises", False, True)
except ValueError:
    check("duplicate id raises", True, True)

if FAILS:
    print(f"FAIL {len(FAILS)}/{CHECKS[0]}")
    for f in FAILS:
        print("  " + f)
    if __name__ == "__main__":
        sys.exit(1)
elif __name__ == "__main__":
    print(f"OK {CHECKS[0]} checks")


def test_plot_diff():
    assert not FAILS, FAILS
