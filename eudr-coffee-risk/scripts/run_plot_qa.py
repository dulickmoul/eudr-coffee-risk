"""Check a whole portfolio of plot polygons and list the ones a person should look at first.

    python scripts/run_plot_qa.py PLOTS.geojson OUT_DIR
        [--osm OSM.geojson]          # OpenStreetMap extract (QGIS QuickOSM: building, highway, natural=water)
        [--whisp WHISP_SCORED.csv]   # run_whisp.py output with plot_id + risk_tier
        [--records HO_SO.csv]        # plot_id, dien_tich_khai_ha, san_luong_kg, so_cay (any may be blank)

Writes OUT_DIR/plot_qa.csv (one row per plot, worst first) and OUT_DIR/plot_qa_summary.txt.

No satellite imagery is downloaded here. Esri World Imagery terms forbid
systematically harvesting tiles, and commercial use needs a licence, so a
sourcing company cannot bulk-download it without one.

Real plots, sales volumes and the outputs are company and farmer data: run on
the company laptop, never commit them (data/real/ is gitignored).
"""

import argparse
import csv
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from eudr_risk import plot_qa, plots  # noqa: E402

COLUMNS = ["plot_id", "priority", "flags", "ghi_chu", "area_ha", "cf_uoc_3x3", "cf_uoc_3x2_5",
           "whisp_tier", "dien_tich_khai_ha", "ty_le_ve_khai", "nang_suat_t_ha", "cay_ha_khai", "details"]


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("plots")
    ap.add_argument("out_dir")
    ap.add_argument("--osm")
    ap.add_argument("--whisp")
    ap.add_argument("--records")
    a = ap.parse_args(argv)

    fc, _ = plots.load_plots(a.plots)
    osm = plots.load_geojson(a.osm)["features"] if a.osm else None
    tiers = {r["plot_id"]: r.get("risk_tier", "") for r in read_csv(a.whisp)} if a.whisp else None
    records = {r["plot_id"]: r for r in read_csv(a.records)} if a.records else None

    rows = plot_qa.run(fc["features"], osm, tiers, records)

    os.makedirs(a.out_dir, exist_ok=True)
    with open(os.path.join(a.out_dir, "plot_qa.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    flagged = [r for r in rows if r["flags"]]
    count = Counter(f for r in rows for f in r["flags"].split(";") if f)
    area = sum(r["area_ha"] for r in rows)
    lines = [
        f"Số vườn: {n}   tổng diện tích vẽ: {area:,.1f} ha",
        f"Vườn có ít nhất một cờ: {len(flagged)} ({len(flagged) / n:.0%})",
        "",
        "Cờ (một vườn có thể nhiều cờ):",
    ]
    for code, (wgt, note) in sorted(plot_qa.FLAGS.items(), key=lambda kv: -kv[1][0]):
        if count[code]:
            lines.append(f"  {code:<17} {count[code]:>6}  (trọng số {wgt})  {note}")
    lines += ["", f"Cà phê ƯỚC TÍNH theo diện tích: ~{sum(r['cf_uoc_3x3'] for r in rows):,} cây (3 x 3 m), "
              f"~{sum(r['cf_uoc_3x2_5'] for r in rows):,} cây (3 x 2,5 m). Chưa trừ chỗ trống, cây xen."]
    if records:
        share, k = plot_qa.round_share(records)
        if share is not None:
            lines.append(f"Diện tích khai là số tròn (0,5, 1, 1,5...): {share:.0%} trong {k} vườn có khai"
                         " -> nhiều khả năng là ước miệng, chỉ dùng bắt lỗi thô.")
    lines += ["", "Cờ là để XEM LẠI, không phải kết luận vườn sai. Xem từ trên xuống trong plot_qa.csv."]
    text = "\n".join(lines)
    open(os.path.join(a.out_dir, "plot_qa_summary.txt"), "w", encoding="utf-8").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
