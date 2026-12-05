# backend/app/services/line_separator.py
"""
Line Separator Module
Splits full handwritten exam pages into clean single-line image strips.
Uses Horizontal Projection Profiling with NumPy & PIL (with OpenCV acceleration if available).
"""

from typing import List, Tuple
import numpy as np
from PIL import Image

def segment_lines_numpy(
    image: Image.Image,
    min_line_height: int = 14,
    min_gap_height: int = 6,
    ink_threshold: int = 180
) -> List[Image.Image]:
    """
    Universal Camera-Ready Line Slicer.
    Slices any real-world exam page (phone camera photos, flatbed scans, ruled or plain paper).
    Uses Canonical Normalization, Local Adaptive Thresholding, Ruled Line Suppression,
    and Horizontal Projection Profile with Peak & Valley Detection.
    """
    import scipy.signal
    from scipy.ndimage import uniform_filter, binary_opening
    
    orig_w, orig_h = image.size
    target_h = 1400
    scale = target_h / float(orig_h)
    target_w = int(orig_w * scale)
    scaled = image.resize((target_w, target_h), Image.Resampling.BILINEAR)
    
    img_np = np.array(scaled.convert("RGB"))
    gray = np.mean(img_np, axis=2)
    
    # 1. Local Adaptive Thresholding (robust against camera shadows & lighting gradients)
    local_bg = uniform_filter(gray, size=51)
    binary = (gray < (local_bg - 12))
    
    # 2. Ruled Line Suppression: remove long horizontal notebook lines (>=60px wide, 1px high)
    h_kernel = np.ones((1, 60), dtype=bool)
    ruled_lines = binary_opening(binary, structure=h_kernel)
    text_strokes = binary & (~ruled_lines)
    
    # 3. Suppress left margin line if present (first 9% of page width)
    margin_x = int(target_w * 0.09)
    text_strokes[:, :margin_x] = False
    
    # 4. Horizontal Projection Profile of Pure Text Strokes
    row_sum = np.sum(text_strokes[:, margin_x:], axis=1)
    window = np.ones(17) / 17.0
    smoothed = np.convolve(row_sum, window, mode="same")
    
    max_e = np.max(smoothed)
    if max_e <= 0:
        return [image]
        
    # 5. Prominence Peak Finding (captures single braces while rejecting empty ruled lines)
    peaks, _ = scipy.signal.find_peaks(smoothed, prominence=max(0.6, max_e * 0.03), distance=35)
    if len(peaks) == 0:
        return [image]
        
    # 6. Valley Cuts
    cuts = [max(0, peaks[0] - 28)]
    for i in range(len(peaks) - 1):
        valley = peaks[i] + np.argmin(smoothed[peaks[i]:peaks[i+1]])
        cuts.append(valley)
    cuts.append(min(target_h, peaks[-1] + 28))
    
    # 7. Extract Line Strips Mapped to Original Scale
    line_crops: List[Image.Image] = []
    inv_scale = 1.0 / scale
    
    for i in range(len(peaks)):
        y1_sc, y2_sc = cuts[i], cuts[i+1]
        band = text_strokes[y1_sc:y2_sc, margin_x:]
        if np.count_nonzero(band) < 4:
            continue
            
        col_sum = np.sum(band, axis=0)
        act = np.where(col_sum > 0)[0]
        if len(act) > 0:
            x1_sc = margin_x + max(0, act[0] - 12)
            x2_sc = margin_x + min(target_w - margin_x, act[-1] + 18)
        else:
            x1_sc, x2_sc = margin_x, target_w - 20
            
        y1 = max(0, int(y1_sc * inv_scale))
        y2 = min(orig_h, int(y2_sc * inv_scale))
        x1 = max(0, int(x1_sc * inv_scale))
        x2 = min(orig_w, int(x2_sc * inv_scale))
        
        line_crops.append(image.crop((x1, y1, x2, y2)))
        
    return line_crops if line_crops else [image]


def split_page_into_lines(image_path_or_pil) -> List[Image.Image]:
    """
    Public entry point for page-to-lines splitting.
    Accepts a filepath string or PIL Image.
    """
    if isinstance(image_path_or_pil, str):
        img = Image.open(image_path_or_pil).convert("RGB")
    else:
        img = image_path_or_pil.convert("RGB")

    return segment_lines_numpy(img)
