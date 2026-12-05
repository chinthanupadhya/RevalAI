"""Generates the content-rich 18-slide BMSCE CSE RevalAI presentation PDF."""

from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, PageBreak
)
from reportlab.pdfgen import canvas


PDF_PATH = "/Users/chinthangupadhya/RevalAI/RevalAI_BMSCE_Presentation_Final.pdf"
LOGO_PATH = "/Users/chinthangupadhya/RevalAI/bmsce_logo.png"

PAGE_WIDTH = 10.0 * inch
PAGE_HEIGHT = 7.5 * inch
SLIDE_SIZE = (PAGE_WIDTH, PAGE_HEIGHT)

NAVY = colors.HexColor("#1E3A8A")
INDIGO = colors.HexColor("#3730A3")
SLATE = colors.HexColor("#1E293B")
MUTED = colors.HexColor("#475569")
LIGHT_BG = colors.HexColor("#F8FAFC")
BORDER = colors.HexColor("#CBD5E1")
ACCENT_BG = colors.HexColor("#EEF2FF")
SOFT_GREEN = colors.HexColor("#ECFDF5")
GREEN_BORDER = colors.HexColor("#6EE7B7")


class BMSCESlideCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pages = []

    def showPage(self):
        self.pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self.pages)
        for idx, page in enumerate(self.pages):
            self.__dict__.update(page)
            self._draw_chrome(idx + 1, total)
            super().showPage()
        super().save()

    def _draw_chrome(self, page_no: int, total: int):
        self.saveState()
        self.setFillColor(NAVY)
        self.rect(0, PAGE_HEIGHT - 0.13 * inch, PAGE_WIDTH, 0.13 * inch, stroke=0, fill=1)

        if page_no not in (1, total):
            if Path(LOGO_PATH).exists():
                self.drawImage(
                    LOGO_PATH,
                    PAGE_WIDTH - 0.88 * inch,
                    PAGE_HEIGHT - 0.84 * inch,
                    width=0.54 * inch,
                    height=0.54 * inch,
                    mask="auto",
                )
            self.setStrokeColor(BORDER)
            self.setLineWidth(0.8)
            self.line(0.5 * inch, 0.50 * inch, PAGE_WIDTH - 0.5 * inch, 0.50 * inch)
            self.setFont("Helvetica", 8.2)
            self.setFillColor(MUTED)
            self.drawString(
                0.5 * inch,
                0.30 * inch,
                "RevalAI (23CS5PCOOM) · Dept. of Computer Science & Engineering · B.M.S. College of Engineering",
            )
            self.setFont("Helvetica-Bold", 8.8)
            self.drawRightString(PAGE_WIDTH - 0.5 * inch, 0.30 * inch, f"{page_no} / {total}")
        elif page_no == 1:
            self.setStrokeColor(colors.HexColor("#C7D2FE"))
            self.setLineWidth(1.5)
            self.rect(0.26 * inch, 0.26 * inch, PAGE_WIDTH - 0.52 * inch, PAGE_HEIGHT - 0.52 * inch, stroke=1, fill=0)
        self.restoreState()


def build_styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("Title", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=28, leading=34, textColor=NAVY, alignment=1),
        "subtitle": ParagraphStyle("Sub", parent=base["Normal"], fontName="Helvetica", fontSize=13, leading=18, textColor=MUTED, alignment=1),
        "meta": ParagraphStyle("Meta", parent=base["Normal"], fontName="Helvetica", fontSize=11, leading=15.5, textColor=SLATE, alignment=1),
        "h1": ParagraphStyle("H1", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=NAVY, spaceAfter=8),
        "h2": ParagraphStyle("H2", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=12, leading=15.5, textColor=INDIGO, spaceBefore=4, spaceAfter=3),
        "body": ParagraphStyle("Body", parent=base["Normal"], fontName="Helvetica", fontSize=10.5, leading=14.8, textColor=SLATE, spaceAfter=4),
        "bullet": ParagraphStyle("Bullet", parent=base["Normal"], fontName="Helvetica", fontSize=10.2, leading=14.2, textColor=SLATE, leftIndent=12, spaceAfter=4),
        "card_title": ParagraphStyle("CardTitle", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=10.8, leading=14, textColor=NAVY, spaceAfter=3),
        "card_body": ParagraphStyle("CardBody", parent=base["Normal"], fontName="Helvetica", fontSize=9.6, leading=13.2, textColor=SLATE, spaceAfter=2),
        "th": ParagraphStyle("TH", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.3, leading=12.2, textColor=colors.white),
        "td": ParagraphStyle("TD", parent=base["Normal"], fontName="Helvetica", fontSize=8.9, leading=12.2, textColor=SLATE),
        "thank": ParagraphStyle("Thank", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=34, leading=40, textColor=NAVY, alignment=1),
    }


def make_table(data, col_widths, st, pad=5):
    rows = []
    for r_idx, row in enumerate(data):
        style = st["th"] if r_idx == 0 else st["td"]
        rows.append([Paragraph(str(c), style) for c in row])
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ("GRID", (0, 0), (-1, -1), 0.55, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), pad),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    return tbl


def make_cards_grid(cards, col_widths, st, bg=ACCENT_BG, border=BORDER):
    """Renders a 2-column grid of titled cards."""
    rows = []
    for r in cards:
        row_cells = []
        for title, body_lines in r:
            html = f"<b>{title}</b><br/>" + "<br/>".join(f"• {line}" for line in body_lines)
            row_cells.append(Paragraph(html, st["card_body"]))
        rows.append(row_cells)
    tbl = Table(rows, colWidths=col_widths)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("GRID", (0, 0), (-1, -1), 0.7, border),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    return tbl


def b(text, st):
    return Paragraph(f"• {text}", st["bullet"])


def build_pdf():
    st = build_styles()
    doc = SimpleDocTemplate(
        PDF_PATH,
        pagesize=SLIDE_SIZE,
        leftMargin=0.5 * inch,
        rightMargin=0.5 * inch,
        topMargin=0.45 * inch,
        bottomMargin=0.58 * inch,
    )
    story = []

    # 1. Title Slide
    story.append(Spacer(1, 0.25 * inch))
    if Path(LOGO_PATH).exists():
        img = Image(LOGO_PATH, width=1.1 * inch, height=1.1 * inch)
        img.hAlign = "CENTER"
        story.append(img)
    story.append(Spacer(1, 0.14 * inch))
    story.append(Paragraph("B.M.S. College of Engineering, Bengaluru", st["meta"]))
    story.append(Paragraph("Department of Computer Science & Engineering", st["meta"]))
    story.append(Spacer(1, 0.22 * inch))
    story.append(Paragraph("RevalAI", st["title"]))
    story.append(Spacer(1, 0.06 * inch))
    story.append(Paragraph("Neuro-Symbolic Automated Handwritten Answer Script & UML Diagram Re-Evaluation System", st["subtitle"]))
    story.append(Spacer(1, 0.10 * inch))
    story.append(Paragraph("Target Benchmark: <b>23CS5PCOOM — Object Oriented Modelling (50-Mark CIE Booklets)</b>", st["meta"]))
    story.append(Spacer(1, 0.30 * inch))
    info = [
        ["Submitted By", "Project Guide"],
        ["Name 1 (USN 1)<br/>Name 2 (USN 2)", "Guide Name<br/>Designation, Dept. of CSE, BMSCE"],
    ]
    story.append(make_table(info, [4.45 * inch, 4.45 * inch], st, pad=7))
    story.append(PageBreak())

    # 2. Outline
    story.append(Paragraph("Outline", st["h1"]))
    outline_rows = [
        ["Section", "Focus in RevalAI"],
        ["1. Introduction", "CIE booklet structure (23CS5PCOOM), 3-layer neuro-symbolic architecture, and cost/evidence guarantees"],
        ["2. Problem Statement", "Front-sheet grid errors, OR-choice ambiguity, VLM benchmark leakage, and fractional mark drift"],
        ["3. Literature Survey", "TrOCR, Short-Answer Grading (ASAG), Multimodal Diagram VLM Grading, and Logic-LM"],
        ["4. Comparison of Methods", "Manual vs. Pure OCR vs. Single-Pass VLM vs. RevalAI v2 (3-Layer Blind + Deterministic)"],
        ["5. High Level Design", "Ingestion → Layer 1 Front-Sheet Solver → Layer 2 Keyword Router → Layer 3 Blind Specialist Graders"],
        ["6. Detailed Design", "6×5 arithmetic invariants, diagram cropping, second-chance crop verification, and contradiction checks"],
        ["7. Requirements", "Hardware targets (Apple Silicon / x86_64) and Python/FastAPI/Vision/RapidFuzz software stack"],
        ["8. Module Functionalities", "frontsheet/, preprocessing.py, routing/, blind_extractor.py, graders/, synonyms.py, llm_client.py"],
        ["9. Implementation", "FastAPI REST API, oom.json rubric, CLI eval/oracle harness, and Needs-Review faculty UI"],
        ["10. Results", "5-student BMSCE OOM verification (dev + holdout splits), exact teacher mark recovery, and cost telemetry"],
        ["11. Applications & 12. References", "University CIE audits, UML assessment, faculty QA, and academic citations"],
    ]
    story.append(make_table(outline_rows, [2.3 * inch, 6.6 * inch], st, pad=4.5))
    story.append(PageBreak())

    # 3. Introduction
    story.append(Paragraph("Introduction", st["h1"]))
    story.append(b("University Continuous Internal Evaluation (CIE) re-evaluation for courses like <b>23CS5PCOOM (Object Oriented Modelling)</b> requires faculty to re-verify 50-mark handwritten booklets under strict turnaround deadlines.", st))
    story.append(b("OOM scripts mix <b>free-form cursive theory</b>, <b>hand-drawn UML State Machine and Class Diagrams</b>, out-of-order sub-questions, crossed-out attempts, and a <b>6×5 red-ink front-sheet marks grid</b>.", st))
    story.append(Spacer(1, 0.06 * inch))
    intro_cards = [
        [
            ("RevalAI 3-Layer Neuro-Symbolic Architecture", [
                "<b>Layer 1 (Ground Truth):</b> Two-view front-sheet grid OCR + pure-Python <code>arithmetic_solver.py</code> locks teacher marks.",
                "<b>Layer 2 (Routing):</b> Plain-text cached page fingerprinter + deterministic <code>keyword_router.py</code> resolves OR choices.",
                "<b>Layer 3 (Blind Grading):</b> Blind text/diagram extraction + specialist graders + code-computed verification.",
            ]),
            ("Key Engineering Guarantees", [
                "<b>Zero Benchmark Leakage:</b> Readers never see <code>oom.json</code> model answers or rubric predicates.",
                "<b>Strict Cost Metering:</b> Runs on <code>gpt-4o-mini</code> with hard caps (<code>$0.25/script</code>, <code>12 calls/Q</code>) and <code>usage.jsonl</code> logs.",
                "<b>Evidence-First UI:</b> Unverified or contradictory items hide bare numbers and flag <b>Needs Review</b>.",
            ]),
        ]
    ]
    story.append(make_cards_grid(intro_cards, [4.45 * inch, 4.45 * inch], st))
    story.append(Spacer(1, 0.08 * inch))
    story.append(b("<b>Course Scope (<code>oom.json</code>):</b> Part A (<code>1a, 1b, 2a, 2b</code> × 5M = 20M), Part B (<code>2c OR 2d</code> × 10M), Part C (<code>3a+3b OR 4a+4b</code> × 20M) = <b>50 Marks</b>.", st))
    story.append(PageBreak())

    # 4. Problem Statement
    story.append(Paragraph("Problem Statement", st["h1"]))
    prob_cards = [
        [
            ("1. Manual & Structural Bottlenecks", [
                "Students answer sub-questions out of order across 8–12 pages and attempt both branches of OR choices (<code>2c vs 2d</code>, <code>3 vs 4</code>).",
                "Faculty must manually sum sub-parts, reconcile Part B/C choice totals, and catch omitted pages under tight deadlines.",
            ]),
            ("2. Front-Sheet Grid & OCR Errors", [
                "Handwritten teacher digits suffer from misreads (<code>03 vs 08</code>, <code>10 vs 19</code>, <code>06 → 0.6</code>) and row/column shifts (<code>Row 3 ↔ Row 4</code>, <code>4c → 4b</code>).",
                "Naive OCR without domain caps (<code>1a..2b ≤ 5M</code>, rest <code>≤ 10M</code>) corrupts the ground-truth teacher score.",
            ]),
        ],
        [
            ("3. Single-Pass VLM Failure Modes", [
                "<b>Benchmark Leakage:</b> Seeing the answer key while reading causes VLMs to hallucinate unstated labels (e.g., <code>do/monitorMotion</code>, <code>Enrollment</code>).",
                "<b>JSON Truncation & Drift:</b> Multi-page JSON extraction drops Page 2 answers and produces ungrounded fractions (<code>0.38</code>, <code>1.88</code>).",
            ]),
            ("4. RevalAI Objective", [
                "Separate <b>blind perception</b> from <b>deterministic code-verified scoring</b> so marks are grounded in physical ink.",
                "Provide zoomed diagram crops, targeted second-chance recovery, and cost-bounded execution with offline replay.",
            ]),
        ],
    ]
    story.append(make_cards_grid(prob_cards, [4.45 * inch, 4.45 * inch], st))
    story.append(PageBreak())

    # 5-8. Literature Survey (4 slides)
    lit = [
        (
            "Literature Survey (1/4) — Handwritten Text Recognition",
            "Li, M. et al., <i>“TrOCR: Transformer-based Optical Character Recognition with Pre-trained Models”</i>, AAAI Conference on Artificial Intelligence, Vol. 37, pp. 13094–13102, 2023.",
            [
                ["Aspect", "Details & Relevance to RevalAI"],
                ["<b>Methodology</b>", "Pairs a pre-trained Vision Transformer (ViT) image encoder with an autoregressive Transformer text decoder for end-to-end line-level OCR without CTC or character segmentation."],
                ["<b>Strengths</b>", "Strong recognition accuracy on clean, segmented single-line cursive and printed English text; lightweight local inference."],
                ["<b>Limitations for CIE</b>", "Fails on full-page multi-column exam sheets, cannot parse 2D UML topology (hollow vs. filled diamonds, dashed association lines, state ovals), and struggles with crossed-out ink."],
                ["<b>RevalAI Integration</b>", "RevalAI retains TrOCR as an optional fallback mode (<code>REVALAI_MODE=trocr</code>) while using blind Vision LLM extraction + connected-component diagram cropping in <code>cascade</code> mode."],
            ],
        ),
        (
            "Literature Survey (2/4) — Automated Short-Answer Grading (ASAG)",
            "Burrows, S., Gurevych, I., and Stein, B., <i>“The Eras and Trends of Automatic Short Answer Grading”</i>, Int. Journal of Artificial Intelligence in Education (IJAIED), Vol. 25, pp. 60–117, 2015.",
            [
                ["Aspect", "Details & Relevance to RevalAI"],
                ["<b>Methodology</b>", "Surveys 35+ ASAG systems across concept mapping, information extraction, corpus similarity, and machine learning over rubric-aligned short answers."],
                ["<b>Strengths</b>", "Establishes that decomposing answers into explicit rubric predicates and keyword/concept groups improves grading consistency and faculty explainability."],
                ["<b>Limitations for CIE</b>", "Assumes clean digital text inputs; lacks mechanisms for handwritten OCR noise, student synonym shorthand, or mixed prose-and-diagram hybrid questions."],
                ["<b>RevalAI Integration</b>", "<code>oom.json</code> decomposes all 10 OOM questions into weighted <code>predicates</code>, <code>required_keyword_groups</code>, and explicit <code>partial</code> rules evaluated against blind transcripts."],
            ],
        ),
        (
            "Literature Survey (3/4) — Multimodal VLM Diagram Assessment",
            "Recent Multimodal Vision-Language Model Rubric Grading Studies (2024) on Handwritten STEM & Software Engineering Diagrams.",
            [
                ["Aspect", "Details & Relevance to RevalAI"],
                ["<b>Methodology</b>", "Feeds raw scanned answer pages directly into Vision-Language Models alongside marking schemes to grade equations, flowcharts, and UML diagrams."],
                ["<b>Strengths</b>", "Unified perception of handwritten text, arrows, multiplicities, and spatial layout without brittle domain-specific symbol detectors."],
                ["<b>Limitations for CIE</b>", "Single-pass key-exposed prompts cause <b>benchmark leakage</b> (hallucinating expected textbook names), high token burn at full-page high detail, and contradictory mark rationales."],
                ["<b>RevalAI Integration</b>", "RevalAI enforces <code>BLIND_READER=1</code>, crops dense diagram regions via <code>preprocessing.py</code>, and adds targeted <code>second_chance.py</code> crop verification."],
            ],
        ),
        (
            "Literature Survey (4/4) — Neuro-Symbolic Verification",
            "Pan, L. et al., <i>“Logic-LM: Empowering Large Language Models with Symbolic Solvers for Faithful Logical Reasoning”</i>, Findings of EMNLP, pp. 3806–3824, 2023.",
            [
                ["Aspect", "Details & Relevance to RevalAI"],
                ["<b>Methodology</b>", "Decouples natural-language semantic parsing (LLM) from formal verification (deterministic symbolic solvers) to eliminate reasoning and arithmetic hallucinations."],
                ["<b>Strengths</b>", "Guarantees constraint satisfaction, reproducible arithmetic, and auditable failure modes when perceptual evidence is ambiguous."],
                ["<b>Limitations for CIE</b>", "Pure symbolic solvers require structured intermediate representations; noisy exam scans still need a robust perception and fuzzy-matching bridge."],
                ["<b>RevalAI Integration</b>", "Implemented via Python <code>arithmetic_solver.py</code> (6×5 grid invariants), <code>keyword_router.py</code>, deterministic <code>2d a–f</code> scoring, <code>rapidfuzz</code> evidence checks, and <code>0.5</code>-mark rounding."],
            ],
        ),
    ]
    for title, cite, tbl_data in lit:
        story.append(Paragraph(title, st["h1"]))
        story.append(Paragraph(cite, st["h2"]))
        story.append(Spacer(1, 0.06 * inch))
        story.append(make_table(tbl_data, [1.85 * inch, 7.05 * inch], st, pad=6.5))
        story.append(PageBreak())

    # 9. Comparison of Existing Methods
    story.append(Paragraph("Comparison of Existing Methods", st["h1"]))
    comp = [
        ["Method", "Handwriting OCR", "UML Diagrams", "Benchmark Leakage", "Arithmetic & Partial Rules", "Cost & Auditability"],
        ["Manual Faculty Re-Evaluation", "High (human)", "High (human)", "None", "Prone to totaling & fatigue errors", "Slow (~15–20 min/script); no digital trace"],
        ["Pure OCR + Keywords (TrOCR)", "Good on clean lines", "Not supported", "Low", "Misses synonyms & diagram structure", "Low API cost; high manual cleanup"],
        ["Single-Pass VLM Grader", "High", "Moderate (misses small markers)", "<b>High</b> (echoes key labels)", "Inconsistent fractions (0.38/1.88)", "Unbounded tokens; no per-script caps"],
        ["<b>RevalAI v2 (3-Layer Neuro-Symbolic)</b>", "<b>High</b> (EXIF upright + blind per-page)", "<b>High</b> (cropped regions + specialists + 2nd chance)", "<b>Eliminated</b> (blind read never sees key)", "<b>Deterministic</b> (6×5 solver + 0.5 rounding + partial rules)", "<b>~$0.08/script</b> (<code>gpt-4o-mini</code>), hard USD caps & <code>usage.jsonl</code>"],
    ]
    story.append(make_table(comp, [1.45 * inch, 1.35 * inch, 1.50 * inch, 1.40 * inch, 1.65 * inch, 1.55 * inch], st, pad=5.5))
    story.append(Spacer(1, 0.12 * inch))
    story.append(b("<b>Key Takeaway:</b> RevalAI is the only architecture that combines VLM perceptual flexibility with Python symbolic verification, blind evidence grounding, and hard per-script budget enforcement.", st))
    story.append(PageBreak())

    # 10. High Level Design
    story.append(Paragraph("High Level Design — 3-Layer Neuro-Symbolic Pipeline", st["h1"]))
    arch_flow = [
        ["Stage", "Component / Files", "Data Flow & Key Invariants"],
        ["<b>0. Ingestion & Hygiene</b>", "<code>submissions.py</code>, <code>pipeline.py</code>, <code>preprocessing.py</code>", "PDF → <code>pypdfium2</code> 200 DPI JPEG → EXIF-only upright rotation (0 VLM calls) → ruled-line suppression & connected-component zoomed diagram crops."],
        ["<b>1. Layer 1: Front-Sheet Anchor</b>", "<code>frontsheet/grid_extractor.py</code>, <code>arithmetic_solver.py</code>", "Two-view grid extraction (totals first, then sub-cells) → Python 6×5 solver fixes shifts & misreads → <b>Locked Teacher Marks</b>."],
        ["<b>2. Layer 2: Plain-Text Routing</b>", "<code>routing/fingerprinter.py</code>, <code>keyword_router.py</code>", "Cached plain-text page fingerprints (no JSON truncation) → <code>TOPIC_RULES</code> override noisy student labels → content-first OR-group selection + coverage stats."],
        ["<b>3. Layer 3A: Blind Extraction</b>", "<code>graders/blind_extractor.py</code>", "Parallel per-page blind reading (zero rubric/key) → drops <code>[struck]</code> ink → verbatim text + literal UML JSON (states, transitions, classes, diamonds)."],
        ["<b>4. Layer 3B: Judge, 2nd Chance & Lock</b>", "<code>theory/state/class_diagram_grader.py</code>, <code>second_chance.py</code>, <code>synonyms.py</code>, <code>common.py</code>", "Keyword gate + LLM judge + objective <code>2d a–f</code> + targeted crop recovery (<code>≤4/script</code>) + <code>verify_item_evidence()</code> → <code>result.json</code> & UI."],
    ]
    story.append(make_table(arch_flow, [1.85 * inch, 2.35 * inch, 4.70 * inch], st, pad=5.5))
    story.append(Spacer(1, 0.10 * inch))
    story.append(b("<b>Caching & Replay:</b> Orientation and page fingerprints are cached in <code>v2_cache.json</code>; <code>llm_client.py</code> supports deterministic record/replay for zero-cost offline regression testing.", st))
    story.append(PageBreak())

    # 11. Detailed Design
    story.append(Paragraph("Detailed Design — Core Algorithms & Verification", st["h1"]))
    det_cards = [
        [
            ("Layer 1: 6×5 Arithmetic & Shift Solver", [
                "Enforces OOM caps first: <code>1a..2b ≤ 5M</code>, <code>2c..4b ≤ 10M</code>.",
                "Fixes leading-zero decimals (<code>0.6 → 6.0</code>), vertical Row 3↔4 shifts, and horizontal <code>4c → 4b</code> column shifts.",
                "Recovers single missing cells from <code>Q_total</code> & <code>grand_total</code>; flags multi-cell conflicts for manual review.",
            ]),
            ("Layer 2 & 3A: Routing + Diagram Cropping", [
                "<code>keyword_router.py</code> prioritizes domain keywords (e.g., <i>guard condition</i> → <code>1b</code>) over misnumbered student headers.",
                "<code>crop_diagram_regions()</code> removes horizontal ruled lines via row-projection and crops top-2 dense ink boxes so diamond fills, dashed lines, and oval text stay crisp.",
                "Tracks per-page coverage (blocks read, mapped, unmapped).",
            ]),
        ],
        [
            ("Layer 3B: Second-Chance Crop & Objective Code", [
                "For 0/partial items, <code>second_chance.py</code> locates <code>[ymin, xmin, ymax, xmax]</code>, crops high-res patch, blind-reads crop (no key), and requires <code>rapidfuzz.partial_ratio ≥ 75</code>.",
                "<b>Objective <code>2d a–f</code>:</b> Code directly compares extracted event classifications (Signal/Time/Change) against the key.",
                "<b>Synonyms:</b> Maps valid shorthand (<code>many to 1..*</code>, <code>degrades</code>, <code>reduces</code>, <code>Assigned/SectionTeaching</code>).",
            ]),
            ("Evidence, Contradiction & Cost Guards", [
                "<code>verify_item_evidence()</code> catches contradictions (full marks + <i>missing/unclear/does not</i>) and unverified quotes → sets <code>Needs Review</code> and hides bare numbers.",
                "<code>round_half_mark()</code> enforces <code>0.5</code>-mark increments.",
                "<code>RunMeter</code> logs tokens/latency/USD to <code>usage.jsonl</code> and enforces <code>$0.25/script</code>, <code>$2.00/run</code>, <code>$5.00/day</code>, <code>12 calls/Q</code>.",
            ]),
        ],
    ]
    story.append(make_cards_grid(det_cards, [4.45 * inch, 4.45 * inch], st))
    story.append(PageBreak())

    # 12. Hardware & Software Requirements
    story.append(Paragraph("Hardware and Software Requirements", st["h1"]))
    hw_tbl = [
        ["Hardware Component", "Minimum / Development Specification", "Purpose in RevalAI"],
        ["<b>Processor (CPU)</b>", "Apple Silicon (M1/M2/M3) or 64-bit x86_64 (4+ cores)", "Parallel PDF rendering, PIL/SciPy cropping, Python solver"],
        ["<b>Memory (RAM)</b>", "8 GB minimum (16 GB recommended)", "Concurrent 200 DPI page buffers & FastAPI worker threads"],
        ["<b>Storage & Network</b>", "2 GB free SSD + Broadband HTTPS access", "<code>storage/</code> images, <code>runs/</code> logs, OpenAI API calls"],
    ]
    story.append(make_table(hw_tbl, [1.75 * inch, 3.25 * inch, 3.90 * inch], st, pad=5))
    story.append(Spacer(1, 0.12 * inch))
    sw_tbl = [
        ["Software Layer", "Technology / Library Stack", "Role in Project"],
        ["<b>Backend & API</b>", "Python 3.11+, FastAPI, Uvicorn, Pydantic v2", "Async submission lifecycle, schema validation, REST endpoints"],
        ["<b>PDF & Image Processing</b>", "<code>pypdfium2</code>, Pillow (PIL), NumPy, SciPy", "200 DPI rendering, EXIF rotation, connected-component diagram crops"],
        ["<b>Vision & Verification</b>", "OpenAI SDK (<code>gpt-4o-mini</code>), RapidFuzz", "Blind OCR/diagram reading, judge, fuzzy quote containment (≥75%)"],
        ["<b>Frontend Dashboard</b>", "HTML5, Tailwind CSS, Vanilla JS (<code>index.html</code>)", "Side-by-side page viewer, Needs-Review flags, teacher Accept/Override"],
    ]
    story.append(make_table(sw_tbl, [1.75 * inch, 3.25 * inch, 3.90 * inch], st, pad=5))
    story.append(PageBreak())

    # 13. Functionalities of the Modules
    story.append(Paragraph("Functionalities of the Modules", st["h1"]))
    mods = [
        ["Module Path", "Core Responsibility & Key Functions"],
        ["<code>routers/submissions.py</code>", "Exposes 11 REST endpoints: create submission, upload pages/front-sheet, trigger async <code>/process</code>, poll <code>/status</code>, inspect <code>/results</code>, and save teacher <code>/review</code> overrides."],
        ["<code>services/frontsheet/</code>", "<code>grid_extractor.py</code> extracts 6×5 marks table in two views; <code>arithmetic_solver.py</code> solves row/column shifts, decimal errors, and domain caps."],
        ["<code>services/preprocessing.py</code>", "<code>crop_diagram_regions()</code> & <code>crop_normalized_bbox()</code> isolate dense UML diagram boxes at high resolution without OpenCV."],
        ["<code>services/routing/</code>", "<code>fingerprinter.py</code> generates cached plain-text page summaries; <code>keyword_router.py</code> maps pages to <code>1a..4b</code>, resolves OR groups, and logs coverage."],
        ["<code>graders/blind_extractor.py</code>", "Runs parallel per-page blind extraction (zero rubric exposure), strips <code>[struck]</code> text, and returns verbatim prose + literal UML structures."],
        ["<code>graders/{theory,state_machine,class_diagram}_grader.py</code>", "Mode-specific judges: enforces keyword gates, explicit <code>partial</code> rules, objective <code>2d a–f</code> scoring, and <code>0.5</code>-mark rounding."],
        ["<code>graders/second_chance.py</code> & <code>common.py</code>", "Targeted Locate → Crop → Blind-Read → Quote-Verify recovery (max 4/script) plus <code>verify_item_evidence()</code> contradiction & quote gating."],
        ["<code>services/synonyms.py</code> & <code>llm_client.py</code>", "Canonicalizes UML shorthand (<code>many to 1..*</code>, <code>Assigned/SectionTeaching</code>); <code>RunMeter</code> tracks <code>usage.jsonl</code>, enforces USD/call caps, and replays cached runs."],
    ]
    story.append(make_table(mods, [2.55 * inch, 6.35 * inch], st, pad=4.2))
    story.append(PageBreak())

    # 14. Implementation
    story.append(Paragraph("Implementation — API, Rubric, CLI & Faculty UI", st["h1"]))
    imp_cards = [
        [
            ("FastAPI Lifecycle & Persistence", [
                "<code>POST /submissions</code> → <code>/images</code> → <code>/front-sheet</code> → <code>POST /process</code> (background worker) → <code>GET /status</code> polling.",
                "Persists <code>v2_cache.json</code> (orientation + page fingerprints) and <code>result.json</code> (locked teacher marks, AI scores, evidence, coverage).",
                "<code>POST /results/{q}/review</code> stores faculty Accept/Override decisions.",
            ]),
            ("OOM Rubric (<code>oom.json</code>)", [
                "Models all 10 <code>23CS5PCOOM</code> questions (<code>1a..4b</code>) with <code>hybrid</code> and <code>diagram</code> eval modes.",
                "Defines <code>or_groups</code> (<code>partB_choice</code>, <code>partC_choice</code>), weighted <code>predicates</code>, <code>required_keyword_groups</code>, and explicit <code>partial</code> rules.",
                "Subject-agnostic design: new courses drop into <code>backend/app/rubrics/</code>.",
            ]),
        ],
        [
            ("Evaluation & Oracle CLI (<code>scripts/</code>)", [
                "<code>run_oom_run.py</code>: Dry-run cost projection, metered batch execution, and offline record/replay.",
                "<code>eval.py</code>: Computes MAE, bias, Cohen's κ; enforces <code>splits.json</code> holdout lock unless <code>--final</code> is passed.",
                "<code>oracle_test.py</code>: Re-runs only the judge on hand-corrected extractions to isolate OCR vs. rubric bottlenecks.",
            ]),
            ("Faculty Re-Evaluation UI (<code>index.html</code>)", [
                "Side-by-side uploaded page viewer + raw OCR transcript + question-by-question breakdown.",
                "Displays <b>Locked Teacher</b> vs. <b>AI Verified</b> totals and per-predicate evidence highlights.",
                "Hides bare AI numbers behind a <b>Needs Review</b> badge whenever <code>contradiction</code> or <code>evidence_unverified</code> triggers.",
            ]),
        ],
    ]
    story.append(make_cards_grid(imp_cards, [4.45 * inch, 4.45 * inch], st))
    story.append(PageBreak())

    # 15. Results
    story.append(Paragraph("Results — BMSCE OOM Verification & Cost Telemetry", st["h1"]))
    res_tbl = [
        ["Student (USN)", "Split", "Expected Teacher", "RevalAI Locked", "Verified Front-Sheet & Pipeline Outcome"],
        ["Navya Pandey (1BF24CS196)", "Holdout", "47.0 / 50", "<b>47.0 / 50</b>", "Exact match; fixed <code>4a: 19→10</code> domain cap & <code>2d: 9</code> reconciliation"],
        ["N. Sreekar Reddy (1BF24CS187)", "Dev", "42.0 / 50", "<b>42.0 / 50</b>", "Exact match; multi-page hybrid & diagram routing reconciled"],
        ["Nalluri Dhanyasri (1BF24CS189)", "Dev", "29.0 / 50", "<b>29.0 / 50</b>", "Exact match; repaired horizontal column shift (<code>4c → 4b</code>)"],
        ["Pranav Raghuraman (1BF24CS223)", "Dev", "28.0 / 50", "<b>28.0 / 50</b>", "Exact match; recovered shifted <code>1a=1</code> & <code>4a=5</code> sub-cell marks"],
        ["Namit Raj (1BF241CS190)", "Dev", "24.0 / 50", "<b>24.0 / 50</b>", "Exact match; fixed <code>08→03</code> & <code>33→24</code>; blind read stopped <code>2b/4b</code> leakage"],
    ]
    story.append(make_table(res_tbl, [2.15 * inch, 0.75 * inch, 1.05 * inch, 1.05 * inch, 3.90 * inch], st, pad=5))
    story.append(Spacer(1, 0.12 * inch))
    tel_cards = [
        [
            ("Cost & Budget Enforcement (<code>gpt-4o-mini</code>)", [
                "Model pricing: <b>$0.15 / 1M</b> input, <b>$0.075 / 1M</b> cached, <b>$0.60 / 1M</b> output (~<b>$0.08/script</b> typical).",
                "Hard safety caps: <code>$0.25/script</code>, <code>$2.00/run</code>, <code>$5.00/day</code>, <code>12 calls/Q</code>, <code>4</code> second-chance crops.",
            ]),
            ("Quality & Safety Outcomes", [
                "<b>5 / 5 (100%)</b> exact teacher total recovery across all available <code>23CS5PCOOM</code> scripts (<code>splits.json</code>).",
                "Eliminates silent false-positive marks via <code>contradiction</code> & <code>evidence_unverified</code> gating (<b>Needs Review</b>).",
            ]),
        ]
    ]
    story.append(make_cards_grid(tel_cards, [4.45 * inch, 4.45 * inch], st, bg=SOFT_GREEN, border=GREEN_BORDER))
    story.append(PageBreak())

    # 16. Applications
    story.append(Paragraph("Applications", st["h1"]))
    app_cards = [
        [
            ("1. University CIE & SEE Re-Evaluation", [
                "Accelerates 50-mark and 100-mark booklet re-evaluation across autonomous institutions (BMSCE / VTU format).",
                "Prioritizes faculty attention on scripts with genuine mark gaps (<code>≥ 1.5M</code>) or <b>Needs Review</b> flags.",
            ]),
            ("2. UML & Software Engineering Assessment", [
                "Grades handwritten State Machine and Class Diagrams (multiplicity, inheritance, association classes, guards).",
                "Adaptable to Database ER diagrams, DFD, and FSM coursework via specialist diagram extractors.",
            ]),
        ],
        [
            ("3. Faculty Quality Assurance & Auditing", [
                "Automatically catches front-sheet totaling mistakes, missed sub-questions, and row/column entry shifts before grade finalization.",
                "Preserves auditable per-predicate evidence and <code>usage.jsonl</code> logs for academic moderation.",
            ]),
            ("4. Multi-Subject Rubric Extensibility", [
                "Decoupled JSON rubric schema (<code>backend/app/rubrics/*.json</code>) enables onboarding new CS courses without rewriting pipeline code.",
                "Supports offline record/replay and <code>oracle_test.py</code> for curriculum rubric calibration.",
            ]),
        ],
    ]
    story.append(make_cards_grid(app_cards, [4.45 * inch, 4.45 * inch], st))
    story.append(PageBreak())

    # 17. References
    story.append(Paragraph("References", st["h1"]))
    refs = [
        "[1] Li, M., Lv, T., Chen, J., Cui, L., Lu, Y., Florencio, D., Zhang, C., Li, Z. and Wei, F., “TrOCR: Transformer-based Optical Character Recognition with Pre-trained Models”, <i>Proceedings of the AAAI Conference on Artificial Intelligence</i>, Vol. 37, pp. 13094–13102, 2023.",
        "[2] Burrows, S., Gurevych, I. and Stein, B., “The Eras and Trends of Automatic Short Answer Grading”, <i>International Journal of Artificial Intelligence in Education</i>, Vol. 25, pp. 60–117, 2015.",
        "[3] Pan, L., Albalak, A., Wang, X. and Wang, W.Y., “Logic-LM: Empowering Large Language Models with Symbolic Solvers for Faithful Logical Reasoning”, <i>Findings of the Association for Computational Linguistics (EMNLP)</i>, pp. 3806–3824, 2023.",
        "[4] Rumbaugh, J., Blaha, M., Premerlani, W., Eddy, F. and Lorensen, W., <i>Object-Oriented Modeling and Design with UML</i>, Pearson Education, 2nd Edition, 2004.",
        "[5] OpenAI, “GPT-4o mini: Advancing Cost-Efficient Intelligence & Multimodal Vision Understanding”, Technical Documentation & API Pricing Specification, 2024.",
        "[6] Bachmann, M., “RapidFuzz: Fast String Matching in Python and C++ using Indel/Levenshtein Metrics”, Open-Source Library Documentation, 2024.",
    ]
    for r in refs:
        story.append(Paragraph(r, st["body"]))
        story.append(Spacer(1, 0.05 * inch))
    story.append(PageBreak())

    # 18. Thank You
    story.append(Spacer(1, 1.15 * inch))
    if Path(LOGO_PATH).exists():
        img2 = Image(LOGO_PATH, width=1.15 * inch, height=1.15 * inch)
        img2.hAlign = "CENTER"
        story.append(img2)
    story.append(Spacer(1, 0.30 * inch))
    story.append(Paragraph("THANK YOU", st["thank"]))
    story.append(Spacer(1, 0.16 * inch))
    story.append(Paragraph("RevalAI — Automated CIE & UML Re-Evaluation (23CS5PCOOM)", st["subtitle"]))
    story.append(Spacer(1, 0.08 * inch))
    story.append(Paragraph("Questions & Live System Walkthrough", st["meta"]))

    doc.build(story, canvasmaker=BMSCESlideCanvas)
    print(f"Generated: {PDF_PATH}")


if __name__ == "__main__":
    build_pdf()
