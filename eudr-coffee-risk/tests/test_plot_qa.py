# -*- coding: utf-8 -*-
"""Tests for portfolio polygon checks. Synthetic plots only, no network.

    python tests/test_plot_qa.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from eudr_risk import plot_qa

FAILS = []
CHECKS = [0]


def check(label, got, want):
    CHECKS[0] += 1
    if got != want:
        FAILS.append(f"{label}: got {got!r}, want {want!r}")


# ~1 m in degrees near 11.5 N
DY = 1 / 110_600
DX = 1 / (111_320 * 0.98)


def square(pid, x0, y0, side_m, **props):
    x1, y1 = x0 + side_m * DX, y0 + side_m * DY
    return {"type": "Feature", "properties": {"plot_id": pid, **props},
            "geometry": {"type": "Polygon",
                         "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}


X, Y = 108.05, 11.55
F = [
    square("OK", X, Y, 100),                                   # 1 ha, clean
    square("DUP_A", X + 0.01, Y, 100),
    square("DUP_B", X + 0.01 + 2 * DX, Y, 100),                # same plot shifted 2 m
    square("OVL_A", X + 0.02, Y, 100),
    square("OVL_B", X + 0.02 + 80 * DX, Y, 100),               # 20% overlap
    square("TINY", X + 0.03, Y, 15),                           # 0.0225 ha
    square("HUGE", X + 0.04, Y, 500),                          # 25 ha
    square("SWAP", Y, X, 100),                                 # lon/lat swapped
    {"type": "Feature", "properties": {"plot_id": "BOWTIE"},   # self-intersecting
     "geometry": {"type": "Polygon", "coordinates": [[[X, Y + 0.01], [X + 100 * DX, Y + 0.01 + 100 * DY],
                                                       [X + 100 * DX, Y + 0.01], [X, Y + 0.01 + 100 * DY],
                                                       [X, Y + 0.01]]]}},
    square("HOUSE", X, Y + 0.02, 100),
    square("REC", X, Y + 0.03, 100),
    square("RECX10", X, Y + 0.04, 100),
    square("RECLOW", X, Y + 0.05, 100),
    square("ROAD", X, Y + 0.06, 100),
    square("SLV_A", X, Y + 0.07, 100),
    square("SLV_B", X + 99.5 * DX, Y + 0.07, 100),            # 0.5 m sliver overlap (0.5%)
    square("TCH_A", X + 0.01, Y + 0.07, 100),
    square("TCH_B", X + 0.01 + 100 * DX, Y + 0.07, 100),       # shared border
    square("GAP_A", X + 0.02, Y + 0.07, 100),
    square("GAP_B", X + 0.02 + 100.5 * DX, Y + 0.07, 100),     # 0.5 m gap: too close
    square("FAR_A", X + 0.03, Y + 0.07, 100),
    square("FAR_B", X + 0.03 + 103 * DX, Y + 0.07, 100),       # 3 m gap: fine
]

OSM = [
    square("b", X + 10 * DX, Y + 0.02 + 10 * DY, 40, building="yes"),     # 16% of HOUSE
    {"type": "Feature", "properties": {"highway": "tertiary"},
     "geometry": {"type": "LineString", "coordinates": [[X - 0.001, Y + 0.06 + 50 * DY], [X + 0.002, Y + 0.06 + 50 * DY]]}},
    {"type": "Feature", "properties": {"highway": "path"},                  # farm path: ignored
     "geometry": {"type": "LineString", "coordinates": [[X + 0.01, Y + 50 * DY], [X + 0.012, Y + 50 * DY]]}},
]

WHISP = {"OK": "low", "HOUSE": "high", "REC": "more_info_needed"}

RECORDS = {
    "OK": {"dien_tich_khai_ha": "1,3", "san_luong_kg": "2800", "so_cay": "1100"},   # normal guess gap
    "REC": {"dien_tich_khai_ha": "3", "san_luong_kg": "8000"},                      # ratio 0.33, yield 8
    "RECX10": {"dien_tich_khai_ha": "10"},                                          # typed 10 for 1
    "RECLOW": {"dien_tich_khai_ha": "1", "san_luong_kg": "200", "so_cay": "3000"},
}

rows = {r["plot_id"]: r for r in plot_qa.run(F, OSM, WHISP, RECORDS)}


def flags(pid):
    return set(filter(None, rows[pid]["flags"].split(";")))


check("all plots reported", len(rows), len(F))
check("area 1 ha", round(rows["OK"]["area_ha"], 2), 1.0)
check("clean plot: no flags", flags("OK"), set())
check("coffee estimate 3x3", rows["OK"]["cf_uoc_3x3"], 1110)
check("coffee estimate slope", rows["OK"]["cf_uoc_3x2_5"], 1330)
check("normal declared gap is not flagged", "DECLARED_GROSS" in flags("OK"), False)
check("yield computed", rows["OK"]["nang_suat_t_ha"], 2.8)
check("duplicate A", flags("DUP_A"), {"DUPLICATE"})
check("duplicate B names A", "DUP_A" in rows["DUP_B"]["details"], True)
check("overlap", flags("OVL_A"), {"OVERLAP"})
check("overlap share in details", "20.0%" in rows["OVL_B"]["details"], True)
check("sliver overlap is still an overlap", flags("SLV_A"), {"OVERLAP"})
check("sliver overlap names the other plot", "SLV_A" in rows["SLV_B"]["details"], True)
check("shared border: no gap", flags("TCH_A"), {"NO_GAP"})
check("shared border says touching", "chạm nhau" in rows["TCH_B"]["details"], True)
check("0.5 m gap: no gap", flags("GAP_B"), {"NO_GAP"})
check("3 m gap: clean", flags("FAR_A") | flags("FAR_B"), set())
check("duplicate is not also no-gap", "NO_GAP" in flags("DUP_A"), False)
check("tiny", flags("TINY"), {"GEOM_TINY"})
check("huge", flags("HUGE"), {"GEOM_HUGE"})
check("swapped lon/lat", "OUTSIDE_PROVINCE" in flags("SWAP"), True)
check("bow-tie invalid", "GEOM_INVALID" in flags("BOWTIE"), True)
check("building + whisp high", flags("HOUSE"), {"OSM_BUILDING", "WHISP_HIGH"})
check("public road through plot", flags("ROAD"), {"OSM_ROAD"})
check("farm path ignored", "OSM_ROAD" in flags("DUP_A"), False)
check("rec: gross + yield high + more info", flags("REC"), {"DECLARED_GROSS", "YIELD_HIGH", "WHISP_MORE_INFO"})
check("x10 slip", flags("RECX10"), {"DECLARED_UNIT"})
check("low yield + odd density", flags("RECLOW"), {"YIELD_LOW", "TREES_DENSITY"})
order = [r["plot_id"] for r in plot_qa.run(F, OSM, WHISP, RECORDS)]
check("worst first", order[0] in {"HOUSE", "DUP_A", "DUP_B", "SWAP", "BOWTIE"}, True)
check("clean plot after flagged ones", order.index("TINY") < order.index("OK"), True)
share, k = plot_qa.round_share(RECORDS)
check("round-number share", (round(share, 2), k), (0.75, 4))

if True:
    if FAILS:
        print(f"FAIL {len(FAILS)}/{CHECKS[0]}")
        for f in FAILS:
            print("  " + f)
        if __name__ == "__main__":
            sys.exit(1)
    elif __name__ == "__main__":
        print(f"OK {CHECKS[0]} checks")


def test_plot_qa():
    assert not FAILS, FAILS
