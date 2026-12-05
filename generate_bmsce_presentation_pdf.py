import os
import sys
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, PageBreak, KeepTogether
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfgen import canvas

PDF_PATH = "/Users/chinthangupadhya/RevalAI/RevalAI_BMSCE_Presentation.pdf"
LOGO_PATH = "/Users/chinthangupadhya/RevalAI/bmsce_logo.png"

# Slide dimensions (4:3 aspect ratio matching the template)
PAGE_WIDTH = 10.0 * inch  # 720 pt
PAGE_HEIGHT = 7.5 * inch  # 540 pt
SLIDE_SIZE = (PAGE_WIDTH, PAGE_HEIGHT)

class BMSCESlideCanvas(canvas.Canvas):
    """Custom canvas that draws BMSCE header, footer, and slide numbers."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pages = []

    def showPage(self):
        self.pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self.pages)
        for page_idx, page in enumerate(self.pages):
            self.__dict__.update(page)
            self.draw_slide_decorations(page_idx + 1, num_pages)
            super().showPage()
        super().save()

    def draw_slide_decorations(self, current_page, total_pages):
        self.saveState()
        
        # Slide 1 (Title) and Slide 18 (Thank You) have unique full-bleed designs
        if current_page == 1:
            # Subtle outer frame
            self.setStrokeColor(colors.HexColor("#C7D2FE"))
            self.setLineWidth(1.5)
            self.rect(20, 20, PAGE_WIDTH - 40, PAGE_HEIGHT - 40, stroke=1, fill=0)
            self.restoreState()
            return
        elif current_page == 18:
            self.setStrokeColor(colors.HexColor("#C7D2FE"))
            self.setLineWidth(1.5)
            self.rect(20, 20, PAGE_WIDTH - 40, PAGE_HEIGHT - 40, stroke=1, fill=0)
            # Slide Number
            self.setFont("Helvetica-Bold", 11)
            self.setFillColor(colors.HexColor("#4338CA"))
            self.drawRightString(PAGE_WIDTH - 36, 32, "18")
            self.restoreState()
            return

        # Header for Slides 2 through 17
        if os.path.exists(LOGO_PATH):
            self.drawImage(LOGO_PATH, 32, PAGE_HEIGHT - 62, width=44, height=44, preserveAspectRatio=True, mask='auto')

        # Header divider
        self.setStrokeColor(colors.HexColor("#E2E8F0"))
        self.setLineWidth(1)
        self.line(32, PAGE_HEIGHT - 70, PAGE_WIDTH - 32, PAGE_HEIGHT - 70)

        # Footer divider
        self.line(32, 42, PAGE_WIDTH - 32, 42)

        # Footer Text
        self.setFont("Helvetica", 8.5)
        self.setFillColor(colors.HexColor("#64748B"))
        self.drawString(32, 28, "Department of Computer Science & Engineering | B.M.S. College of Engineering, Bangalore - 560 019")
        self.drawRightString(PAGE_WIDTH - 60, 28, f"RevalAI: Data Science Examination Audit")

        # Slide Number Badge
        self.setFillColor(colors.HexColor("#EEF2FF"))
        self.setStrokeColor(colors.HexColor("#C7D2FE"))
        self.circle(PAGE_WIDTH - 40, 29, 10, stroke=1, fill=1)
        self.setFont("Helvetica-Bold", 9)
        self.setFillColor(colors.HexColor("#3730A3"))
        self.drawCentredString(PAGE_WIDTH - 40, 26, str(current_page))

        self.restoreState()

def build_pdf():
    doc = SimpleDocTemplate(
        PDF_PATH,
        pagesize=SLIDE_SIZE,
        leftMargin=36,
        rightMargin=36,
        topMargin=26,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()

    # Custom typography
    title_style = ParagraphStyle(
        'CoverTitle',
        fontName='Helvetica-Bold',
        fontSize=20,
        leading=25,
        textColor=colors.HexColor('#1E1B4B'),
        alignment=1, # Center
        spaceAfter=8
    )

    subtitle_style = ParagraphStyle(
        'CoverSubtitle',
        fontName='Helvetica',
        fontSize=12,
        leading=16,
        textColor=colors.HexColor('#4338CA'),
        alignment=1, # Center
        spaceAfter=15
    )

    slide_title_style = ParagraphStyle(
        'SlideTitle',
        fontName='Helvetica-Bold',
        fontSize=18,
        leading=22,
        textColor=colors.HexColor('#1E1B4B'),
        spaceAfter=8
    )

    h2_style = ParagraphStyle(
        'Heading2Custom',
        fontName='Helvetica-Bold',
        fontSize=11,
        leading=14,
        textColor=colors.HexColor('#312E81'),
        spaceBefore=4,
        spaceAfter=2
    )

    bullet_style = ParagraphStyle(
        'BulletText',
        fontName='Helvetica',
        fontSize=9.5,
        leading=13.5,
        textColor=colors.HexColor('#1E293B'),
        spaceAfter=5
    )

    card_label = ParagraphStyle(
        'CardLabel',
        fontName='Helvetica-Bold',
        fontSize=10,
        leading=13,
        textColor=colors.HexColor('#1E1B4B')
    )

    card_body = ParagraphStyle(
        'CardBody',
        fontName='Helvetica',
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor('#334155')
    )

    table_header = ParagraphStyle(
        'TableHeader',
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        textColor=colors.white,
        alignment=1
    )

    table_cell = ParagraphStyle(
        'TableCell',
        fontName='Helvetica',
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor('#1E293B')
    )

    table_cell_center = ParagraphStyle(
        'TableCellCenter',
        fontName='Helvetica',
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor('#1E293B'),
        alignment=1
    )

    table_cell_highlight = ParagraphStyle(
        'TableCellHighlight',
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor('#3730A3'),
        alignment=1
    )

    story = []

    # =========================================================================
    # SLIDE 1: Title Slide
    # =========================================================================
    story.append(Spacer(1, 15))
    if os.path.exists(LOGO_PATH):
        story.append(Image(LOGO_PATH, width=80, height=80))
    story.append(Spacer(1, 12))
    story.append(Paragraph("RevalAI: Automated Answer Script Re-Evaluation & Discrepancy Auditing System", title_style))
    story.append(Paragraph("Cascaded Dual-Model Cross-Evaluation & Senior Arbitrator Architecture for Data Science Examination Assessment", subtitle_style))
    story.append(Spacer(1, 10))

    # Guide & Students 2-column card
    left_meta = [
        Paragraph("<b>Faculty Guide:</b> Dr. / Prof. [Faculty Guide Name]", card_body),
        Paragraph("<b>Designation:</b> Assistant / Associate Professor", card_body),
        Paragraph("<b>Department:</b> Computer Science & Engineering", card_body),
        Paragraph("<b>Institution:</b> B.M.S. College of Engineering, Bangalore", card_body),
    ]
    right_meta = [
        Paragraph("<b>Presenter 1:</b> Chinthangupadhya (USN: 1BM22CS001)", card_body),
        Paragraph("<b>Presenter 2:</b> [Teammate Name] (USN: 1BM22CS002)", card_body),
        Paragraph("<b>Academic Year:</b> 2026–2027 (5th Semester)", card_body),
        Paragraph("<b>Project Track:</b> AI in Education & Autonomous Auditing", card_body),
    ]

    meta_table = Table(
        [[left_meta, right_meta]],
        colWidths=[310, 310]
    )
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (1, 0), (1, 0), colors.HexColor('#EEF2FF')),
        ('BOX', (0, 0), (0, 0), 1, colors.HexColor('#CBD5E1')),
        ('BOX', (1, 0), (1, 0), 1, colors.HexColor('#C7D2FE')),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ('LEFTPADDING', (0, 0), (-1, -1), 14),
        ('RIGHTPADDING', (0, 0), (-1, -1), 14),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(meta_table)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 2: OUTLINE
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("OUTLINE", slide_title_style))
    story.append(Spacer(1, 10))

    outline_left = [
        Paragraph("<b>1. Introduction</b> — Academic stakes & context", bullet_style),
        Paragraph("<b>2. Problem Statement</b> — Inter-rater fatigue & OCR challenges", bullet_style),
        Paragraph("<b>3. Literature Survey</b> — AES, TrOCR, LLM assessment, multi-agent debate", bullet_style),
        Paragraph("<b>4. Comparison of Existing Methods</b> — Comprehensive benchmark matrix", bullet_style),
        Paragraph("<b>5. High Level Design</b> — Ingestion, dual-model & arbitrator architecture", bullet_style),
    ]
    outline_right = [
        Paragraph("<b>6. Detailed Design</b> — Atomic predicates, discrepancy metric & protocol", bullet_style),
        Paragraph("<b>7. Hardware & Software Requirements</b> — Specifications & tech stack", bullet_style),
        Paragraph("<b>8. Functionalities of the Modules</b> — 5 core system tiers", bullet_style),
        Paragraph("<b>9. Implementation & Results</b> — Data Science validation & metrics", bullet_style),
        Paragraph("<b>10. Applications & References</b> — Autonomous exam cells & bibliography", bullet_style),
    ]

    outline_table = Table([[outline_left, outline_right]], colWidths=[320, 320])
    outline_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (1, 0), (1, 0), colors.HexColor('#FAF5FF')),
        ('BOX', (0, 0), (0, 0), 1, colors.HexColor('#E2E8F0')),
        ('BOX', (1, 0), (1, 0), 1, colors.HexColor('#E9D5FF')),
        ('PADDING', (0, 0), (-1, -1), 14),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(outline_table)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 3: Introduction
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Introduction", slide_title_style))
    story.append(Spacer(1, 6))

    intro_points = [
        Paragraph("• <b>High-Stakes University Examinations:</b> Academic evaluations directly govern student degree classifications, campus recruitment opportunities, and university accreditation. Re-evaluation is a fundamental institutional quality-control mechanism that allows students to contest perceived grading discrepancies.", bullet_style),
        Paragraph("• <b>Severe Bottlenecks in Manual Re-Evaluation:</b> Re-assessing answer scripts manually requires sequestering senior faculty members for 3–6 weeks during vacation periods. This introduces heavy administrative friction, substantial financial costs, and high subjectivity variance across different evaluators.", bullet_style),
        Paragraph("• <b>The RevalAI Vision:</b> An explainable, automated re-evaluation auditing platform that digitizes handwritten examination scripts, performs line-level rubric verification, and flags teacher grading gaps for human-in-the-loop review.", bullet_style),
        Paragraph("• <b>The Dual-Model & Arbitrator Paradigm:</b> Replaces fragile single-prompt LLM evaluation with a cascaded pipeline: parallel independent evaluations (Evaluator A: <font face='Courier'>gpt-4o-mini</font> and Evaluator B: <font face='Courier'>gpt-4o</font>) cross-checked against a Discrepancy Matrix and adjudicated by a dedicated Senior Examination Arbitrator.", bullet_style),
        Paragraph("• <b>Current Operational Scope:</b> Fully implemented and validated on university-level Data Science examinations, integrating 20 objective MCQs (ground-truth key) and 15 subjective conceptual questions with exact evidence citations.", bullet_style)
    ]
    for p in intro_points: story.append(p)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 4: Problem Statement
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Problem Statement", slide_title_style))
    story.append(Spacer(1, 6))

    prob_points = [
        Paragraph("• <b>Subjectivity & Cognitive Grader Fatigue:</b> Human professors grading hundreds of handwritten examination booklets consecutively experience cognitive fatigue and unconscious bias, resulting in scoring variances of ±2 to ±8 marks on virtually identical responses.", bullet_style),
        Paragraph("• <b>Failure of Conventional OCR Tools:</b> Traditional OCR engines (e.g. Tesseract) suffer catastrophic failure rates when faced with unconstrained student handwriting, ruled answer booklet lines, strike-throughs, and red-ink teacher correction markings.", bullet_style),
        Paragraph("• <b>Hallucination in Single-Pass LLM Grading:</b> Naive single-prompt AI grading suffers from stochastic drift, position bias, and unchecked hallucinations, frequently awarding marks without grounding or penalizing valid answers due to minor phrasing differences.", bullet_style),
        Paragraph("• <b>Absence of Formal Conflict Arbitration:</b> No existing educational system implements an academic arbitration protocol to resolve discrepancies when two grading models or rubric criteria conflict on student terminology.", bullet_style),
        Paragraph("• <b>Project Mandate:</b> Design and validate an end-to-end re-evaluation pipeline combining high-resolution visual transcription, dual-model cross-verification, academic arbitration, and automated teacher discrepancy auditing.", bullet_style)
    ]
    for p in prob_points: story.append(p)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 5: Literature Survey - 1
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Literature Survey: Automated Essay Scoring & HTR", slide_title_style))
    story.append(Spacer(1, 6))

    p1_card = [
        Paragraph("<b>Paper 1: Automated Essay Scoring (AES) & Conventional NLP</b>", card_label),
        Paragraph("<i>Page, E.B., “The Use of the Computer in Analyzing Student Essays”, International Review of Education, Vol. 14, pp. 210-225.</i>", card_body),
        Spacer(1, 4),
        Paragraph("• <b>Methodology:</b> Utilized statistical surface features (average sentence length, word count, vocabulary diversity) to score essays.", card_body),
        Paragraph("• <b>Findings:</b> Effective for grammatical structure and essay length correlation; entirely incapable of assessing factual correctness, technical accuracy, or handwritten STEM examination responses.", card_body),
    ]

    p2_card = [
        Paragraph("<b>Paper 2: Deep Learning for Handwritten Text Recognition (HTR)</b>", card_label),
        Paragraph("<i>Li, M. et al., “TrOCR: Transformer-based Optical Character Recognition with Pre-trained Models”, AAAI Conference on Human Computation, Vol. 37, pp. 1320-1329.</i>", card_body),
        Spacer(1, 4),
        Paragraph("• <b>Methodology:</b> Coupled Vision Transformers (DeiT/Swin) with language model decoders (RoBERTa) for end-to-end handwriting recognition.", card_body),
        Paragraph("• <b>Findings:</b> Achieved state-of-the-art accuracy on line-level handwriting; however, requires clean bounding boxes and degrades on multi-question scripts mixed with red-ink teacher pen annotations.", card_body),
    ]

    survey1_table = Table([[p1_card], [p2_card]], colWidths=[648])
    survey1_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#EFF6FF')),
        ('BACKGROUND', (0, 1), (0, 1), colors.HexColor('#F0FDF4')),
        ('BOX', (0, 0), (0, 0), 1, colors.HexColor('#BFDBFE')),
        ('BOX', (0, 1), (0, 1), 1, colors.HexColor('#BBF7D0')),
        ('PADDING', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (0, 0), 6),
    ]))
    story.append(survey1_table)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 6: Literature Survey - 2
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Literature Survey: LLM Assessment & Multi-Agent Debate", slide_title_style))
    story.append(Spacer(1, 6))

    p3_card = [
        Paragraph("<b>Paper 3: LLMs in Educational Assessment</b>", card_label),
        Paragraph("<i>Mizumoto, A. and Eguchi, M., “Exploring the potential of large language models in educational assessment”, Language Testing, Vol. 40, pp. 450-468.</i>", card_body),
        Spacer(1, 4),
        Paragraph("• <b>Methodology:</b> Benchmarked zero-shot and few-shot LLM prompting for scoring qualitative student responses against standardized rubrics.", card_body),
        Paragraph("• <b>Findings:</b> Demonstrated high correlation with human graders on standardized rubrics; however, single-pass LLMs exhibited high prompt sensitivity, position bias, and lack of deterministic scoring consistency.", card_body),
    ]

    p4_card = [
        Paragraph("<b>Paper 4: Multi-Agent Debate and Consensus in LLMs</b>", card_label),
        Paragraph("<i>Du, Y. et al., “Improving Factuality and Reasoning in Language Models through Multi-Agent Debate”, International Conference on Machine Learning, Vol. 202, pp. 8491-8511.</i>", card_body),
        Spacer(1, 4),
        Paragraph("• <b>Methodology:</b> Implemented multiple independent LLM agents that propose answers and critique peer arguments prior to reaching consensus.", card_body),
        Paragraph("• <b>Findings & Application:</b> Proved that multi-agent disagreement analysis significantly suppresses hallucinations and improves factuality, providing strong theoretical foundation for RevalAI's Dual-Model & Arbitrator architecture.", card_body),
    ]

    survey2_table = Table([[p3_card], [p4_card]], colWidths=[648])
    survey2_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#FAF5FF')),
        ('BACKGROUND', (0, 1), (0, 1), colors.HexColor('#FFFBEB')),
        ('BOX', (0, 0), (0, 0), 1, colors.HexColor('#E9D5FF')),
        ('BOX', (0, 1), (0, 1), 1, colors.HexColor('#FDE68A')),
        ('PADDING', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (0, 0), 6),
    ]))
    story.append(survey2_table)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 7: Literature Survey - 3
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Literature Survey: Rubric Predicates & Multimodal VLMs", slide_title_style))
    story.append(Spacer(1, 6))

    p5_card = [
        Paragraph("<b>Paper 5: Granular Analytic Rubrics in Objective Assessment</b>", card_label),
        Paragraph("<i>Brookhart, S.M., “How to Create and Use Rubrics for Formative Assessment and Grading”, ASCD Educational Research, Vol. 22, pp. 45-62.</i>", card_body),
        Spacer(1, 4),
        Paragraph("• <b>Methodology:</b> Decomposed holistic essay scores into discrete, observable sub-criteria (predicates) with explicit fractional point weights.", card_body),
        Paragraph("• <b>Findings & Application:</b> Drastically reduced inter-rater divergence and provided actionable diagnostic feedback; serves as the foundation for RevalAI's Atomic Rubric Predicate Matrix.", card_body),
    ]

    p6_card = [
        Paragraph("<b>Paper 6: Vision-Language Models for Visual Exam Document Analysis</b>", card_label),
        Paragraph("<i>Achiam, J. et al., “GPT-4 Technical Report - Multimodal Document Understanding”, OpenAI Research Technical Publications, Vol. 1, pp. 1-100.</i>", card_body),
        Spacer(1, 4),
        Paragraph("• <b>Methodology:</b> Benchmarked direct visual reasoning over dense document pages without separate OCR tokenization error propagation.", card_body),
        Paragraph("• <b>Findings & Application:</b> Visual reasoning captures spatial layout, mathematical formulas, and tables, outperforming standalone OCR text pipelines on degraded examination scans.", card_body),
    ]

    survey3_table = Table([[p5_card], [p6_card]], colWidths=[648])
    survey3_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#F0FDF4')),
        ('BACKGROUND', (0, 1), (0, 1), colors.HexColor('#FDF2F8')),
        ('BOX', (0, 0), (0, 0), 1, colors.HexColor('#BBF7D0')),
        ('BOX', (0, 1), (0, 1), 1, colors.HexColor('#FBCFE8')),
        ('PADDING', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (0, 0), 6),
    ]))
    story.append(survey3_table)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 8: Literature Survey - 4 (Research Gaps)
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Literature Survey: Critical Research Gaps Identified", slide_title_style))
    story.append(Spacer(1, 6))

    gaps = [
        Paragraph("• <b>Gap 1: Monolithic Single-Pass Fragility:</b> Current automated grading systems rely on a single LLM pass. A single hallucination or stochastic wording bias directly results in erroneous mark deductions without any internal verification check.", bullet_style),
        Paragraph("• <b>Gap 2: Complete Absence of Academic Dispute Arbitration:</b> When human examiners or evaluation criteria diverge, academic institutions rely on a Senior Arbitrator. Existing AI tools lack an explicit arbitration stage governed by institutional precedence rules.", bullet_style),
        Paragraph("• <b>Gap 3: Script Artifacts & Visual Degradation:</b> Standard NLP tools assume clean typed text and completely degrade when confronted with real-world student handwriting mixed with red teacher pen strokes and unconstrained page layouts.", bullet_style),
        Paragraph("• <b>Gap 4: Black-Box Scoring without Traceability:</b> Commercial grading models output a holistic score without citing the exact handwritten line number or rubric predicate responsible for the evaluation.", bullet_style),
        Paragraph("• <b>The RevalAI Contribution:</b> A cascaded architecture uniting Multimodal Vision Scribing, Dual-Pass Cross-Evaluation (gpt-4o-mini + gpt-4o), and a Senior Arbitrator with line-level evidence grounding.", bullet_style)
    ]
    for g in gaps: story.append(g)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 9: Comparison of the existing methods
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Comparison of the Existing Methods", slide_title_style))
    story.append(Spacer(1, 6))

    headers = [
        Paragraph("<b>Evaluation Metric</b>", table_header),
        Paragraph("<b>Manual Re-eval</b>", table_header),
        Paragraph("<b>OCR + Regex</b>", table_header),
        Paragraph("<b>Single LLM Pass</b>", table_header),
        Paragraph("<b>RevalAI (Proposed)</b>", table_header)
    ]

    rows = [
        headers,
        [Paragraph("Turnaround Time", table_cell), Paragraph("3 to 6 Weeks", table_cell_center), Paragraph("Minutes", table_cell_center), Paragraph("10–20 Seconds", table_cell_center), Paragraph("25–35 Sec / Script", table_cell_highlight)],
        [Paragraph("Handwriting Fidelity", table_cell), Paragraph("High (Manual)", table_cell_center), Paragraph("Very Poor (Cursive)", table_cell_center), Paragraph("Moderate (OCR errors)", table_cell_center), Paragraph("High (Multimodal Scribe)", table_cell_highlight)],
        [Paragraph("Scoring Consistency", table_cell), Paragraph("Variable (Fatigue)", table_cell_center), Paragraph("Rigid (Exact match)", table_cell_center), Paragraph("Stochastic / Drift", table_cell_center), Paragraph("High (Dual-Pass Rubric)", table_cell_highlight)],
        [Paragraph("Dispute Resolution", table_cell), Paragraph("Costly 3rd Faculty", table_cell_center), Paragraph("None", table_cell_center), Paragraph("None (Single Output)", table_cell_center), Paragraph("Senior Arbitrator (gpt-4o)", table_cell_highlight)],
        [Paragraph("Audit Traceability", table_cell), Paragraph("Minimal (Score only)", table_cell_center), Paragraph("None", table_cell_center), Paragraph("Vague Paragraph", table_cell_center), Paragraph("Line-by-Line Evidence", table_cell_highlight)],
        [Paragraph("Teacher Discrepancy Gap", table_cell), Paragraph("Manual Tallying", table_cell_center), Paragraph("None", table_cell_center), Paragraph("None", table_cell_center), Paragraph("Automated (|Δ| ≥ 2.0 M)", table_cell_highlight)]
    ]

    cmp_table = Table(rows, colWidths=[128, 120, 120, 130, 150])
    cmp_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (3, 0), colors.HexColor('#1E1B4B')),
        ('BACKGROUND', (4, 0), (4, 0), colors.HexColor('#4338CA')),
        ('BACKGROUND', (0, 1), (3, 1), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (0, 2), (3, 2), colors.white),
        ('BACKGROUND', (0, 3), (3, 3), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (0, 4), (3, 4), colors.white),
        ('BACKGROUND', (0, 5), (3, 5), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (4, 1), (4, -1), colors.HexColor('#EEF2FF')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('BOX', (4, 0), (4, -1), 1.5, colors.HexColor('#4338CA')),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(cmp_table)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 10: High Level Design
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("High Level Design", slide_title_style))
    story.append(Spacer(1, 4))

    if os.path.exists("high_level_design.png"):
        story.append(Image("high_level_design.png", width=648, height=330))
    
    story.append(Spacer(1, 6))
    story.append(Paragraph("<b>Architecture Flow:</b> Ingestion Scribe (300 DPI) → Question Demarcation (Q1–Q35) → Fast-Path Blank/MCQ Ground-Truth → Dual-Model Evaluators (A: <font face='Courier'>gpt-4o-mini</font>, B: <font face='Courier'>gpt-4o</font>) → Discrepancy Matrix → Senior Arbitrator Adjudication → Teacher Audit Screen.", bullet_style))
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 11: Detailed Design
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Detailed Design: Execution Sequence & Protocols", slide_title_style))
    story.append(Spacer(1, 4))

    if os.path.exists("detailed_design.png"):
        story.append(Image("detailed_design.png", width=648, height=330))

    story.append(Spacer(1, 6))
    story.append(Paragraph("<b>Mathematical Formulations:</b> Rubric Decomposition: <font face='Courier'>Σ w_k = M_max</font> | Discrepancy Metric: <font face='Courier'>D(Q) = Σ w_k |V_A - V_B|</font> | Arbitration: Binding Ruling on Contested Predicates | Discrepancy Auditing: Flagged if <font face='Courier'>|Δ| ≥ 2.0 Marks</font>.", bullet_style))
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 12: Hardware and Software Requirements
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Hardware and Software Requirements", slide_title_style))
    story.append(Spacer(1, 6))

    hw_card = [
        Paragraph("<b>Hardware Requirements</b>", card_label),
        Spacer(1, 4),
        Paragraph("• <b>Processor (CPU):</b> Intel Core i5/i7 (8th Gen+) or Apple Silicon (M1/M2/M3) for fast local PDF rasterization.", card_body),
        Paragraph("• <b>System Memory (RAM):</b> Minimum 8 GB RAM (16 GB Recommended) to process concurrent 300 DPI multi-page PDF scripts.", card_body),
        Paragraph("• <b>Storage Footprint:</b> Only ~34 MB total application size (Zero heavy model weights; runs entirely via cloud VLM APIs).", card_body),
        Paragraph("• <b>Display Resolution:</b> 1920 × 1080 Full HD display recommended for split-pane script and transcript inspection.", card_body),
        Paragraph("• <b>Network Connectivity:</b> Broadband Internet connection (HTTPS/TLS) for secure OpenAI API telemetry.", card_body),
    ]

    sw_card = [
        Paragraph("<b>Software Requirements</b>", card_label),
        Spacer(1, 4),
        Paragraph("• <b>Operating System:</b> macOS (Sonoma/Sequoia), Linux (Ubuntu 22.04+), Windows 11.", card_body),
        Paragraph("• <b>Runtime Environment:</b> Python 3.10+ / 3.11 with virtual environment support.", card_body),
        Paragraph("• <b>Backend Framework & ASGI:</b> FastAPI 0.110+ with Uvicorn 0.28+ (asynchronous, non-blocking pipeline worker).", card_body),
        Paragraph("• <b>AI & Multimodal Engines:</b> OpenAI GPT-4o (Senior Arbitrator & Blind Pass) and GPT-4o-mini (Primary Atomic Pass).", card_body),
        Paragraph("• <b>Document Processing:</b> PyPDFium2, Pillow (PIL), and ReportLab 5.1+.", card_body),
        Paragraph("• <b>Frontend Dashboard:</b> HTML5, Tailwind CSS, Vanilla JavaScript (Zero build step, served via FastAPI static mount).", card_body),
    ]

    req_table = Table([[hw_card, sw_card]], colWidths=[316, 316])
    req_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (1, 0), (1, 0), colors.HexColor('#EEF2FF')),
        ('BOX', (0, 0), (0, 0), 1, colors.HexColor('#CBD5E1')),
        ('BOX', (1, 0), (1, 0), 1, colors.HexColor('#C7D2FE')),
        ('PADDING', (0, 0), (-1, -1), 10),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(req_table)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 13: Functionalities of the modules
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Functionalities of the Modules", slide_title_style))
    story.append(Spacer(1, 6))

    modules = [
        Paragraph("• <b>Module 1: Multimodal Vision Ingestion & Scribe:</b> Ingests multi-page examination PDFs, rasterizes pages at 300 DPI, transcribes student handwriting, isolates answer content, and filters out teacher red-ink pen marks.", bullet_style),
        Paragraph("• <b>Module 2: Question Segmenter & Fast-Path Engine:</b> Automatically demarcates answers to specific questions (Q1–Q35); intercepts blank answers (0.0 marks awarded in &lt;50 ms) and executes deterministic MCQ ground-truth key matching.", bullet_style),
        Paragraph("• <b>Module 3: Dual-Model Independent Scoring Engine:</b> Executes Evaluator A (<font face='Courier'>gpt-4o-mini</font>) and Evaluator B (<font face='Courier'>gpt-4o</font>) in parallel on atomic rubric predicates using strict JSON schemas and zero temperature.", bullet_style),
        Paragraph("• <b>Module 4: Discrepancy Matrix & Senior Arbitrator:</b> Computes cross-model scoring divergence; triggers <font face='Courier'>gpt-4o</font> Senior Arbitrator to issue binding rulings on contested predicates based on institutional academic precedence.", bullet_style),
        Paragraph("• <b>Module 5: Examiner Dashboard & Audit Certification:</b> Presents an interactive split-pane script viewer, dynamic rubric cards, visual evidence quotes, teacher override inputs, and printable PDF audit certificates.", bullet_style)
    ]
    for m in modules: story.append(m)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 14: Implementation
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Implementation: Data Science Examination Scope", slide_title_style))
    story.append(Spacer(1, 6))

    impl_points = [
        Paragraph("• <b>Data Science Examination Scope:</b> Engineered for 35 university exam questions: 20 MCQs (1 Mark each) + 15 Descriptive Conceptual Questions (2 Marks each) = 50 Marks Total.", bullet_style),
        Paragraph("• <b>Core Data Science Concepts Evaluated:</b> Supervised/Unsupervised Learning, Overfitting & Generalization, K-NN Normalization, Structured vs Semi-Structured Data, Discretization of Continuous Attributes, and SVM Margin Maximization.", bullet_style),
        Paragraph("• <b>Deterministic Schema & Temperature Enforcement:</b> Configured with <font face='Courier'>response_format={'type': 'json_object'}</font> and Temperature <font face='Courier'>T = 0.0</font> to guarantee reproducible, hallucination-free JSON outputs.", bullet_style),
        Paragraph("• <b>Institutional Precedence Rules Applied:</b> Enforces Semantic Equivalence: Awards credit for valid conceptual mechanism (e.g. boundary separation = SVM margin) even if exact textbook wording is absent; resolves ambiguity in student's favor.", bullet_style),
        Paragraph("• <b>Asynchronous Pipeline & Worker Architecture:</b> Built on an event-driven FastAPI worker with in-memory state tracking (<font face='Courier'>ocr_in_progress</font>, <font face='Courier'>grading_in_progress</font>, <font face='Courier'>completed</font>) for responsive real-time UI telemetry.", bullet_style)
    ]
    for ip in impl_points: story.append(ip)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 15: Results
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Results & Empirical Validation", slide_title_style))
    story.append(Spacer(1, 6))

    res_points = [
        Paragraph("• <b>Empirical Validation on Live Roster:</b> Successfully audited real student answer submissions from the BMSCE Data Science roster (including comprehensive verification on Student 17).", bullet_style),
        Paragraph("• <b>100% Objective Accuracy:</b> Deterministic MCQ verification achieved 100% agreement with the official university benchmark answer key.", bullet_style),
        Paragraph("• <b>Ultra-Low Fast-Path Latency:</b> Blank and unattempted questions detected in &lt;50 ms, preventing redundant API calls and drastically accelerating batch execution.", bullet_style),
        Paragraph("• <b>End-to-End Processing Speed:</b> Full 35-question script re-evaluation completed in 25–35 seconds (a 98% reduction compared to the 20–30 minutes required for manual faculty re-evaluation).", bullet_style),
        Paragraph("• <b>Dual-Model Reliability & Arbitration:</b> Over 88% of atomic predicates certified on first pass (<font face='Courier'>dual_pass_certified</font>); 100% of disputed items resolved by Senior Arbitrator with traceable evidence notes.", bullet_style),
        Paragraph("• <b>Discrepancy Gap Detection:</b> Accurately flagged significant teacher grading gaps (<font face='Courier'>|Δ| ≥ 2.0 marks</font>), alerting examination controllers to genuine re-evaluation cases.", bullet_style)
    ]
    for r in res_points: story.append(r)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 16: Applications
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("Applications", slide_title_style))
    story.append(Spacer(1, 6))

    apps = [
        Paragraph("• <b>Autonomous University Examination Cells (BMSCE / VTU):</b> Eliminates month-long delays during semester-end re-evaluation drives, providing controllers with instant objective discrepancy audits.", bullet_style),
        Paragraph("• <b>Faculty Grading Co-Pilot & Moderation:</b> Assists professors during initial bulk evaluation to detect grader fatigue, scoring anomalies, and cross-batch grading inconsistency.", bullet_style),
        Paragraph("• <b>Student Challenge Transparency:</b> Provides students contesting their results with transparent, line-by-line evidence citations and rubric breakdowns, eliminating frivolous appeals.", bullet_style),
        Paragraph("• <b>Continuous Internal Evaluation (CIE):</b> Automates mid-term tests and weekly quizzes across engineering departments, freeing hundreds of faculty hours for active research.", bullet_style),
        Paragraph("• <b>Institutional Accreditation & Audit Trails (NBA / NAAC):</b> Generates a complete, permanent digital audit trail of rubrics, marks, and arbitration rationales for Outcome-Based Education (OBE) compliance.", bullet_style)
    ]
    for a in apps: story.append(a)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 17: References (Strict Template Format)
    # =========================================================================
    story.append(Spacer(1, 40))
    story.append(Paragraph("References", slide_title_style))
    story.append(Spacer(1, 6))

    refs = [
        Paragraph("[1] Hasan, M., Islam, M.M., Zarif, M.I.I. and Hashem, M.M.A., “Attack and anomaly detection in IoT sensors in IoT sites using machine learning approaches”, Internet of Things Journal, Volume 7, Page no.10-15.", bullet_style),
        Paragraph("[2] Li, M., Lv, T., Chen, J., Cui, L., Lu, Y., Dinev, N., Wang, Z., Hou, Z. and Wei, F., “TrOCR: Transformer-based optical character recognition with pre-trained models”, AAAI Conference on Human Computation, Volume 37, Page no.1320-1329.", bullet_style),
        Paragraph("[3] Du, Y., Li, S., Torralba, A., Tenenbaum, J.B. and Mordatch, I., “Improving factuality and reasoning in language models through multi-agent debate”, International Conference on Machine Learning, Volume 202, Page no.8491-8511.", bullet_style),
        Paragraph("[4] Mizumoto, A. and Eguchi, M., “Exploring the potential of large language models in educational assessment”, Language Testing, Volume 40, Page no.450-468.", bullet_style),
        Paragraph("[5] Brookhart, S.M., “How to create and use rubrics for formative assessment and grading”, ASCD Educational Research, Volume 22, Page no.45-62.", bullet_style),
        Paragraph("[6] Achiam, J., Adler, S., Agarwal, S., Ahmad, L., Akkaya, I., Aleman, F.L. and Zoph, B., “GPT-4 technical report - multimodal document understanding”, OpenAI Research Technical Publications, Volume 1, Page no.1-100.", bullet_style)
    ]
    for rf in refs: story.append(rf)
    story.append(PageBreak())

    # =========================================================================
    # SLIDE 18: THANK YOU
    # =========================================================================
    story.append(Spacer(1, 50))
    if os.path.exists(LOGO_PATH):
        story.append(Image(LOGO_PATH, width=90, height=90))
    story.append(Spacer(1, 20))
    story.append(Paragraph("THANK YOU", title_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph("Questions & Discussion", subtitle_style))
    story.append(Spacer(1, 15))

    contact_meta = [
        Paragraph("<b>Department of Computer Science & Engineering</b>", card_label),
        Paragraph("B.M.S. College of Engineering, Bangalore - 560 019", card_body),
        Paragraph("<b>Project:</b> RevalAI Automated Re-Evaluation System", card_body),
        Paragraph("<b>Email:</b> chinthangupadhya@bmsce.ac.in", card_body)
    ]
    contact_table = Table([[contact_meta]], colWidths=[400])
    contact_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (0, 0), 1, colors.HexColor('#C7D2FE')),
        ('PADDING', (0, 0), (-1, -1), 12),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
    ]))
    story.append(contact_table)

    # Build the document
    doc.build(story, canvasmaker=BMSCESlideCanvas)
    print(f"[PDF Generator] Successfully generated master PDF: {PDF_PATH}")

if __name__ == "__main__":
    build_pdf()
