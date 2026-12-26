"""Quality checks for a whole portfolio of drawn plot polygons, before anyone trusts them.

No provincial map is public yet, so nothing here compares a plot with an
official boundary. What it does instead uses only what a sourcing team
already holds, plus free layers:

1. the polygons themselves: invalid shape, tiny or huge, outside the province,
   duplicated or overlapping another household's plot;
2. a Whisp result (``run_whisp.py`` output), joined by ``plot_id``;
3. an OpenStreetMap extract (buildings, roads, water) exported locally;
4. derived yield, from sales volume over drawn area;
5. the farmer-declared area, used only to catch gross errors. Declared areas
   are usually a spoken guess given at registration, not a measurement, so a
   20 - 40% gap is expected and is not flagged.

It also writes a coffee-tree estimate (drawn area x planting density) for every
plot. That is an estimate, labelled as one; the counted figure comes from the
internal inspection.

Nothing here decides that a plot is wrong. Each check raises a flag with a
weight, and the plots are sorted so a person looks at the worst first.

Needs ``shapely`` (>= 2) and ``pyproj``.
"""

import math

from pyproj import Transformer
from shapely import make_valid
from shapely.geometry import Polygon, shape
from shapely.ops import transform
from shapely.strtree import STRtree
from shapely.validation import explain_validity

# Equal-area projection centred on the Central Highlands. Lam Dong after the
# 2025 merger spans two UTM zones (48N / 49N meet at 108 E), so a single UTM
# zone would distort plots on one side; an Albers centred here does not.
AEA = "+proj=aea +lat_1=10 +lat_2=13 +lat_0=11.5 +lon_0=108 +datum=WGS84 +units=m +no_defs"
_TO_M = Transformer.from_crs("EPSG:4326", AEA, always_xy=True).transform

# Rough bounding box of the merged Lam Dong province (old Lam Dong + Dak Nong +
# Binh Thuan, from 1/7/2025), padded. A centroid outside it is almost always a
# swapped lon/lat or a point typed in the wrong system, not a real plot.
PROVINCE_BBOX = (106.9, 10.4, 109.1, 12.9)   # lon_min, lat_min, lon_max, lat_max

# Planting density for the coffee estimate (trees/ha). 3 x 3 m and 3 x 2.5 m on
# slopes, as in the handbook (TOT Khuyen nong QG 2018).
DENSITY_FLAT = 1110
DENSITY_SLOPE = 1330

DEFAULTS = dict(
    min_ha=0.05,          # smaller than a house garden: likely a drawing slip
    max_ha=20.0,          # far above a smallholding: likely merged plots
    dup_share=0.90,       # overlap of the smaller plot that counts as the same plot
    overlap_min_m2=0.01,  # any overlap above float noise counts: company rule, no overlap at all
    min_gap_m=1.0,        # neighbouring plots must keep a gap (company rule). 1 m is a PROPOSAL, to confirm
    building_share=0.10,  # share of the plot under OSM buildings
    water_share=0.05,     # share of the plot under OSM water areas
    road_m=30.0,          # metres of public road running through the plot
    yield_high=6.0,       # t green coffee / ha; Di Linh averages 2.5 - 3
    yield_low=0.5,
    declared_ratio=2.0,   # drawn vs declared, either way
    declared_min_gap_ha=0.5,  # and at least this far apart: guesses are rounded to 0.5 ha
    trees_high=2000,      # trees / ha
    trees_low=500,
)

# Flag -> (weight, plain-language note shown to the field team, in Vietnamese).
FLAGS = {
    "GEOM_INVALID": (5, "Polygon tự cắt hoặc hỏng hình, phải vẽ lại"),
    "OUTSIDE_PROVINCE": (5, "Tâm vườn nằm ngoài tỉnh: nghi đảo kinh/vĩ độ hoặc sai hệ tọa độ"),
    "DUPLICATE": (5, "Trùng gần hết với vườn khác: vẽ hai lần hoặc hai hộ khai cùng một vườn"),
    "WHISP_HIGH": (5, "Whisp/pipeline xếp rủi ro cao"),
    "OVERLAP": (3, "Chồng lấn với vườn khác (dù rất nhỏ): sửa ranh, chừa khe"),
    "NO_GAP": (2, "Chạm hoặc sát vườn khác, chưa chừa khe: lùi ranh vào phía mình"),
    "WHISP_MORE_INFO": (2, "Whisp cần thêm bằng chứng"),
    "OSM_BUILDING": (2, "Đè lên nhà/khu dân cư trên OpenStreetMap"),
    "OSM_WATER": (2, "Đè lên sông, hồ trên OpenStreetMap"),
    "OSM_ROAD": (1, "Đường công cộng chạy qua vườn"),
    "GEOM_TINY": (2, "Diện tích quá nhỏ"),
    "GEOM_HUGE": (2, "Diện tích quá lớn: nghi vẽ gộp nhiều vườn"),
    "DECLARED_UNIT": (3, "Lệch với diện tích khai đúng kiểu gõ nhầm đơn vị (x10, x100, m2)"),
    "DECLARED_GROSS": (1, "Lệch với diện tích khai từ gấp đôi trở lên"),
    "YIELD_HIGH": (2, "Năng suất suy ra quá cao: nghi vẽ thiếu hoặc bán gộp vườn khác"),
    "YIELD_LOW": (1, "Năng suất suy ra quá thấp: nghi vẽ thừa hoặc vườn tái canh"),
    "TREES_DENSITY": (1, "Mật độ cây khai bất thường"),
}

ROAD_CLASSES = {"motorway", "trunk", "primary", "secondary", "tertiary",
                "unclassified", "residential"}


def _num(value):
    if value is None:
        return None
    try:
        v = float(str(value).strip().replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def prepare(features):
    """GeoJSON features (with ``plot_id``) -> list of dicts with lon/lat and metric geometry."""
    plots = []
    for f in features:
        props = f.get("properties") or {}
        g = shape(f["geometry"])
        invalid = None
        if g.geom_type in ("Polygon", "MultiPolygon") and not g.is_valid:
            invalid = explain_validity(g)
            g = make_valid(g)
        x0, y0, x1, y1 = g.bounds
        if not (-180 <= x0 <= x1 <= 180 and -90 <= y0 <= y1 <= 90):
            # e.g. lon/lat swapped: latitude 108 cannot be projected at all
            gm = Polygon()
        else:
            gm = transform(_TO_M, g)
        area = gm.area / 1e4 if math.isfinite(gm.area) else 0.0
        plots.append(dict(plot_id=str(props.get("plot_id")), props=props, geom=g,
                          geom_m=gm, area_ha=area, invalid=invalid))
    return plots


def _add(row, code, detail=""):
    row["flags"].append(code)
    if detail:
        row["details"].append(f"{code}: {detail}")


def check_geometry(plots, cfg):
    rows = {}
    for p in plots:
        row = dict(plot_id=p["plot_id"], area_ha=round(p["area_ha"], 4), flags=[], details=[])
        if p["geom_m"].is_empty:
            row["details"].append("tọa độ không hợp lệ: không tính được diện tích")
        elif p["geom"].geom_type not in ("Polygon", "MultiPolygon"):
            row["details"].append(f"not a polygon ({p['geom'].geom_type}): area checks skipped")
        else:
            if p["invalid"]:
                _add(row, "GEOM_INVALID", p["invalid"])
            if p["area_ha"] < cfg["min_ha"]:
                _add(row, "GEOM_TINY", f"{p['area_ha']:.3f} ha")
            if p["area_ha"] > cfg["max_ha"]:
                _add(row, "GEOM_HUGE", f"{p['area_ha']:.1f} ha")
        c = p["geom"].representative_point()
        x0, y0, x1, y1 = PROVINCE_BBOX
        if not (x0 <= c.x <= x1 and y0 <= c.y <= y1):
            _add(row, "OUTSIDE_PROVINCE", f"{c.x:.4f}, {c.y:.4f}")
        row["cf_uoc_3x3"] = round(p["area_ha"] * DENSITY_FLAT)
        row["cf_uoc_3x2_5"] = round(p["area_ha"] * DENSITY_SLOPE)
        rows[p["plot_id"]] = row
    return rows


def check_overlaps(plots, rows, cfg):
    """Neighbours through a spatial index: 6,000 plots take seconds, not hours.

    Company rule (26/12/2026): two plots never share a border and never overlap, however little.
    DUPLICATE: overlap covers most of the smaller plot. OVERLAP: any other overlap above float noise.
    NO_GAP: touching, or closer than min_gap_m, without overlapping.
    """
    polys = [p for p in plots if p["geom_m"].geom_type in ("Polygon", "MultiPolygon") and p["geom_m"].area > 0]
    tree = STRtree([p["geom_m"] for p in polys])
    gap = cfg["min_gap_m"]
    for i, a in enumerate(polys):
        ga = a["geom_m"]
        for j in tree.query(ga, predicate="dwithin", distance=gap) if gap > 0 else tree.query(ga, predicate="intersects"):
            j = int(j)
            if j <= i:
                continue
            b = polys[j]
            gb = b["geom_m"]
            inter = ga.intersection(gb).area if ga.intersects(gb) else 0.0
            share = inter / min(ga.area, gb.area)
            if share >= cfg["dup_share"]:
                code, note_a, note_b = "DUPLICATE", f"{b['plot_id']} ({share:.0%})", f"{a['plot_id']} ({share:.0%})"
            elif inter > cfg["overlap_min_m2"]:
                txt = f"{inter:.1f} m2, {share:.1%}"
                code, note_a, note_b = "OVERLAP", f"{b['plot_id']} ({txt})", f"{a['plot_id']} ({txt})"
            else:
                d = ga.distance(gb)
                if d >= gap and gap > 0:
                    continue
                txt = "chạm nhau" if d < 0.01 else f"cách {d:.1f} m"
                code, note_a, note_b = "NO_GAP", f"{b['plot_id']} ({txt})", f"{a['plot_id']} ({txt})"
            _add(rows[a["plot_id"]], code, note_a)
            _add(rows[b["plot_id"]], code, note_b)


def check_osm(plots, rows, osm_features, cfg):
    """Compare with an OSM extract. Features are classified by their OSM tags."""
    buildings, water, roads = [], [], []
    for f in osm_features:
        t = f.get("properties") or {}
        g = transform(_TO_M, shape(f["geometry"]))
        if not g.is_valid:
            g = make_valid(g)
        if t.get("building") and g.area > 0:
            buildings.append(g)
        elif (t.get("natural") == "water" or t.get("waterway") == "riverbank" or t.get("water")) and g.area > 0:
            water.append(g)
        elif t.get("highway") in ROAD_CLASSES and g.length > 0:
            roads.append(g)
    for layer, code, limit, measure in (
            (buildings, "OSM_BUILDING", cfg["building_share"], "share"),
            (water, "OSM_WATER", cfg["water_share"], "share"),
            (roads, "OSM_ROAD", cfg["road_m"], "length")):
        if not layer:
            continue
        tree = STRtree(layer)
        for p in plots:
            gm = p["geom_m"]
            if gm.area <= 0:
                continue
            hits = [layer[int(k)] for k in tree.query(gm, predicate="intersects")]
            if not hits:
                continue
            if measure == "share":
                v = sum(gm.intersection(h).area for h in hits) / gm.area
                if v >= limit:
                    _add(rows[p["plot_id"]], code, f"{v:.0%}")
            else:
                v = sum(gm.intersection(h).length for h in hits)
                if v >= limit:
                    _add(rows[p["plot_id"]], code, f"{v:.0f} m")


def check_whisp(rows, tiers):
    """``tiers``: plot_id -> risk_tier from run_whisp.py (low / standard / high / more_info_needed)."""
    for pid, tier in tiers.items():
        row = rows.get(str(pid))
        if row is None:
            continue
        t = (tier or "").strip().lower()
        row["whisp_tier"] = t
        if t == "high":
            _add(row, "WHISP_HIGH")
        elif t in ("more_info_needed", "standard"):
            _add(row, "WHISP_MORE_INFO", t)


def _unit_slip(ratio):
    """Drawn/declared ratio that looks like a typing slip rather than a guess."""
    for k in (10, 100, 0.1, 0.01, 1e-4, 1e4):
        if abs(ratio / k - 1) <= 0.25:
            return k
    return None


def check_records(rows, records, cfg):
    """``records``: plot_id -> dict with optional dien_tich_khai_ha, san_luong_kg, so_cay."""
    for pid, rec in records.items():
        row = rows.get(str(pid))
        if row is None or not row["area_ha"]:
            continue
        a = row["area_ha"]
        dk = _num(rec.get("dien_tich_khai_ha"))
        if dk and dk > 0:
            row["dien_tich_khai_ha"] = dk
            ratio = a / dk
            row["ty_le_ve_khai"] = round(ratio, 2)
            k = _unit_slip(ratio)
            if k is not None:
                _add(row, "DECLARED_UNIT", f"vẽ {a:.3f} ha / khai {dk:g} (~x{k:g})")
            elif ((ratio >= cfg["declared_ratio"] or ratio <= 1 / cfg["declared_ratio"])
                  and abs(a - dk) >= cfg["declared_min_gap_ha"]):
                # a 0.2 ha plot declared as "0.5" is a rounded guess, not an error
                _add(row, "DECLARED_GROSS", f"vẽ {a:.3f} ha / khai {dk:g} ha")
        sl = _num(rec.get("san_luong_kg"))
        if sl and sl > 0:
            y = sl / 1000 / a
            row["nang_suat_t_ha"] = round(y, 2)
            if y > cfg["yield_high"]:
                _add(row, "YIELD_HIGH", f"{y:.1f} t/ha")
            elif y < cfg["yield_low"]:
                _add(row, "YIELD_LOW", f"{y:.2f} t/ha")
        sc = _num(rec.get("so_cay"))
        if sc and sc > 0:
            d = sc / a
            row["cay_ha_khai"] = round(d)
            if d > cfg["trees_high"] or d < cfg["trees_low"]:
                _add(row, "TREES_DENSITY", f"{d:.0f} cây/ha")


def round_share(records):
    """Share of declared areas that are round numbers (0.5, 1, 1.5 ...).

    A high share is the evidence that declared areas were spoken guesses.
    """
    vals = [v for v in (_num(r.get("dien_tich_khai_ha")) for r in records.values()) if v and v > 0]
    if not vals:
        return None, 0
    rnd = sum(1 for v in vals if abs(v * 2 - round(v * 2)) < 1e-9)
    return rnd / len(vals), len(vals)


def finalise(rows):
    out = []
    for row in rows.values():
        flags = list(dict.fromkeys(row["flags"]))
        row["priority"] = sum(FLAGS[f][0] for f in flags)
        row["flags"] = ";".join(flags)
        row["ghi_chu"] = " | ".join(FLAGS[f][1] for f in flags)
        row["details"] = " | ".join(row["details"])
        out.append(row)
    out.sort(key=lambda r: (-r["priority"], r["plot_id"]))
    return out


def run(features, osm_features=None, whisp_tiers=None, records=None, cfg=None):
    cfg = {**DEFAULTS, **(cfg or {})}
    plots = prepare(features)
    rows = check_geometry(plots, cfg)
    check_overlaps(plots, rows, cfg)
    if osm_features:
        check_osm(plots, rows, osm_features, cfg)
    if whisp_tiers:
        check_whisp(rows, whisp_tiers)
    if records:
        check_records(rows, records, cfg)
    return finalise(rows)
