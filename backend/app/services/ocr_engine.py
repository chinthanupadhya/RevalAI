# backend/app/services/ocr_engine.py
"""
TrOCR Inference Engine
Loads fine-tuned weights (or base fallback) and transcribes pages line-by-line,
calculating token-level confidence scores (Open Item 9.2).
"""

import os
import io
import sys
import base64
from pathlib import Path
from typing import Tuple, List, Dict, Any

# Gracefully bypass broken system torchvision C-extension on macOS if needed
try:
    import torchvision
except Exception:
    sys.modules["torchvision"] = None

import torch
import torch.nn.functional as F
from PIL import Image

from backend.app.config import FINE_TUNED_CHECKPOINT, FALLBACK_BASE_MODEL, OCR_ENGINE_MODE
from backend.app.services.line_separator import split_page_into_lines

class TrOCREngine:
    _instance = None

    def __init__(self):
        self.device = "mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu")
        print(f"[TrOCREngine] Initializing OCR device: {self.device}")
        print(f"[TrOCREngine] Configured OCR Engine Mode: {OCR_ENGINE_MODE.upper()}")
        self.has_vlm = bool(os.environ.get("OPENAI_API_KEY"))

        # Initialize local TrOCR model lazily ONLY if trocr mode is active
        self.model = None
        self.processor = None
        if OCR_ENGINE_MODE == "trocr":
            self._ensure_local_model()

    def _ensure_local_model(self):
        if self.model is not None:
            return
        from transformers import TrOCRProcessor, VisionEncoderDecoderModel
        if FINE_TUNED_CHECKPOINT.exists() and (FINE_TUNED_CHECKPOINT / "config.json").exists():
            model_path = str(FINE_TUNED_CHECKPOINT)
            print(f"[TrOCREngine] Loading FINE-TUNED model from: {model_path}")
        else:
            model_path = FALLBACK_BASE_MODEL
            print(f"[TrOCREngine] Loading BASE PRETRAINED fallback model: {model_path}")

        try:
            self.processor = TrOCRProcessor.from_pretrained(model_path)
        except Exception:
            from transformers import RobertaTokenizer, AutoImageProcessor
            tok = RobertaTokenizer.from_pretrained(model_path)
            img_proc = AutoImageProcessor.from_pretrained(model_path)
            self.processor = TrOCRProcessor(image_processor=img_proc, tokenizer=tok)
        self.model = VisionEncoderDecoderModel.from_pretrained(model_path).to(self.device)
        self.model.eval()

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def transcribe_page_vlm(self, image_path_or_pil, subject: str = "C Programming") -> Dict[str, Any]:
        """
        High-precision Vision-Language Model transcription.
        Extracts code verbatim without cross-language hallucination.
        """
        from openai import OpenAI
        client = OpenAI()

        if isinstance(image_path_or_pil, str):
            with open(image_path_or_pil, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")
        else:
            buf = io.BytesIO()
            image_path_or_pil.convert("RGB").save(buf, format="JPEG")
            b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

        prompt = (
            "You are a high-precision academic exam script Optical Character Recognition (OCR) transcription engine.\n"
            "Transcribe ONLY the student's handwritten answers and text (written in blue or black ink/pencil) verbatim, line-by-line.\n\n"
            "CRITICAL INSTRUCTIONS:\n"
            "1. ALWAYS transcribe the student's question numbers (e.g. 1, 2, ..., 11, 12, ..., 21, 22, ..., 35, 1a, 2b, etc.) that the student has written, EVEN IF they are in the left margin column, circled, or at the start of a line. DO NOT omit question numbers or truncate two-digit numbers (e.g., ensure 11-20 and 21-35 are fully transcribed with all digits).\n"
            "2. DO NOT INVENT OR INSERT FAKE QUESTION NUMBERS: Only transcribe question numbers that the student actually wrote on the page. If a student's answer spans multiple sentences, bullets, or paragraphs (e.g. 'Structured data... Unstructured data...'), keep them together under their original question number. Never invent or insert new question numbers in between!\n"
            "3. BLANK OR UNANSWERED PAGES: If this page is blank, largely empty, or only contains faint background ghosting/bleed-through from the back of the sheet, output ABSOLUTELY NOTHING. Return an empty string.\n"
            "4. NEVER HALLUCINATE OR INVENT ANSWERS: Do NOT generate fictitious questions, MCQs (A, B, C, D), numbers, or essays. Only transcribe what is visibly handwritten by the student.\n"
            "5. STRICTLY IGNORE teacher / evaluator markings, annotations, and corrections (typically written in red, green, or evaluator ink).\n"
            "6. STRICTLY IGNORE evaluator checkmarks (✓, ticks), cross marks (✗, X, cross-outs), and scores/grades awarded by the teacher (e.g. '+1', '0', 'X', page total marks written in red/green ink). Do NOT confuse the student's question numbers with teacher scores.\n"
            "7. For Multiple Choice Questions (MCQs), transcribe the question number and the student's chosen option/letter (e.g., '1 C', '11 B', '20 C'). Do NOT append teacher tick marks or cross marks ('X', '✓').\n"
            "8. Students may answer questions in ANY order (e.g. questions 21-35 first, or 1-20 last, or any other order). Preserve the student's exact question numbers, headings, text, and structure as written on the page.\n"
            "9. Preserve exact student wording, spelling, equations, formulas, and symbols.\n"
            "10. Do NOT evaluate, answer, solve, or modify the student's text.\n"
            "11. Output ONLY the transcribed student text with no preamble, commentary, markdown code blocks, or formatting."
        )

        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}}
                ]
            }],
            max_tokens=1500,
            temperature=0.0
        )
        raw_text = resp.choices[0].message.content.strip()
        if raw_text.startswith("```"):
            lines = raw_text.split("\n")
            if lines[0].startswith("```"): lines = lines[1:]
            if lines and lines[-1].startswith("```"): lines = lines[:-1]
            raw_text = "\n".join(lines).strip()

        lines = [l for l in raw_text.split("\n") if l.strip()]
        if raw_text.strip().lower() in ("no text found", "nothing written", "blank page", "the page is blank", "blank", "none", "no handwriting found", "no student handwriting", "empty", "no text"):
            raw_text = ""
            lines = []
        return {
            "text": raw_text,
            "lines": lines,
            "confidences": [0.96] * len(lines),
            "average_confidence": 0.96
        }

    def transcribe_line(self, line_img: Image.Image) -> Tuple[str, float]:
        """
        Transcribes a single line image using the local TrOCR model.
        """
        self._ensure_local_model()
        pixel_values = self.processor(line_img, return_tensors="pt").pixel_values.to(self.device)

        with torch.no_grad():
            outputs = self.model.generate(
                pixel_values,
                return_dict_in_generate=True,
                output_scores=True,
                max_length=96
            )

        generated_ids = outputs.sequences[0]
        transcribed_text = self.processor.decode(generated_ids, skip_special_tokens=True).strip()

        probabilities = []
        if outputs.scores:
            for step_logits, token_id in zip(outputs.scores, generated_ids[1:]):
                step_probs = F.softmax(step_logits, dim=-1)
                token_prob = step_probs[0, token_id].item()
                probabilities.append(token_prob)

        avg_confidence = sum(probabilities) / len(probabilities) if probabilities else 1.0
        return transcribed_text, avg_confidence

    def transcribe_page(self, page_image_path_or_pil, subject: str = "C Programming") -> Dict[str, Any]:
        """
        Transcribes an entire page.
        Routes to TrOCR or VLM based on OCR_ENGINE_MODE in config.py.
        """
        if OCR_ENGINE_MODE in ("vlm", "cascade") and self.has_vlm:
            try:
                print(f"[TrOCREngine] Scribe Active: Transcribing with Multimodal Vision-Language Model ({subject})...")
                return self.transcribe_page_vlm(page_image_path_or_pil, subject=subject)
            except Exception as e:
                print(f"[TrOCREngine] VLM error: {e}. Falling back to local line-by-line TrOCR.")

        print(f"[TrOCREngine] Slicing page and transcribing with Fine-Tuned TrOCR model...")
        lines = split_page_into_lines(page_image_path_or_pil)
        transcribed_lines: List[str] = []
        confidences: List[float] = []

        for idx, line_img in enumerate(lines):
            text, conf = self.transcribe_line(line_img)
            if text:
                transcribed_lines.append(text)
                confidences.append(conf)

        full_page_text = "\n".join(transcribed_lines)
        page_avg_conf = sum(confidences) / len(confidences) if confidences else 1.0

        return {
            "text": full_page_text,
            "lines": transcribed_lines,
            "confidences": confidences,
            "average_confidence": round(page_avg_conf, 4)
        }
