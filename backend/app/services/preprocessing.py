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
from typing import List, Tuple
import numpy as np
from PIL import Image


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
            # If a single diagram spans >55% of page height, split into overlapping top/bottom
            # high-res halves so small UML markers (do/ inside ovals, dashed boxes, diamonds) stay crisp.
            if (oy2 - oy1) > orig_h * 0.55 and max_crops >= 2 and len(boxes) == 1:
                mid_y = (oy1 + oy2) // 2
                overlap = int((oy2 - oy1) * 0.10)
                top_p = str(out_dir / f"{stem}_diagcrop_top.jpg")
                bot_p = str(out_dir / f"{stem}_diagcrop_bot.jpg")
                img.crop((ox1, oy1, ox2, min(oy2, mid_y + overlap))).save(top_p, "JPEG", quality=95)
                img.crop((ox1, max(oy1, mid_y - overlap), ox2, oy2)).save(bot_p, "JPEG", quality=95)
                crops.extend([top_p, bot_p])
            else:
                crop_path = str(out_dir / f"{stem}_diagcrop_{idx}.jpg")
                img.crop((ox1, oy1, ox2, oy2)).save(crop_path, "JPEG", quality=95)
                crops.append(crop_path)
        return crops if crops else [image_path]
    except Exception:
        return [image_path]
