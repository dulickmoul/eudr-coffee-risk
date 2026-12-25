"""Compare plot polygons before and after an internal inspection.

    python scripts/run_plot_diff.py BAN_CU.geojson BAN_MOI.geojson OUT_DIR

Both files need ``plot_id``. The new file may carry ``trang_thai`` (giu / sua /
ve_lai / moi / gop / bo), ``ly_do``, ``nguoi_kiem``, ``ngay_kiem``.
Writes OUT_DIR/plot_diff.csv and prints a summary. Run on the company laptop:
real plots never go into the repo.
"""

import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from eudr_risk import plot_diff, plots  # noqa: E402

COLS = ["plot_id", "loai", "trang_thai", "canh_bao", "lech_m", "iou", "doi_dt", "dt_cu_ha", "dt_moi_ha"]
TEN = {"giu_nguyen": "Giữ nguyên", "sua_nho": "Sửa nhỏ", "sua_lon": "Sửa lớn / vẽ lại",
       "moi": "Vẽ mới", "mat": "MẤT (không ghi lý do)"}


def main(argv=None):
    a = (argv or sys.argv[1:])
    if len(a) != 3:
        sys.exit(__doc__)
    old = plots.load_geojson(a[0])["features"]
    new = plots.load_geojson(a[1])["features"]
    rows = plot_diff.compare(old, new)
    os.makedirs(a[2], exist_ok=True)
    rows.sort(key=lambda r: (not r["canh_bao"], r["loai"] == "giu_nguyen", r["plot_id"]))
    with open(os.path.join(a[2], "plot_diff.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    s = plot_diff.summary(rows)
    print(f"Tổng: {len(rows)} vườn")
    for k in ("giu_nguyen", "sua_nho", "sua_lon", "moi", "mat"):
        print(f"  {TEN[k]:<24} {s['dem'].get(k, 0):>6}")
    print(f"Diện tích: {s['ha_cu']:,.2f} ha -> {s['ha_moi']:,.2f} ha (không tính vườn ghi 'bo')")
    print(f"Cảnh báo cần xem: {s['canh_bao']} (nằm đầu file plot_diff.csv)")
    print("Sau khi so: chạy run_plot_qa.py trên bản mới để kiểm tra chồng lấn với vườn hàng xóm.")


if __name__ == "__main__":
    main()
