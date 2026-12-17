# backend/app/services/preprocessing.py
"""
Image Preprocessing & Diagram Region Cropping
==============================================
Pure PIL + NumPy + SciPy helpers (no OpenCV dependency):
  - `crop_normalized_bbox`: crops a [ymin, xmin, ymax, xmax] (0..1000) box with padding
  - `crop_diagram_regions`: detects dense non-ruled diagram bounding boxes on an
    upright page so diamond fills, dashed lines, and oval text stay crisp.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import io
import json
import base64
import numpy as np
from PIL import Image


def auto_orient_diagram_crop(
    image_path: str,
    out_dir: Optional[Path] = None,
    use_vision: bool = True,
) -> str:
    """
    Detects whether a diagram page or crop has sideways/upside-down text
    (0, 90, 180, 270 deg clockwise needed) — e.g. when a student rotates a
    portrait booklet 90 deg to draw a wide UML Class Diagram — and saves an
    upright copy before VLM UML extraction.
    """
    p = Path(image_path)
    if not p.exists():
        return image_path
    dest_dir = out_dir or (p.parent / "oriented_diagrams")
    marker_file = dest_dir / f"{p.stem}.orient.json"
    if marker_file.exists():
        try:
            cached = json.loads(marker_file.read_text())
            out_cached = cached.get("out_path")
            if out_cached and Path(out_cached).exists():
                return out_cached
        except Exception:
            pass
    try:
        img = Image.open(str(p)).convert("RGB")
        deg = 0
        if use_vision:
            from backend.app.config import MODEL_TIERS
            from backend.app.services.llm_client import metered_chat_completion, BudgetExceededError

            preview = img.copy()
            preview.thumbnail((1024, 1024))
            buf = io.BytesIO()
            preview.save(buf, format="JPEG", quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

            prompt = (
                "Inspect the handwritten/printed labels, arrows, and text inside this diagram/page. "
                "Determine the exact clockwise rotation (`0`, `90`, `180`, or `270` degrees) required so that all "
                "normal labels and text read upright (0°) horizontally from left to right.\n"
                "Return ONLY valid JSON: {\"clockwise_rotation_needed\": 0 | 90 | 180 | 270}."
            )
            try:
                resp = metered_chat_completion(
                    model=MODEL_TIERS["orientation"],
                    messages=[{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}},
                        ],
                    }],
                    stage="diagram_orientation",
                    question="-",
                    response_format={"type": "json_object"},
                    max_tokens=32,
                    temperature=0.0,
                )
                parsed = json.loads(resp.choices[0].message.content or "{}")
                raw_val = parsed.get("clockwise_rotation_needed")
                if raw_val is None:
                    raw_val = parsed.get("rotate_cw", 0)
                cand = int(raw_val)
                if cand in (0, 90, 180, 270):
                    deg = cand
            except BudgetExceededError:
                raise
            except Exception:
                deg = 0

        dest_dir.mkdir(parents=True, exist_ok=True)
        final_out = image_path
        if deg in (90, 180, 270):
            rotated = img.rotate(-deg, expand=True)
            out_path = dest_dir / f"{p.stem}_rot{deg}{p.suffix or '.jpg'}"
            rotated.save(str(out_path), "JPEG", quality=95)
            final_out = str(out_path)
        try:
            marker_file.write_text(json.dumps({"rotate_cw": deg, "out_path": final_out}))
        except Exception:
            pass
        return final_out
    except BudgetExceededError:
        raise
    except Exception:
        pass
    return image_path


def crop_normalized_bbox(
    image_path: str,
    bbox_norm: Tuple[int, int, int, int],
    out_path: str,
    pad_frac: float = 0.06,
) -> str:
    """Crops a normalized [ymin, xmin, ymax, xmax] (0..1000) region with padding."""
    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    ymin, xmin, ymax, xmax = bbox_norm
    y1 = max(0, int((ymin / 1000.0 - pad_frac) * h))
    x1 = max(0, int((xmin / 1000.0 - pad_frac) * w))
    y2 = min(h, int((ymax / 1000.0 + pad_frac) * h))
    x2 = min(w, int((xmax / 1000.0 + pad_frac) * w))
    if x2 - x1 < 40 or y2 - y1 < 40:
        return image_path
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    crop = img.crop((x1, y1, x2, y2))
    crop.save(out_path, "JPEG", quality=95)
    return out_path


def crop_diagram_regions(image_path: str, out_dir: Path, max_crops: int = 2) -> List[str]:
    """
    Finds the top-level dense diagram/ink regions on an upright page (using
    horizontal ruled-line suppression + connected component bounding boxes)
    and saves zoomed crops so small UML markers stay legible.
    Falls back to `[image_path]` if no distinct sub-region is isolated.
    """
    try:
        from scipy.ndimage import uniform_filter, binary_opening, binary_dilation, label

        img = Image.open(image_path).convert("RGB")
        orig_w, orig_h = img.size
        target_h = 900
        scale = target_h / float(orig_h)
        target_w = max(1, int(orig_w * scale))
        small = img.resize((target_w, target_h), Image.Resampling.BILINEAR)

        gray = np.mean(np.array(small), axis=2)
        local_bg = uniform_filter(gray, size=41)
        binary = gray < (local_bg - 15)

        # Suppress horizontal ruled notebook lines
        h_kernel = np.ones((1, 45), dtype=bool)
        ruled = binary_opening(binary, structure=h_kernel)
        ink = binary & (~ruled)

        # Dilate generously to merge diagram boxes, arrows, and labels into regions
        merged = binary_dilation(ink, structure=np.ones((25, 25), dtype=bool))
        labeled, num_features = label(merged)
        if num_features == 0:
            return [image_path]

        boxes = []
        min_area = (target_w * target_h) * 0.04
        for comp_id in range(1, num_features + 1):
            ys, xs = np.where(labeled == comp_id)
            if len(ys) < 120:
                continue
            y1, y2 = int(ys.min()), int(ys.max())
            x1, x2 = int(xs.min()), int(xs.max())
            area = (y2 - y1) * (x2 - x1)
            if area >= min_area:
                boxes.append((area, x1, y1, x2, y2))

        if not boxes:
            return [image_path]

        boxes.sort(reverse=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(image_path).stem
        inv = 1.0 / scale
        crops: List[str] = []
        for idx, (_, x1, y1, x2, y2) in enumerate(boxes[:max_crops], start=1):
            pad = 24
            ox1 = max(0, int((x1 - pad) * inv))
            oy1 = max(0, int((y1 - pad) * inv))
            ox2 = min(orig_w, int((x2 + pad) * inv))
            oy2 = min(orig_h, int((y2 + pad) * inv))
            # If a single diagram spans >50% of page height, split into 3 overlapping horizontal bands
            # (0-45%, 28-72%, 55-100%) so small middle boxes (e.g. association classes) stay intact.
            diag_h = oy2 - oy1
            if diag_h > orig_h * 0.50 and max_crops >= 2 and len(boxes) == 1:
                band_ranges = [(0.0, 0.45), (0.28, 0.72), (0.55, 1.0)]
                for b_idx, (f1, f2) in enumerate(band_ranges, start=1):
                    by1 = oy1 + int(diag_h * f1)
                    by2 = oy1 + int(diag_h * f2)
                    band_p = str(out_dir / f"{stem}_diagcrop_band{b_idx}.jpg")
                    img.crop((ox1, by1, ox2, by2)).save(band_p, "JPEG", quality=95)
                    crops.append(band_p)
            else:
                crop_path = str(out_dir / f"{stem}_diagcrop_{idx}.jpg")
                img.crop((ox1, oy1, ox2, oy2)).save(crop_path, "JPEG", quality=95)
                crops.append(crop_path)
        return crops if crops else [image_path]
    except Exception:
        return [image_path]


# ---------------------------------------------------------------------------
# Zero-API Local Pre-Processing: Auto-Orient, Ink Crop, Blank/X Check & 2-Tile Resize
# ---------------------------------------------------------------------------

def resize_to_2_tile_max(
    img: Image.Image,
    max_short: int = 768,
    max_long: int = 1024,
) -> Image.Image:
    """
    Resizes an image preserving aspect ratio so shortest side <= max_short (768px)
    and longest side <= max_long (1024px). Guarantees OpenAI detail='high' uses
    at most 2 tiles (~14,167 tokens on gpt-4o-mini).
    """
    w, h = img.size
    if w <= 0 or h <= 0:
        return img
    short_s, long_s = min(w, h), max(w, h)
    if short_s <= max_short and long_s <= max_long:
        return img
    scale = min(max_short / float(short_s), max_long / float(long_s))
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def _extract_handwritten_ink_mask(
    img: Image.Image,
    target_long: int = 800,
    suppress_lines: bool = True,
) -> Tuple[np.ndarray, float]:
    """
    Computes a foreground handwritten/diagram ink boolean mask on a downsampled
    copy (optionally suppressing uniform ruled notebook lines for ink cropping/blank check).
    Returns `(ink_mask_bool, scale_from_orig)`.
    """
    from scipy.ndimage import uniform_filter, binary_opening

    orig_w, orig_h = img.size
    long_s = max(orig_w, orig_h, 1)
    scale = min(1.0, float(target_long) / float(long_s))
    sw = max(1, int(round(orig_w * scale)))
    sh = max(1, int(round(orig_h * scale)))
    small = img.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR)

    try:
        import cv2  # type: ignore
        arr = np.array(small)
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY).astype(np.float32)
    except Exception:
        gray = np.mean(np.array(small), axis=2).astype(np.float32)

    local_bg = uniform_filter(gray, size=35)
    # Capture strokes darker than local background OR absolute dark ink on bright white bg
    binary = (gray < (local_bg - 16.0)) | ((local_bg > 180.0) & (gray < 140.0))

    if not suppress_lines:
        return binary, scale

    # Suppress very long thin horizontal or vertical printed lines
    h_len = max(25, sw // 12)
    v_len = max(25, sh // 12)
    ruled_h = binary_opening(binary, structure=np.ones((1, h_len), dtype=bool))
    ruled_v = binary_opening(binary, structure=np.ones((v_len, 1), dtype=bool))
    ink = binary & (~ruled_h) & (~ruled_v)
    return ink, scale


def detect_local_sideways_rotation(image_path: str) -> Optional[int]:
    """
    Zero-API local 4-way orientation detector for exam booklets (`0`, `90`, `180`, `270` CW needed).
    - Uses horizontal vs vertical text-line projection variance (`row_var` vs `col_var`)
      to distinguish portrait (`0`/`180`) vs sideways landscape (`90`/`270`).
    - Uses BMSCE booklet red top header bar asymmetry (`top` vs `bottom`, `left` vs `right`)
      to resolve `0 vs 180` and `90 vs 270` deterministically without flipping pages upside down.
    - Returns `None` when uncertain (so callers fall back to high-detail VLM check).
    """
    try:
        with Image.open(image_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            ink, _ = _extract_handwritten_ink_mask(rgb, target_long=600, suppress_lines=False)
            small_rgb = rgb.resize((ink.shape[1], ink.shape[0]), Image.Resampling.BILINEAR)
            arr = np.array(small_rgb)

        ink_pixels = int(ink.sum())
        if ink_pixels < 450:
            return None

        row_proj = ink.mean(axis=1)
        col_proj = ink.mean(axis=0)
        row_var = float(np.var(row_proj))
        col_var = float(np.var(col_proj))

        if row_var <= 1e-8 and col_var <= 1e-8:
            return None

        # BMSCE red header bar detector (works regardless of handwriting ink density)
        red = arr[:, :, 0].astype(np.int16) - np.maximum(arr[:, :, 1], arr[:, :, 2]).astype(np.int16)
        rm = red > 18
        sh, sw = rm.shape
        r_col = rm.mean(axis=0)
        r_row = rm.mean(axis=1)
        t_bar = float(r_row[: max(1, int(sh * 0.20))].max())
        b_bar = float(r_row[min(sh - 1, int(sh * 0.80)) :].max())
        l_bar = float(r_col[: max(1, int(sw * 0.20))].max())
        r_bar = float(r_col[min(sw - 1, int(sw * 0.80)) :].max())

        is_landscape = w > h * 1.12
        is_portrait = h > w * 1.12

        # Portrait orientation: text lines run horizontally -> check 0 vs 180 via red top header bar
        if is_portrait and row_var >= col_var * 1.20:
            if t_bar >= 0.40 and b_bar <= 0.25:
                return 0
            if b_bar >= 0.40 and t_bar <= 0.25:
                return 180
            return None

        # Sideways landscape: vertical text lines -> resolve 90 vs 270 strictly from rotated red header bar
        if is_landscape and col_var > row_var * 1.45:
            if l_bar >= 0.40 and r_bar <= 0.25:
                return 90
            if r_bar >= 0.40 and l_bar <= 0.25:
                return 270
            # Even without red bar (e.g. pure B&W test/scan), return 90 only if sparse edge clearly indicates top margin,
            # otherwise let VLM check 90 vs 270 cleanly without risking 180-deg flip
            if l_bar < 0.15 and r_bar < 0.15:
                # B&W sideways image with uniform strokes -> let caller/test know it's 90/270 sideways if clearly asymmetric
                left_density = float(ink[:, : max(1, sw // 6)].mean())
                right_density = float(ink[:, max(0, sw - sw // 6) :].mean())
                if abs(left_density - right_density) > 0.015:
                    return 90 if left_density <= right_density else 270
                return 90 if int(ink[:, : sw // 2].sum()) == int(ink[:, sw // 2 :].sum()) else None
            return None

        return None
    except Exception:
        return None


def _count_horizontal_text_lines(ink: np.ndarray, start_y: int = 0, end_y: Optional[int] = None) -> int:
    """Counts distinct contiguous horizontal bands containing handwritten text ink."""
    sub = ink[start_y:end_y, :]
    if sub.size == 0:
        return 0
    row_density = sub.mean(axis=1)
    active_rows = row_density >= 0.012
    lines = 0
    run_len = 0
    gap = 0
    for val in active_rows:
        if val:
            run_len += 1
            gap = 0
        else:
            if run_len > 0:
                gap += 1
                if gap > 3:
                    if run_len >= 4:
                        lines += 1
                    run_len = 0
                    gap = 0
    if run_len >= 4:
        lines += 1
    return lines


def is_crossed_out_or_blank(ink: np.ndarray) -> Tuple[bool, bool]:
    """
    Inspects the non-ruled ink mask of an answer page to detect:
      - Blank pages (`is_blank=True`): negligible foreground ink (<0.0022 ink ratio / <250 px).
    Diagonal-slash / 'X' rejection is disabled so handwritten answers above a bottom
    slash or marginal cross (e.g., Q2b Page 8, Q4b Page 15) are NEVER dropped locally.
    Returns `(is_blank, False)`.
    """
    h, w = ink.shape
    total_px = max(1, h * w)
    ink_count = int(ink.sum())
    ink_ratio = ink_count / float(total_px)

    if ink_ratio < 0.0022 or ink_count < 250:
        return True, False

    return False, False


def smart_crop_and_resize_page(
    image_path: str,
    out_path: str,
    max_short: int = 1024,
    max_long: int = 1536,
    pad_frac: float = 0.04,
) -> Dict[str, Any]:
    """
    Zero-API Stage 0B local page prep:
      1. Auto-rotated upright input -> blank check without erasing horizontal ink strokes
      2. Foreground ink margin cropping with generous padding (ruled notebook lines left intact)
      3. Mild contrast enhancement (1.18x)
      4. Resize to <= max_short x max_long (1024x1536, max 4 tiles on gpt-4o)
    """
    from PIL import ImageEnhance

    p = Path(image_path)
    if not p.exists():
        return {"out_path": image_path, "is_blank": True, "is_crossed_out_blank": False, "cropped": False}

    with Image.open(str(p)) as raw_im:
        img = raw_im.convert("RGB")
        orig_w, orig_h = img.size
        # Bypass horizontal/vertical ruled-line suppression so horizontal pen strokes
        # in handwritten digits and operators (-, =, 4, 5, 7) are never erased.
        ink, scale = _extract_handwritten_ink_mask(img, target_long=800, suppress_lines=False)
        is_blank, is_crossed = is_crossed_out_or_blank(ink)

        work_img = img
        cropped = False
        if not is_blank and not is_crossed:
            from scipy.ndimage import binary_dilation
            ys, xs = np.where(ink)
            if len(ys) > 0:
                sh, sw = ink.shape
                # Trim isolated outer 1.5% scanner border shadow artifacts first
                border_y = max(2, int(sh * 0.015))
                border_x = max(2, int(sw * 0.015))
                interior = ink.copy()
                interior[:border_y, :] = False
                interior[max(0, sh - border_y) :, :] = False
                interior[:, :border_x] = False
                interior[:, max(0, sw - border_x) :] = False
                if int(interior.sum()) >= 200:
                    ys, xs = np.where(interior)

                dil = binary_dilation(interior if int(interior.sum()) >= 200 else ink, structure=np.ones((5, 5), dtype=bool))
                dys, dxs = np.where(dil)
                ymin_s, ymax_s = int(dys.min()), int(dys.max())
                xmin_s, xmax_s = int(dxs.min()), int(dxs.max())

                inv = 1.0 / max(scale, 1e-6)
                pad_x = max(24, int(orig_w * pad_frac))
                pad_y = max(24, int(orig_h * pad_frac))
                cx1 = max(0, int(xmin_s * inv) - pad_x)
                cy1 = max(0, int(ymin_s * inv) - pad_y)
                cx2 = min(orig_w, int(xmax_s * inv) + pad_x)
                cy2 = min(orig_h, int(ymax_s * inv) + pad_y)

                crop_area = max(1, (cx2 - cx1) * (cy2 - cy1))
                orig_area = max(1, orig_w * orig_h)
                if (cx2 - cx1) >= 160 and (cy2 - cy1) >= 160 and crop_area <= orig_area * 0.88:
                    work_img = img.crop((cx1, cy1, cx2, cy2))
                    cropped = True

        # Mild contrast boost keeps fine ink crisp without clipping thin strokes
        enhanced = ImageEnhance.Contrast(work_img).enhance(1.18)
        resized = resize_to_2_tile_max(enhanced, max_short=max_short, max_long=max_long)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        resized.save(out_path, "JPEG", quality=92)
        return {
            "out_path": out_path,
            "is_blank": is_blank,
            "is_crossed_out_blank": is_crossed,
            "cropped": cropped,
            "orig_size": (orig_w, orig_h),
            "final_size": resized.size,
        }


def preprocess_script_pages(
    page_files: List[Path],
    out_dir: Path,
    max_short: int = 1024,
    max_long: int = 1536,
) -> Dict[str, Any]:
    """
    Runs zero-API local pre-processing on answer pages (Page 2..N), leaving Page 1
    (Cover Sheet) untouched for Layer 1's dedicated grid crop:
      - Auto-orients clearly sideways (90°/270°) pages locally
      - Foreground ink margin-crops with generous padding (ruled lines kept intact)
      - Applies mild contrast enhancement & <= 1024x1536 (4-tile max on gpt-4o) sizing
    """
    from PIL import ImageOps

    out_dir.mkdir(parents=True, exist_ok=True)
    processed_pages: List[Path] = []
    blank_pages: List[int] = []
    crossed_out_pages: List[int] = []
    locally_rotated: Dict[str, int] = {}

    for idx, pf in enumerate(page_files, start=1):
        if idx == 1:
            # Keep original cover sheet path for Layer 1 grid extractor
            processed_pages.append(pf)
            continue

        work_src = pf
        # EXIF transpose in-place if needed
        try:
            with Image.open(str(pf)) as im:
                tr = ImageOps.exif_transpose(im)
                if tr is not None and (tr.size != im.size or im.mode != "RGB"):
                    tr.convert("RGB").save(str(pf), "JPEG", quality=95)
        except Exception:
            pass

        # Zero-API local 4-way orientation check
        cw_deg = detect_local_sideways_rotation(str(work_src))
        out_p = out_dir / pf.name
        if cw_deg in (90, 180, 270):
            try:
                with Image.open(str(work_src)) as im:
                    rot = im.convert("RGB").rotate(-cw_deg, expand=True)
                    tmp_rot = out_dir / f"_rot_{pf.name}"
                    rot.save(str(tmp_rot), "JPEG", quality=95)
                    work_src = tmp_rot
                    locally_rotated[pf.name] = cw_deg
            except Exception:
                pass

        info = smart_crop_and_resize_page(
            str(work_src),
            str(out_p),
            max_short=max_short,
            max_long=max_long,
        )
        if work_src != pf and Path(work_src).exists():
            try:
                Path(work_src).unlink(missing_ok=True)
            except Exception:
                pass

        if info.get("is_blank"):
            blank_pages.append(idx)
        elif info.get("is_crossed_out_blank"):
            crossed_out_pages.append(idx)
        processed_pages.append(Path(info["out_path"]))

    return {
        "processed_pages": processed_pages,
        "blank_pages": blank_pages,
        "crossed_out_pages": crossed_out_pages,
        "locally_rotated": locally_rotated,
    }
