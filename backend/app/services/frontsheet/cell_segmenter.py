# backend/app/services/frontsheet/cell_segmenter.py
"""
Deterministic 6x5 Grid-Line Segmentation & Dual-Ink Cell Collage Builder
=======================================================================
Zero-API computer-vision helper (Pillow + NumPy) for BMSCE CIE Cover Sheets:
  1. Detects exact horizontal (Rows 1..6 + Total) & vertical (a, b, c, d, TOTAL)
     border lines via periodic spacing consistency.
  2. Measures interior dark & colored ink density per cell (excluding top-border
     overhang bleed) so physically empty cells are deterministically locked to
     null/0.0 and cannot receive row/column-shifted phantom marks.
  3. Builds a 2x LANCZOS zoomed collage of ONLY occupied cells (`CELL 2b =>`,
     `CELL 2c =>`, etc.), adding a `[Dark-Ink Only]` companion panel whenever
     a red arrow/correction overlaps a black handwritten digit (`4` with red `↑`).
"""

import io
import base64
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw


@dataclass
class GridCellBox:
    cell_id: str
    row_num: int
    col_name: str
    bbox: Tuple[int, int, int, int]  # (x1, y1, x2, y2) relative to tbl_img
    ink_pixels: int
    has_red_over_dark: bool = False


def _cluster_peaks(proj: np.ndarray, thresh: float, merge_gap: int = 8) -> List[int]:
    idx = np.where(proj >= thresh)[0]
    if len(idx) == 0:
        return []
    groups: List[int] = []
    cur = [int(idx[0])]
    for i in idx[1:]:
        iv = int(i)
        if iv - cur[-1] <= merge_gap:
            cur.append(iv)
        else:
            groups.append(int(np.mean(cur)))
            cur = [iv]
    groups.append(int(np.mean(cur)))
    return groups


def _find_contiguous_equal_run(lines: List[int], count_intervals: int, tol: float = 0.28) -> Optional[int]:
    """Finds starting index `s` in `lines` such that `count_intervals` consecutive gaps are ~equal."""
    if len(lines) < count_intervals + 1:
        return None
    diffs = [lines[i + 1] - lines[i] for i in range(len(lines) - 1)]
    best_start: Optional[int] = None
    best_cv = 1e9
    for start in range(0, len(diffs) - count_intervals + 1):
        seg = diffs[start : start + count_intervals]
        med = float(np.median(seg))
        if med <= 12.0:
            continue
        if all(abs(d - med) <= tol * med for d in seg):
            cv = float(np.std(seg)) / med
            if cv < best_cv:
                best_cv = cv
                best_start = start
    return best_start


def detect_grid_geometry(
    image_path: str,
) -> Optional[Tuple[Image.Image, List[Tuple[int, int]], Tuple[int, int], List[Tuple[int, int]]]]:
    """
    Locates the BMSCE 'Marks Obtained' 6x5 grid inside Page 1.
    Returns `(tbl_img, row_bounds_1_to_6, gt_row_bounds, col_bounds_a_to_total)`
    or `None` if clean periodic border lines are not detected.
    """
    try:
        with Image.open(image_path) as raw:
            img = raw.convert("RGB")
    except Exception:
        return None

    w, h = img.size
    if w < 300 or h < 400:
        return None

    bx1, by1, bx2, by2 = int(w * 0.04), int(h * 0.48), int(w * 0.96), int(h * 0.81)
    tbl = img.crop((bx1, by1, bx2, by2))
    arr = np.array(tbl).astype(np.float32)

    # Printed lines on BMSCE forms can be black, gray, or muted green/teal
    gray = np.mean(arr, axis=2)
    min_ch = np.min(arr, axis=2)
    line_mask = (gray < 185.0) | (min_ch < 165.0)

    tw, th = tbl.size
    merge_h = max(4, int(th * 0.012))
    merge_v = max(4, int(tw * 0.008))
    h_lines = _cluster_peaks(line_mask.mean(axis=1), thresh=0.48, merge_gap=merge_h)
    v_lines = _cluster_peaks(line_mask.mean(axis=0), thresh=0.38, merge_gap=merge_v)

    # Locate 6 equal Question rows (1..6)
    r_start = _find_contiguous_equal_run(h_lines, count_intervals=6, tol=0.28)
    if r_start is None:
        return None
    row_bounds = [(h_lines[i], h_lines[i + 1]) for i in range(r_start, r_start + 6)]

    # Grand total row sits immediately below Row 6
    if r_start + 7 < len(h_lines):
        gt_row_bounds = (h_lines[r_start + 6], h_lines[r_start + 7])
    else:
        med_rh = int(np.median([b - a for a, b in row_bounds]))
        gt_row_bounds = (row_bounds[-1][1], min(th, row_bounds[-1][1] + int(med_rh * 1.8)))

    # Locate rightmost 5 roughly equal columns (a, b, c, d, TOTAL)
    c_start = _find_contiguous_equal_run(v_lines, count_intervals=5, tol=0.30)
    if c_start is not None:
        # Prefer the rightmost valid 5-col run if multiple exist
        diffs_v = [v_lines[i + 1] - v_lines[i] for i in range(len(v_lines) - 1)]
        for s in range(len(diffs_v) - 5, -1, -1):
            seg = diffs_v[s : s + 5]
            med = float(np.median(seg))
            if med > 18.0 and all(abs(d - med) <= 0.30 * med for d in seg):
                c_start = s
                break
        col_bounds = [(v_lines[j], v_lines[j + 1]) for j in range(c_start, c_start + 5)]
    elif len(v_lines) >= 6:
        col_bounds = [(v_lines[j], v_lines[j + 1]) for j in range(len(v_lines) - 6, len(v_lines) - 1)]
    else:
        return None

    return tbl, row_bounds, gt_row_bounds, col_bounds


def _cell_ink_stats(patch: np.ndarray) -> Tuple[int, bool]:
    """
    Measures foreground handwritten ink inside a padded interior cell patch
    (works for black, blue, and red ink). Also flags if BOTH dark ink and
    overlapping red ink coexist (e.g. a red arrow over black '4').
    """
    if patch.size == 0:
        return 0, False
    r = patch[:, :, 0].astype(np.float32)
    g = patch[:, :, 1].astype(np.float32)
    b = patch[:, :, 2].astype(np.float32)
    gray = (r + g + b) / 3.0
    max_bg = np.percentile(gray, 90) if gray.size > 0 else 255.0

    # Any dark/colored ink distinct from paper background
    red_diff = r - np.maximum(g, b)
    blue_diff = b - np.maximum(r, g)
    dark_mask = gray < min(175.0, max_bg - 35.0)
    colored_mask = (red_diff > 28.0) | (blue_diff > 28.0)
    any_ink = dark_mask | colored_mask
    ink_px = int(any_ink.sum())

    # Detect overlapping red stroke + substantial black/neutral ink
    black_neutral = (np.max(patch, axis=2) < 115) & (red_diff < 30.0)
    red_only = (red_diff > 32.0) & (np.minimum(g, b) > 35)
    red_over_dark = int(black_neutral.sum()) >= 50 and int(red_only.sum()) >= 35
    return ink_px, red_over_dark


def _isolate_black_ink_image(cell_im: Image.Image) -> Image.Image:
    """Fades red/orange annotation strokes to light gray while preserving dark black digit intersections."""
    arr = np.array(cell_im.convert("RGB")).copy()
    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    gray = (r + g + b) / 3.0
    red_dom = (r - np.maximum(g, b)) > 30
    # Preserve very dark intersections (e.g. black '4' crossed by red stem); fade pure red strokes
    pure_red = red_dom & (gray > 55)
    arr[pure_red] = [225, 225, 225]
    return Image.fromarray(arr)


def segment_marks_grid_cells(image_path: str) -> Optional[Dict[str, Any]]:
    """
    Segments Page 1's Marks Obtained grid into deterministic cells (`1a..6d`,
    `Q1_total..Q6_total`, `grand_total`), builds a labeled zoomed collage of ONLY
    occupied cells, and returns `empty_cell_ids` for deterministic zero-locking.
    """
    geom = detect_grid_geometry(image_path)
    if geom is None:
        return None

    tbl, row_bounds, gt_row_bounds, col_bounds = geom
    arr = np.array(tbl)
    col_names = ["a", "b", "c", "d", "TOTAL"]

    occupied: List[GridCellBox] = []
    empty_ids: Set[str] = set()

    for r_idx, (ry1, ry2) in enumerate(row_bounds, start=1):
        rh = max(1, ry2 - ry1)
        # Skip top ~18% overhang zone where tails/bars from the row above can poke down
        iy1 = ry1 + max(8, int(rh * 0.18))
        iy2 = ry2 - max(4, int(rh * 0.08))
        for c_name, (cx1, cx2) in zip(col_names, col_bounds):
            cw = max(1, cx2 - cx1)
            ix1 = cx1 + max(6, int(cw * 0.04))
            ix2 = cx2 - max(6, int(cw * 0.04))
            if iy2 <= iy1 or ix2 <= ix1:
                continue
            patch = arr[iy1:iy2, ix1:ix2]
            ink_px, red_over_dark = _cell_ink_stats(patch)
            area = max(1, patch.shape[0] * patch.shape[1])
            frac = ink_px / float(area)
            cid = f"Q{r_idx}_total" if c_name == "TOTAL" else f"{r_idx}{c_name}"
            if ink_px >= 60 and frac >= 0.008:
                occupied.append(GridCellBox(
                    cell_id=cid,
                    row_num=r_idx,
                    col_name=c_name,
                    bbox=(cx1, ry1, cx2, ry2),
                    ink_pixels=ink_px,
                    has_red_over_dark=red_over_dark,
                ))
            else:
                empty_ids.add(cid)

    # Check bottom-right Total Mark Obtained cell
    gx1, gx2 = col_bounds[-1]
    gh = max(1, gt_row_bounds[1] - gt_row_bounds[0])
    gw = max(1, gx2 - gx1)
    gy1 = gt_row_bounds[0] + max(8, int(gh * 0.12))
    gy2 = gt_row_bounds[1] - max(6, int(gh * 0.10))
    gix1 = gx1 + max(6, int(gw * 0.04))
    gix2 = gx2 - max(6, int(gw * 0.04))
    if gy2 > gy1 and gix2 > gix1:
        g_patch = arr[gy1:gy2, gix1:gix2]
        g_ink, g_red_dark = _cell_ink_stats(g_patch)
        g_frac = g_ink / float(max(1, g_patch.shape[0] * g_patch.shape[1]))
        if g_ink >= 60 and g_frac >= 0.006:
            occupied.append(GridCellBox(
                cell_id="grand_total",
                row_num=7,
                col_name="TOTAL",
                bbox=(gx1, gt_row_bounds[0], gx2, gt_row_bounds[1]),
                ink_pixels=g_ink,
                has_red_over_dark=g_red_dark,
            ))
        else:
            empty_ids.add("grand_total")

    collage_b64: Optional[str] = None
    if occupied:
        strips: List[Image.Image] = []
        tw, th = tbl.size
        for box in occupied:
            cx1, ry1, cx2, ry2 = box.bbox
            cell_im = tbl.crop((max(0, cx1 - 6), max(0, ry1 - 6), min(tw, cx2 + 6), min(th, ry2 + 6)))
            scale = 2 if cell_im.width < 320 else 1
            up = cell_im.resize((cell_im.width * scale, cell_im.height * scale), Image.Resampling.LANCZOS)

            extra_w = (up.width + 24) if box.has_red_over_dark else 0
            label_w = 180
            row_canv = Image.new("RGB", (label_w + up.width + extra_w + 16, up.height + 20), (255, 255, 255))
            draw = ImageDraw.Draw(row_canv)
            draw.text((12, max(6, up.height // 2 - 6)), f"CELL {box.cell_id} =>", fill=(10, 20, 140))
            row_canv.paste(up, (label_w, 10))
            if box.has_red_over_dark:
                iso = _isolate_black_ink_image(up)
                x_iso = label_w + up.width + 16
                draw.text((x_iso, 0), "[Black Ink]", fill=(120, 20, 20))
                row_canv.paste(iso, (x_iso, 14))
            strips.append(row_canv)

        tot_h = sum(s.height for s in strips)
        max_w = max(s.width for s in strips)
        collage = Image.new("RGB", (max_w, tot_h), (245, 245, 245))
        y_off = 0
        for s in strips:
            collage.paste(s, (0, y_off))
            y_off += s.height
        # Keep collage comfortably bounded while staying razor-sharp
        if collage.width > 1024 or collage.height > 1800:
            collage.thumbnail((1024, 1800), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        collage.save(buf, format="JPEG", quality=95)
        collage_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    return {
        "occupied_ids": [b.cell_id for b in occupied],
        "empty_ids": empty_ids,
        "collage_b64": collage_b64,
    }
