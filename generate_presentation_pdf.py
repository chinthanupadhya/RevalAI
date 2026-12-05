# generate_presentation_pdf.py
import sys
from pathlib import Path
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
)
from reportlab.pdfgen import canvas

class NumberedCanvas(canvas.Canvas):
    """Two-pass canvas to dynamically compute and display total page count."""
    def __init__(self, *args, **kwargs):
        super(NumberedCanvas, self).__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super(NumberedCanvas, self).showPage()
        super(NumberedCanvas, self).save()

    def draw_page_decorations(self, page_count):
        if self._pageNumber == 1:
            return  # Suppress running header on title page

        self.saveState()
        self.setFont("Helvetica-Bold", 7.5)
        self.setFillColor(colors.HexColor("#4F46E5"))
        self.drawString(50, letter[1] - 32, "REVALAI")
        self.setFont("Helvetica", 7.5)
        self.setFillColor(colors.HexColor("#64748B"))
        self.drawString(95, letter[1] - 32, "·  Automated Answer Script Re-Evaluation System")
        self.drawRightString(letter[0] - 50, letter[1] - 32, "Project Briefing & PPT Deck Guide")
        
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        self.line(50, letter[1] - 38, letter[0] - 50, letter[1] - 38)

        # Running Footer
        self.setStrokeColor(colors.HexColor("#E2E8F0"))
        self.setLineWidth(0.5)
        self.line(50, 38, letter[0] - 50, 38)
        self.drawString(50, 26, "B.M.S. College of Engineering · Department of Computer Science & Engineering")
        page_str = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(letter[0] - 50, 26, page_str)
        self.restoreState()

def build_pdf(filename: str):
    pdf_path = Path(filename).resolve()
    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=letter,
        leftMargin=50,
        rightMargin=50,
        topMargin=44,
        bottomMargin=44
    )

    styles = getSampleStyleSheet()

    # Palette
    c_primary = colors.HexColor("#0F172A")     # Deep Slate
    c_accent = colors.HexColor("#4F46E5")      # Indigo
    c_secondary = colors.HexColor("#0D9488")   # Teal
    c_muted = colors.HexColor("#475569")       # Muted Slate
    c_light_bg = colors.HexColor("#F8FAFC")
    c_card_border = colors.HexColor("#E2E8F0")

    # Typography
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=20,
        leading=24,
        textColor=c_primary,
        spaceAfter=2
    )

    subtitle_style = ParagraphStyle(
        'DocSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10.5,
        leading=14,
        textColor=c_accent,
        spaceAfter=7
    )

    h1_style = ParagraphStyle(
        'SectionH1',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=11.5,
        leading=15,
        textColor=c_primary,
        spaceBefore=6,
        spaceAfter=3,
        keepWithNext=True
    )

    h2_style = ParagraphStyle(
        'SectionH2',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        textColor=c_accent,
        spaceBefore=3,
        spaceAfter=1.5,
        keepWithNext=True
    )

    body_style = ParagraphStyle(
        'BodyTextCustom',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.2,
        leading=11.5,
        textColor=c_primary,
        spaceAfter=2.5
    )

    callout_text = ParagraphStyle(
        'CalloutText',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.8,
        leading=11,
        textColor=c_primary
    )

    slide_title_style = ParagraphStyle(
        'SlideTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        textColor=c_accent
    )

    slide_body_style = ParagraphStyle(
        'SlideBody',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=10,
        textColor=c_primary
    )

    def make_callout(text, bg_color="#EEF2FF", border_color="#C7D2FE"):
        p = Paragraph(text, callout_text)
        t = Table([[p]], colWidths=[letter[0] - 100])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor(bg_color)),
            ('BOX', (0,0), (-1,-1), 0.75, colors.HexColor(border_color)),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4),
            ('LEFTPADDING', (0,0), (-1,-1), 7),
            ('RIGHTPADDING', (0,0), (-1,-1), 7),
        ]))
        return t

    story = []

    # =========================================================================
    # PAGE 1: TITLE, PROJECT SUMMARY & EXECUTIVE OVERVIEW
    # =========================================================================
    story.append(Paragraph("RevalAI", title_style))
    story.append(Paragraph("Automated University Answer Script Re-Evaluation System", subtitle_style))
    
    meta_text = (
        "<b>Institution:</b> B.M.S. College of Engineering, Bengaluru  |  <b>Program:</b> UG CSE 5th Semester Mini Project<br/>"
        "<b>Current Target Domain:</b> Data Science & Analysis — MCQs & Descriptive Rubric Evaluation<br/>"
        "<b>Document Purpose:</b> Complete Technical Documentation, Architecture Breakdown & Ready-to-Use PPT Slide Deck"
    )
    story.append(make_callout(meta_text, bg_color="#F8FAFC", border_color="#CBD5E1"))
    story.append(Spacer(1, 3))

    story.append(Paragraph("1. Executive Summary", h1_style))
    story.append(Paragraph(
        "<b>RevalAI</b> is an automated, AI-assisted university examination re-evaluation system built to eliminate "
        "evaluation bias, human fatigue, totaling blunders, and rubric inconsistencies in university paper grading. "
        "Designed specifically for university examination patterns (demonstrated on Data Science examinations), RevalAI "
        "accepts scanned multi-page handwritten answer booklets (PDF or smartphone images), performs verbatim handwriting extraction "
        "using Multimodal Vision-Language Models, and executes cascaded assessment against official benchmark answer keys and rubrics in under 60 seconds.",
        body_style
    ))
    story.append(Paragraph(
        "Unlike legacy OCR systems that fail on faint handwriting, non-linear question order, or evaluator red ink, RevalAI "
        "features <b>any-order semantic question segmentation</b>, <b>deterministic MCQ verification</b>, and <b>atomic Boolean "
        "predicate rubrics</b> for descriptive questions. Evaluators interact via a modern, glassmorphic dashboard featuring "
        "live discrepancy badges, zoomable handwriting inspection, and authoritative teacher override controls.",
        body_style
    ))

    story.append(Paragraph("2. Problem Statement & Motivation", h1_style))
    story.append(Paragraph(
        "• <b>Exorbitant Delays & Costs:</b> University revaluation currently takes 2 to 4 months and costs students ₹500–₹1,500 per paper, causing academic anxiety and delayed placement eligibility.<br/>"
        "• <b>Examiner Fatigue & Subjectivity:</b> Evaluators grading hundreds of scripts per day exhibit cognitive drift, subjective bias, and overlook correct answers written out of sequence.<br/>"
        "• <b>Totaling & MCQ Mistakes:</b> Manual totaling blunders regularly deprive students of deserving marks on 1-mark MCQs or answers placed on back pages.<br/>"
        "• <b>Failure of Traditional OCR:</b> Tesseract and vanilla OCR cannot parse cursive handwriting, confuse student blue ink with teacher red checkmarks, and hallucinate synthetic text on blank sheets.",
        body_style
    ))

    story.append(Paragraph("3. Core System Objectives", h1_style))
    story.append(Paragraph(
        "1. <b>100% Deterministic MCQ Verification:</b> Verify all multiple-choice questions against official answer keys with zero totaling error.<br/>"
        "2. <b>Any-Order Robustness:</b> Accurately discover and segment answers regardless of whether the student wrote short answers first, MCQs last, or omitted question numbers.<br/>"
        "3. <b>Rubric-Driven Semantic Evaluation:</b> Evaluate descriptive technical responses using atomic criteria (definitions, formulas, comparisons) aligned with university benchmarks.<br/>"
        "4. <b>Teacher-in-the-Loop Transparency:</b> Provide an audit trail showing satisfied/missed criteria while preserving full teacher override authority.",
        body_style
    ))
    story.append(PageBreak())

    # =========================================================================
    # PAGE 2: 5-PILLAR ARCHITECTURE & INNOVATIONS
    # =========================================================================
    story.append(Paragraph("4. End-to-End System Architecture (The 5 Tiers)", h1_style))
    story.append(Paragraph("RevalAI operates across five sequential, fault-tolerant tiers optimized for current Data Science scripts:", body_style))
    story.append(Spacer(1, 2))

    arch_data = [
        [
            Paragraph("<b>Tier</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
            Paragraph("<b>Component</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
            Paragraph("<b>Core Function & Technical Architecture</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
        ],
        [
            Paragraph("<b>Tier 1</b>", body_style),
            Paragraph("<b>High-Res Ingestion & Scribing</b>", body_style),
            Paragraph("PyPDFium2 renders PDF pages at ~200 DPI. Multimodal Vision-Language Model transcribes verbatim blue/black handwriting while strictly ignoring teacher red/green ink, ticks, and margin scores.", body_style)
        ],
        [
            Paragraph("<b>Tier 2</b>", body_style),
            Paragraph("<b>Any-Order Locator & Disentangler</b>", body_style),
            Paragraph("Regex parses explicit headers across all pages. Semantic Question Locator maps unnumbered, shifted, or unordered responses (e.g. Q21–35 written before Q1–20) to official rubric topics.", body_style)
        ],
        [
            Paragraph("<b>Tier 3</b>", body_style),
            Paragraph("<b>Dual-Strategy Grading Engine</b>", body_style),
            Paragraph("• <b>Section A (MCQs 1–20):</b> Deterministic string/regex extraction against official answer keys.<br/>• <b>Section B (Descriptive 21–35):</b> Atomic Boolean predicate evaluation checking core definitions, statistical formulas, and completeness.", body_style)
        ],
        [
            Paragraph("<b>Tier 4</b>", body_style),
            Paragraph("<b>Adaptive Discrepancy Matrix</b>", body_style),
            Paragraph("Dynamically compares teacher's initial mark vs RevalAI mark. Flags discrepancies using adaptive thresholds: &ge;0.5 M for MCQs and &ge;1.0 M for descriptive short answers.", body_style)
        ],
        [
            Paragraph("<b>Tier 5</b>", body_style),
            Paragraph("<b>Teacher-in-the-Loop Dashboard</b>", body_style),
            Paragraph("FastAPI serves interactive glassmorphic UI. Examiner reviews side-by-side page images, inspects criterion checklists, accepts verified marks, or records manual adjustments.", body_style)
        ],
    ]

    arch_table = Table(arch_data, colWidths=[46, 118, 348])
    arch_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), c_accent),
        ('GRID', (0,0), (-1,-1), 0.5, c_card_border),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('TOPPADDING', (0,0), (-1,-1), 3.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3.5),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, c_light_bg]),
    ]))
    story.append(arch_table)
    story.append(Spacer(1, 3))

    story.append(Paragraph("5. Key Technological Innovations", h1_style))

    story.append(Paragraph("A. Any-Order Answer Recognition", h2_style))
    story.append(Paragraph(
        "Students regularly write answers non-linearly (e.g., short answers 21–35 on Pages 1–2, followed by MCQs 1–20 on Pages 3–4). "
        "RevalAI combines expanded line-start regex with a <b>Semantic Question Locator</b> that attributes answers by academic topic "
        "and benchmark model answer, rather than assuming rigid numerical order.",
        body_style
    ))

    story.append(Paragraph("B. Disentangling Adjacent Short-Answer Questions", h2_style))
    story.append(Paragraph(
        "When students answer multiple short questions on the same page, standard OCR frequently merges them. RevalAI suppresses "
        "multi-page concatenation for short-answer questions (&le;2 marks) and cleanly isolates Question 26 (Structured Data), Question 27 "
        "(Outliers), and Question 28 (Data Pre-processing) with zero cross-question bleed-through.",
        body_style
    ))

    story.append(Paragraph("C. Red-Ink Teacher Annotation Suppression", h2_style))
    story.append(Paragraph(
        "Evaluator checkmarks (✓), cross-outs (✗), and margin scores often overlap student handwriting. RevalAI’s prompt isolates "
        "student blue/black ink while filtering out evaluator red ink, ensuring that the student's genuine response is evaluated objectively.",
        body_style
    ))
    story.append(PageBreak())

    # =========================================================================
    # PAGE 3: ASSESSMENT STRATEGIES, DISCREPANCY & UI
    # =========================================================================
    story.append(Paragraph("6. Assessment Implementation: Data Science Examination", h1_style))
    story.append(Paragraph(
        "The current production pipeline is specialized for the <b>Data Science Examination</b> (50 Marks total: 20 MCQs + 15 Descriptive Questions):",
        body_style
    ))
    story.append(Spacer(1, 2))

    domain_data = [
        [
            Paragraph("<b>Exam Section</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
            Paragraph("<b>Question Scope & Weight</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
            Paragraph("<b>Current Evaluation Strategy & Validation Pipeline</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
        ],
        [
            Paragraph("<b>Section A: MCQs</b><br/>Objective Questions", body_style),
            Paragraph("Q1 to Q20<br/>(1 Mark each = 20M)", body_style),
            Paragraph("• Deterministic string & regex extraction matching student letter choices (A, B, C, D) against ground truth answer key.<br/>• Eliminates 100% of human totaling and misreading errors on objective questions.", body_style)
        ],
        [
            Paragraph("<b>Section B: Statistical Concepts</b><br/>Descriptive Theory", body_style),
            Paragraph("Q21 to Q27<br/>(2 Marks each = 14M)", body_style),
            Paragraph("• Atomic Boolean predicates checking foundational mathematical & statistical definitions (e.g., standard deviation for outliers, IQR, structured vs unstructured data).<br/>• Awards partial credit (1.0 M) for core definition, full credit (2.0 M) for context/formula.", body_style)
        ],
        [
            Paragraph("<b>Section B: Data Engineering</b><br/>Pre-processing & Pipeline", body_style),
            Paragraph("Q28 to Q35<br/>(2 Marks each = 16M)", body_style),
            Paragraph("• Rubric breakdown checking data cleaning, missing value imputation, dataset splitting (train/val/test), and feature transformation.<br/>• Semantic topic matching prevents overlapping text between adjacent answers.", body_style)
        ],
    ]

    domain_table = Table(domain_data, colWidths=[110, 105, 297])
    domain_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), c_primary),
        ('GRID', (0,0), (-1,-1), 0.5, c_card_border),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('TOPPADDING', (0,0), (-1,-1), 3.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3.5),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, c_light_bg]),
    ]))
    story.append(domain_table)
    story.append(Spacer(1, 2))

    future_callout = (
        "<b>Future Extension: Programming Language Support (Roadmap)</b><br/>"
        "While the current implementation focuses comprehensively on Data Science examinations, the architecture is designed "
        "to accommodate programming languages (C, Java, Python) in future releases. Planned extensions include Abstract Syntax Tree (AST) "
        "compiler validation (using <code>pycparser</code> and Python's native <code>ast</code>) to verify pointer safety, class hierarchies, and algorithmic correctness."
    )
    story.append(make_callout(future_callout, bg_color="#F8FAFC", border_color="#CBD5E1"))
    story.append(Spacer(1, 2))

    story.append(Paragraph("7. Adaptive Discrepancy & Flagging Engine", h1_style))
    story.append(Paragraph(
        "Standard automated systems fail on 1-mark MCQs because a rigid 1.5-mark threshold ignores a 1.0-mark mistake (a 100% error!). "
        "RevalAI implements <b>Dynamic Adaptive Discrepancy Thresholds</b> tailored to question weight:",
        body_style
    ))

    thresh_box = (
        "<b>• 1-Mark Multiple Choice Questions (Q1–Q20):</b> Flagged if |Suggested - Initial| &ge; <b>0.5 Marks</b>.<br/>"
        "<b>• 2-Mark Short Answer Questions (Q21–Q35):</b> Flagged if |Suggested - Initial| &ge; <b>1.0 Mark</b>.<br/>"
        "<b>• Unattempted Question Protection:</b> Flagged as critical if teacher awarded marks on a blank response.<br/>"
        "<b>• Indistinct Handwriting:</b> Flagged with <code>low_ocr_confidence_review</code> if token certainty &lt; 70%."
    )
    story.append(make_callout(thresh_box, bg_color="#FEF3C7", border_color="#FDE68A"))
    story.append(Spacer(1, 2))

    story.append(Paragraph("8. User Interface & Examiner Experience", h1_style))
    story.append(Paragraph(
        "The RevalAI dashboard (<code>index.html</code>) was built with modern glassmorphism in Tailwind CSS:<br/>"
        "• <b>Fast-Jump Question Pill Bar:</b> 35 interactive question chips (Q1..Q35) with pulsing amber dots indicating review flags.<br/>"
        "• <b>Filter Tabs:</b> Filter dynamically by <i>All Questions (35)</i>, <i>Review Flags</i>, <i>MCQs (1–20)</i>, or <i>Descriptive (21–35)</i>.<br/>"
        "• <b>Fullscreen Script Inspector:</b> Built-in lightbox with Zoom In (+), Zoom Out (-), and Pan controls to inspect faint pencil strokes.<br/>"
        "• <b>One-Click Batch Acceptance:</b> 'Accept All Verified' button updates all non-discrepant marks in parallel.",
        body_style
    ))
    story.append(PageBreak())

    # =========================================================================
    # PAGE 4: TECHNICAL STACK & REAL-WORLD AUDIT
    # =========================================================================
    story.append(Paragraph("9. Full Technology Stack", h1_style))

    tech_data = [
        [Paragraph("<b>Layer</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
         Paragraph("<b>Technologies & Libraries</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
         Paragraph("<b>Role in RevalAI</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white))],
        [
            Paragraph("Backend API", body_style),
            Paragraph("FastAPI, Uvicorn, Python 3.11, Pydantic v2", body_style),
            Paragraph("Asynchronous pipeline orchestration, strict schema validation, RESTful API endpoints.", body_style)
        ],
        [
            Paragraph("Vision Scribing", body_style),
            Paragraph("OpenAI Multimodal VLM (gpt-4o-mini / gpt-4o), PyPDFium2", body_style),
            Paragraph("High-DPI PDF rasterization, student handwriting OCR with teacher red ink suppression.", body_style)
        ],
        [
            Paragraph("Evaluation Engine", body_style),
            Paragraph("Python 3.11, Regex Pattern Anchors, Atomic Rubrics", body_style),
            Paragraph("Deterministic answer key validation for MCQs; multi-criteria Boolean rubric scoring for theory.", body_style)
        ],
        [
            Paragraph("Frontend UI", body_style),
            Paragraph("Tailwind CSS, Plus Jakarta Sans, Fira Code, Vanilla JS", body_style),
            Paragraph("Glassmorphic dark dashboard, interactive script lightbox, live discrepancy badges.", body_style)
        ],
        [
            Paragraph("Persistence", body_style),
            Paragraph("Local JSON File Store, Disk-backed Session Storage", body_style),
            Paragraph("Atomic result.json, transcript.txt, and status.json persistence with path sanitization.", body_style)
        ]
    ]

    tech_table = Table(tech_data, colWidths=[75, 180, 257])
    tech_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), c_secondary),
        ('GRID', (0,0), (-1,-1), 0.5, c_card_border),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('TOPPADDING', (0,0), (-1,-1), 3.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3.5),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, c_light_bg]),
    ]))
    story.append(tech_table)
    story.append(Spacer(1, 4))

    story.append(Paragraph("10. Real-World Audit: Verification Case Study", h1_style))
    story.append(Paragraph(
        "Stress-tested against real student submissions from the BMSCE Data Science roster "
        "(Candidate: <code>Student_17</code>, 4-page answer booklet with non-linear answers):",
        body_style
    ))

    case_data = [
        [Paragraph("<b>Question</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
         Paragraph("<b>Handwritten Student Response</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
         Paragraph("<b>Teacher vs RevalAI</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white)),
         Paragraph("<b>Discrepancy Audit Verdict</b>", ParagraphStyle('TH', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white))],
        [
            Paragraph("<b>Q15 (MCQ)</b>", body_style),
            Paragraph("Student selected Option [A]. Ground truth answer key was Option [B].", body_style),
            Paragraph("Teacher: 1.0 M<br/>RevalAI: 0.0 M", body_style),
            Paragraph("<b>⚠ Discrepancy Flag:</b> Teacher gave 1.0 M for incorrect option. RevalAI corrected to 0.0 M.", body_style)
        ],
        [
            Paragraph("<b>Q26 (Theory)</b>", body_style),
            Paragraph("Structured data: CSV file.<br/>Unstructured data: JSON file.", body_style),
            Paragraph("Teacher: 2.0 M<br/>RevalAI: 1.0 M", body_style),
            Paragraph("<b>⚠ Partial Credit Flag:</b> Core definition present but missing SQL comparison.", body_style)
        ],
        [
            Paragraph("<b>Q27 (Theory)</b>", body_style),
            Paragraph("Outliers: calculated by standard deviation (3 times SD from mean).", body_style),
            Paragraph("Teacher: 2.0 M<br/>RevalAI: 1.0 M", body_style),
            Paragraph("<b>Cleanly Disentangled:</b> Outlier answer isolated from Q28; 1.0 M awarded for SD concept.", body_style)
        ],
        [
            Paragraph("<b>Q28 (Theory)</b>", body_style),
            Paragraph("Data pre-processing: cleaning data, handling missing values, transforming data, splitting data.", body_style),
            Paragraph("Teacher: 2.0 M<br/>RevalAI: 2.0 M", body_style),
            Paragraph("<b>✓ Aligned (Full Marks):</b> Cleanly separated from Q27; satisfied all 2 rubric criteria.", body_style)
        ],
        [
            Paragraph("<b>Q34 (Theory)</b>", body_style),
            Paragraph("<i>Unattempted by candidate.</i>", body_style),
            Paragraph("Teacher: 1.0 M<br/>RevalAI: 0.0 M", body_style),
            Paragraph("<b>⚠ Ghost Mark Flag:</b> Teacher awarded 1.0 M on blank response. RevalAI awarded 0.0 M.", body_style)
        ],
    ]

    case_table = Table(case_data, colWidths=[58, 180, 94, 180])
    case_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), c_primary),
        ('GRID', (0,0), (-1,-1), 0.5, c_card_border),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('TOPPADDING', (0,0), (-1,-1), 3.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3.5),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, c_light_bg]),
    ]))
    story.append(case_table)
    story.append(PageBreak())

    # =========================================================================
    # PAGE 5: SLIDES 1 TO 3
    # =========================================================================
    story.append(Paragraph("11. Master PPT Presentation Guide (Slides 1 to 3)", h1_style))
    story.append(Paragraph(
        "Copy these slides directly into PowerPoint (includes slide title, bullet points, visual suggestions, and speaking notes):",
        body_style
    ))
    story.append(Spacer(1, 3))

    slides_p1 = [
        (
            "Slide 1: Title & Introduction",
            "• Project Title: RevalAI — Automated University Answer Script Re-Evaluation System<br/>"
            "• Subtitle: AI-Assisted Grading with Vision-Language Models & Discrepancy Auditing<br/>"
            "• Target Course: Data Science & Analysis Examination<br/>"
            "• Department of Computer Science & Engineering, B.M.S. College of Engineering<br/>"
            "• Presenters: [Team Member Names & USNs] · Faculty Guide: [Professor Name]",
            "Logo of BMSCE, RevalAI App Icon, Clean Dark Glassmorphism Tech Background.",
            "Introduce team. State that university re-evaluation takes months and costs crores, and RevalAI makes it instant, objective, and unbiased."
        ),
        (
            "Slide 2: Problem Statement & Motivation",
            "• Long Turnaround Times: 2–4 months for university revaluation results to be declared.<br/>"
            "• High Student Costs: ₹500–₹1,500 per paper charged for revaluation requests.<br/>"
            "• Examiner Fatigue & Subjectivity: Grading hundreds of papers leads to cognitive drift.<br/>"
            "• Totaling & MCQ Errors: Evaluators miss answers written out of order or miscount marks.<br/>"
            "• Failure of Traditional OCR: Legacy OCR cannot parse cursive or filters out faint text.",
            "Split visual: Frustrated student waiting for results vs Stacks of physical exam papers.",
            "Emphasize that revaluation is often a student's last chance to qualify for placements or clear backlogs without delays."
        ),
        (
            "Slide 3: Proposed Solution — RevalAI",
            "• Automated, instant re-evaluation pipeline executing in under 60 seconds.<br/>"
            "• Multimodal Vision-Language Scribe (VLM) for verbatim handwriting extraction.<br/>"
            "• Strict separation of student blue/black handwriting from teacher red ink.<br/>"
            "• Any-order question recognition across multi-page PDF booklets and mobile scans.<br/>"
            "• Deterministic grading for MCQs & atomic rubric predicates for descriptive theory.<br/>"
            "• Teacher-in-the-Loop transparency: Examiner retains final override authority.",
            "High-level diagram: Upload Script -> VLM Scribe -> Cascaded Rubric -> Verified Dashboard.",
            "Highlight that RevalAI does NOT replace teachers; it acts as an intelligent, fatigue-free co-examiner."
        )
    ]

    for s_title, s_bullets, s_visuals, s_notes in slides_p1:
        slide_card = [
            [
                Paragraph(f"<b>{s_title}</b>", slide_title_style),
                Paragraph(f"<b>Visual / Graphic:</b> {s_visuals}", ParagraphStyle('Vis', parent=slide_body_style, fontName='Helvetica-Oblique', textColor=c_muted))
            ],
            [
                Paragraph(s_bullets, slide_body_style),
                Paragraph(f"<b>Speaking Notes for Presenter:</b><br/>{s_notes}", ParagraphStyle('Notes', parent=slide_body_style, textColor=colors.HexColor("#334155")))
            ]
        ]
        t = Table(slide_card, colWidths=[270, 242])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#EEF2FF")),
            ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#C7D2FE")),
            ('LINEBELOW', (0,0), (-1,0), 0.5, colors.HexColor("#C7D2FE")),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4),
            ('LEFTPADDING', (0,0), (-1,-1), 6),
            ('RIGHTPADDING', (0,0), (-1,-1), 6),
            ('VALIGN', (0,0), (-1,-1), 'TOP'),
            ('BACKGROUND', (0,1), (-1,1), colors.white),
        ]))
        story.append(t)
        story.append(Spacer(1, 5))

    story.append(PageBreak())

    # =========================================================================
    # PAGE 6: SLIDES 4 TO 6
    # =========================================================================
    story.append(Paragraph("11. Master PPT Presentation Guide (Slides 4 to 6)", h1_style))

    slides_p2 = [
        (
            "Slide 4: System Architecture (The 5 Tiers)",
            "• Tier 1: Ingestion & Rendering (PyPDFium2 ~200 DPI rasterization).<br/>"
            "• Tier 2: Any-Order Segmentation (Regex headers + Semantic topic locator).<br/>"
            "• Tier 3: Dual-Strategy Grading (Deterministic MCQ Keys + Atomic Rubric Matcher).<br/>"
            "• Tier 4: Adaptive Discrepancy Matrix (0.5M MCQ and 1.0M Theory thresholds).<br/>"
            "• Tier 5: Glassmorphic Examiner Dashboard (Interactive lightbox, review flags).",
            "Block architecture flowchart with 5 distinct colored tiers and arrows connecting them.",
            "Walk through the pipeline step-by-step from raw PDF booklet to final certified score."
        ),
        (
            "Slide 5: Core AI Innovation — Any-Order Scribing & Disentanglement",
            "• Non-Linear Writing: Students answer questions out of order (Q21–35 first, Q1–20 last).<br/>"
            "• Semantic Matching: RevalAI matches answers by Academic Topic & Benchmark, NOT line numbers.<br/>"
            "• Clean Separation: Isolates Q26 (Structured Data), Q27 (Outliers), and Q28 (Pre-processing).<br/>"
            "• Red-Ink Suppression: Ignores teacher checkmarks (✓) and cross-outs (✗) to read true student text.<br/>"
            "• Blank Response Guarantee: Empty questions get exact 0 marks with zero hallucination.",
            "Before/After snippet showing merged questions vs RevalAI's cleanly separated outputs.",
            "Explain how standard OCR merged Outliers into Question 28, and how RevalAI's semantic locator fixed it."
        ),
        (
            "Slide 6: Current Implementation — Data Science",
            "• Total Evaluation Scope: 35 Questions (50 Marks) covering core Data Science syllabus.<br/>"
            "• Section A: 20 Multiple Choice Questions (1M each) evaluated via deterministic key matching.<br/>"
            "• Section B: 15 Descriptive Questions (2M each) evaluated via atomic Boolean rubrics.<br/>"
            "• Statistical Rubrics: Verifies key formulas (e.g. 3-sigma rule for outliers, dataset splitting).<br/>"
            "• Partial Credit Scoring: Awards 1.0M for core concept and 1.0M for completeness/examples.",
            "Table or graphic breaking down Section A (MCQs) vs Section B (Descriptive Rubrics).",
            "Emphasize how focusing on the Data Science syllabus allows high-precision evaluation across both objective and descriptive formats."
        )
    ]

    for s_title, s_bullets, s_visuals, s_notes in slides_p2:
        slide_card = [
            [
                Paragraph(f"<b>{s_title}</b>", slide_title_style),
                Paragraph(f"<b>Visual / Graphic:</b> {s_visuals}", ParagraphStyle('Vis', parent=slide_body_style, fontName='Helvetica-Oblique', textColor=c_muted))
            ],
            [
                Paragraph(s_bullets, slide_body_style),
                Paragraph(f"<b>Speaking Notes for Presenter:</b><br/>{s_notes}", ParagraphStyle('Notes', parent=slide_body_style, textColor=colors.HexColor("#334155")))
            ]
        ]
        t = Table(slide_card, colWidths=[270, 242])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#EEF2FF")),
            ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#C7D2FE")),
            ('LINEBELOW', (0,0), (-1,0), 0.5, colors.HexColor("#C7D2FE")),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4),
            ('LEFTPADDING', (0,0), (-1,-1), 6),
            ('RIGHTPADDING', (0,0), (-1,-1), 6),
            ('VALIGN', (0,0), (-1,-1), 'TOP'),
            ('BACKGROUND', (0,1), (-1,1), colors.white),
        ]))
        story.append(t)
        story.append(Spacer(1, 5))

    story.append(PageBreak())

    # =========================================================================
    # PAGE 7: SLIDES 7 TO 10 & CONCLUSION
    # =========================================================================
    story.append(Paragraph("11. Master PPT Presentation Guide (Slides 7 to 10)", h1_style))

    slides_p3 = [
        (
            "Slide 7: Adaptive Discrepancy Engine & Teacher-in-the-Loop",
            "• Dynamic Thresholds: 0.5M for MCQs, 1.0M for Short Answers.<br/>"
            "• Why Dynamic? A 1.0 mark gap on an MCQ is a 100% error and MUST be flagged!<br/>"
            "• Review Badges: Clear visual alerts (⚠ Discrepancy Flag vs ⚠ OCR Review vs ✓ Aligned).<br/>"
            "• Teacher Autonomy: One-click 'Accept Verified' or instant manual mark override (+/- steppers).<br/>"
            "• Audit Certificate: Export official revaluation report with university header & signature line.",
            "Screenshot of the Discrepancy Badge, Metric Cards, and Teacher Override Controls.",
            "Explain how the dynamic threshold caught Student 15 receiving 1.0 mark for a wrong MCQ option."
        ),
        (
            "Slide 8: Modern Dashboard & UI Features",
            "• Glassmorphic Dark Mode: High-contrast, fatigue-free interface designed with Tailwind CSS.<br/>"
            "• Interactive Filter Tabs: View All (35), Review Flags, MCQs (1–20), or Descriptive (21–35).<br/>"
            "• Fast-Jump Pill Bar: 35 clickable chips with pulsing amber indicator dots.<br/>"
            "• Fullscreen Script Inspector: Built-in Lightbox with Zoom In (+), Zoom Out (-), and Pan controls.<br/>"
            "• Batch Actions: 'Accept All Verified' button processes all non-discrepant marks in parallel.<br/>"
            "• Non-Blocking Toasts: Replaced jarring browser alerts with sleek micro-notifications.",
            "Full screenshot collage of the Dashboard: Metrics, Script Inspector, and Question Cards.",
            "Highlight the user experience: examiners can inspect faint pencil handwriting with the zoom lightbox."
        ),
        (
            "Slide 9: Real-World Case Study (Student_17 Audit)",
            "• Candidate Audit: Tested on real 4-page handwritten submission (Candidate: Student_17).<br/>"
            "• Q15 MCQ Discrepancy: Caught teacher award on wrong option; corrected from 1.0M to 0.0M.<br/>"
            "• Q26–Q28 Clean Separation: Isolated adjacent answers on Outliers and Data Pre-processing.<br/>"
            "• Q34 Blank Protection: Detected unattempted question; flagged teacher's 1.0 ghost mark.<br/>"
            "• Audit Speed: Reduced paper evaluation time from 15 minutes manual to under 45 seconds.",
            "Before/After mark comparison card and discrepancy audit verdict table.",
            "Demonstrate the real-world accuracy of the system on an actual examination paper."
        ),
        (
            "Slide 10: Future Scope & Conclusion",
            "• Support for Programming Languages (Upcoming): Abstract Syntax Tree (AST) compiler validation for C (pycparser), Java OOP, and Python scripts.<br/>"
            "• University Portal Integration: Direct sync with university examination portals & DigiLocker.<br/>"
            "• On-Device Deployment: Quantized local vision models for offline rural exam centers.<br/>"
            "• Conclusion: RevalAI delivers transparency, speed, and fairness to university re-evaluation.",
            "Roadmap timeline: Current (Data Science VLM) -> Future (AST Coding Engines + University SIS).",
            "Conclude the presentation, thank the evaluators and faculty, and open the floor for questions."
        )
    ]

    for s_title, s_bullets, s_visuals, s_notes in slides_p3:
        slide_card = [
            [
                Paragraph(f"<b>{s_title}</b>", slide_title_style),
                Paragraph(f"<b>Visual / Graphic:</b> {s_visuals}", ParagraphStyle('Vis', parent=slide_body_style, fontName='Helvetica-Oblique', textColor=c_muted))
            ],
            [
                Paragraph(s_bullets, slide_body_style),
                Paragraph(f"<b>Speaking Notes for Presenter:</b><br/>{s_notes}", ParagraphStyle('Notes', parent=slide_body_style, textColor=colors.HexColor("#334155")))
            ]
        ]
        t = Table(slide_card, colWidths=[270, 242])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#EEF2FF")),
            ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#C7D2FE")),
            ('LINEBELOW', (0,0), (-1,0), 0.5, colors.HexColor("#C7D2FE")),
            ('TOPPADDING', (0,0), (-1,-1), 2.5),
            ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
            ('LEFTPADDING', (0,0), (-1,-1), 5),
            ('RIGHTPADDING', (0,0), (-1,-1), 5),
            ('VALIGN', (0,0), (-1,-1), 'TOP'),
            ('BACKGROUND', (0,1), (-1,1), colors.white),
        ]))
        story.append(t)
        story.append(Spacer(1, 3))

    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"[PDF Generator] Successfully generated balanced {filename}!")

if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else "RevalAI_Project_Presentation_Guide.pdf"
    build_pdf(out_file)
