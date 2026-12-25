"""Compare plot polygons before and after an internal inspection.

Matches plots by ``plot_id`` and classifies each one:

- ``giu_nguyen`` (unchanged): border moved at most ``keep_m`` and area within ``keep_area``
- ``sua_nho`` (small fix): border moved at most ``small_m`` and overlap (IoU) at least ``small_iou``
- ``sua_lon`` (large fix or redraw): anything bigger
- ``moi`` (new): only in the new file
- ``mat`` (missing): only in the old file. A plot must never silently disappear;
  removing one is recorded in the new file with ``trang_thai = bo`` or ``gop``.

"Border moved" is the Hausdorff distance in metres: the farthest any point of
one border is from the other border. It answers "how far off was the old
polygon at its worst point", which is what a field engineer can picture.

If the new file carries the engineer's own ``trang_thai`` (giu / sua / ve_lai /
moi / gop / bo), it is checked against the geometry: "kept" but moved 30 m, or
"fixed" but identical, is flagged. Those mismatches are data-entry slips worth
a phone call, the same way a dedup review checks a steward's decision.
"""

from .plot_qa import prepare

DEFAULTS = dict(keep_m=5.0, keep_area=0.10, small_m=20.0, small_iou=0.80)

# Engineer's status -> geometry classes that agree with it.
AGREES = {
    "giu": {"giu_nguyen"},
    "sua": {"sua_nho", "sua_lon"},
    "ve_lai": {"sua_nho", "sua_lon"},
    "moi": {"moi"},
    "gop": {"giu_nguyen", "sua_nho", "sua_lon"},
    "bo": {"giu_nguyen", "sua_nho", "sua_lon"},
}


def _index(features):
    out = {}
    for p in prepare(features):
        if p["plot_id"] in out:
            raise ValueError(f"plot_id lặp trong cùng một file: {p['plot_id']}")
        out[p["plot_id"]] = p
    return out


def classify(old, new, cfg=None):
    cfg = {**DEFAULTS, **(cfg or {})}
    a, b = old["geom_m"], new["geom_m"]
    if a.is_empty or b.is_empty:
        return dict(loai="sua_lon", lech_m=None, iou=None, doi_dt=None)
    lech = a.hausdorff_distance(b)
    inter = a.intersection(b).area
    union = a.union(b).area
    iou = inter / union if union else 0.0
    doi = (b.area - a.area) / a.area if a.area else None
    if lech <= cfg["keep_m"] and doi is not None and abs(doi) <= cfg["keep_area"]:
        loai = "giu_nguyen"
    elif lech <= cfg["small_m"] and iou >= cfg["small_iou"]:
        loai = "sua_nho"
    else:
        loai = "sua_lon"
    return dict(loai=loai, lech_m=round(lech, 1), iou=round(iou, 3), doi_dt=round(doi, 3) if doi is not None else None)


def compare(old_features, new_features, cfg=None):
    old, new = _index(old_features), _index(new_features)
    rows = []
    for pid in sorted(set(old) | set(new)):
        o, n = old.get(pid), new.get(pid)
        tt = str(((n or {}).get("props") or {}).get("trang_thai") or "").strip().lower()
        if o and n:
            r = classify(o, n, cfg)
        elif n:
            r = dict(loai="moi", lech_m=None, iou=None, doi_dt=None)
        else:
            r = dict(loai="mat", lech_m=None, iou=None, doi_dt=None)
        r.update(plot_id=pid, trang_thai=tt,
                 dt_cu_ha=round(o["area_ha"], 4) if o else None,
                 dt_moi_ha=round(n["area_ha"], 4) if n else None)
        canh_bao = []
        if r["loai"] == "mat":
            canh_bao.append("Có trong bản cũ, mất ở bản mới mà không ghi bỏ/gộp")
        elif tt and tt in AGREES and r["loai"] not in AGREES[tt]:
            canh_bao.append(f"Ghi '{tt}' nhưng hình cho thấy '{r['loai']}'")
        elif tt and tt not in AGREES:
            canh_bao.append(f"trang_thai lạ: '{tt}'")
        elif not tt and n:
            canh_bao.append("Chưa ghi trang_thai")
        r["canh_bao"] = " | ".join(canh_bao)
        rows.append(r)
    return rows


def summary(rows):
    from collections import Counter
    c = Counter(r["loai"] for r in rows)
    ha_cu = sum(r["dt_cu_ha"] or 0 for r in rows)
    ha_moi = sum(r["dt_moi_ha"] or 0 for r in rows if r["trang_thai"] not in ("bo",))
    return dict(dem=dict(c), canh_bao=sum(1 for r in rows if r["canh_bao"]), ha_cu=ha_cu, ha_moi=ha_moi)
