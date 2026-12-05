import os
import sys
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, HRFlowable
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfgen import canvas

PDF_PATH = "/Users/chinthangupadhya/RevalAI/RevalAI_System_Architecture_Implementation.pdf"

class NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_header_footer(num_pages)
            super().showPage()
        super().save()

    def draw_header_footer(self, page_count):
        self.saveState()
        self.setFont("Helvetica-Bold", 8)
        self.setFillColor(colors.HexColor("#4A5568"))
        
        # Header (pages > 1)
        if self._pageNumber > 1:
            self.drawString(54, 11 * inch - 36, "RevalAI — Automated Answer Script Re-Evaluation System")
            self.setFont("Helvetica", 8)
            self.drawRightString(8.5 * inch - 54, 11 * inch - 36, "Complete Architecture, Models & FastAPI Specification")
            self.setStrokeColor(colors.HexColor("#CBD5E1"))
            self.setLineWidth(0.5)
            self.line(54, 11 * inch - 42, 8.5 * inch - 54, 11 * inch - 42)

        # Footer (all pages)
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        self.line(54, 46, 8.5 * inch - 54, 46)
        
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748B"))
        self.drawString(54, 32, "Confidential — BMSCE Dept. of Computer Science & Engineering | VTU Scheme")
        page_str = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(8.5 * inch - 54, 32, page_str)
        self.restoreState()

def build_pdf():
    doc = SimpleDocTemplate(
        PDF_PATH,
        pagesize=letter,
        leftMargin=54,
        rightMargin=54,
        topMargin=54,
        bottomMargin=54
    )

    styles = getSampleStyleSheet()
    
    # Custom Palette
    primary = colors.HexColor("#1E3A8A")      # Deep Navy
    secondary = colors.HexColor("#0D9488")    # Teal Accent
    dark_neutral = colors.HexColor("#0F172A") # Slate 900
    text_color = colors.HexColor("#334155")   # Slate 700
    light_bg = colors.HexColor("#F8FAFC")
    border_color = colors.HexColor("#E2E8F0")
    code_bg = colors.HexColor("#F1F5F9")
    accent_alert = colors.HexColor("#B91C1C")

    # Typography Styles
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=22,
        leading=26,
        textColor=primary,
        spaceAfter=4
    )

    subtitle_style = ParagraphStyle(
        'DocSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=11,
        leading=15,
        textColor=secondary,
        spaceAfter=12
    )

    h1_style = ParagraphStyle(
        'Heading1_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=17,
        textColor=primary,
        spaceBefore=12,
        spaceAfter=5,
        keepWithNext=True
    )

    h2_style = ParagraphStyle(
        'Heading2_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10,
        leading=14,
        textColor=dark_neutral,
        spaceBefore=8,
        spaceAfter=3,
        keepWithNext=True
    )

    body_style = ParagraphStyle(
        'Body_Custom',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=12,
        textColor=text_color,
        spaceAfter=5
    )

    bullet_style = ParagraphStyle(
        'Bullet_Custom',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=12,
        textColor=text_color,
        leftIndent=14,
        firstLineIndent=-9,
        spaceAfter=3
    )

    code_style = ParagraphStyle(
        'CodeBlock',
        parent=styles['Normal'],
        fontName='Courier',
        fontSize=7.5,
        leading=9.5,
        textColor=dark_neutral
    )

    table_header = ParagraphStyle(
        'TableHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=10,
        textColor=colors.white
    )

    table_cell = ParagraphStyle(
        'TableCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=10,
        textColor=text_color
    )

    table_cell_bold = ParagraphStyle(
        'TableCellBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7.5,
        leading=10,
        textColor=dark_neutral
    )

    verb_post = ParagraphStyle('VerbPost', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=7.5, leading=10, textColor=colors.HexColor("#2563EB"))
    verb_get = ParagraphStyle('VerbGet', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=7.5, leading=10, textColor=colors.HexColor("#059669"))
    verb_del = ParagraphStyle('VerbDel', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=7.5, leading=10, textColor=colors.HexColor("#DC2626"))

    story = []

    # Title & Metadata Banner
    story.append(Paragraph("RevalAI: Complete System Architecture & Implementation Specification", title_style))
    story.append(Paragraph("Full Neuro-Symbolic Evaluation Pipeline, Model Mechanics & FastAPI Integration Guide", subtitle_style))
    
    meta_data = [
        [
            Paragraph("<b>Project:</b> RevalAI (BMSCE 5th Sem Mini-Project)", table_cell),
            Paragraph("<b>Curriculum Scheme:</b> VTU Engineering (2021/2022 Scheme)", table_cell)
        ],
        [
            Paragraph("<b>Architecture Pattern:</b> Neuro-Symbolic Hybrid + Blind VLM Attestation", table_cell),
            Paragraph("<b>Backend Stack:</b> FastAPI, Uvicorn, Python AST, OpenAI API", table_cell)
        ]
    ]
    meta_table = Table(meta_data, colWidths=[270, 234])
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), light_bg),
        ('BOX', (0,0), (-1,-1), 1, border_color),
        ('INNERGRID', (0,0), (-1,-1), 0.5, border_color),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 4),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 8))

    # Section 1: System Overview & Problem Formulation
    story.append(Paragraph("1. Executive Problem Formulation & Architectural Shift", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=primary, spaceAfter=6))
    story.append(Paragraph(
        "Automated grading of university-level handwritten answer scripts presents two severe engineering hurdles: "
        "<b>(1) OCR Synthetic Mode Collapse:</b> Standalone fine-tuned OCR encoders (like TrOCR) trained on limited repetitive datasets memorize fixed templates and hallucinate non-existent code on real student handwriting. "
        "<b>(2) LLM Overconfidence & Subjective Drift:</b> Simple multi-prompt LLM wrappers produce uncalibrated scores, suffer from anchoring bias, and penalize students for fake syntax errors.",
        body_style
    ))
    story.append(Paragraph(
        "<b>RevalAI</b> resolves this through a <b>Neuro-Symbolic Cascading Architecture</b>: visual handwriting transcription is validated by a <i>local deterministic AST Compiler</i>, "
        "rubric evaluation is decomposed into <i>atomic Boolean predicates</i> scored by blind independent models, and disputes are adjudicated by a formal <i>VTU Precedence State Machine</i> under complete Teacher-in-the-Loop supervision.",
        body_style
    ))

    # Section 2: End-to-End Pipeline
    story.append(Paragraph("2. The Five-Stage Neuro-Symbolic Evaluation Pipeline", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=primary, spaceAfter=6))

    stages_summary = [
        [
            Paragraph("<b>Stage</b>", table_header),
            Paragraph("<b>Component / Engine</b>", table_header),
            Paragraph("<b>Core Operation & Technical Guarantee</b>", table_header)
        ],
        [
            Paragraph("<b>Stage 1</b>", table_cell_bold),
            Paragraph("Vision Scribe<br/>(OpenAI gpt-4o-mini Vision)", table_cell),
            Paragraph("High-fidelity layout analysis and verbatim line-numbered code extraction from raw photographs. Maps question numbers and flags ink smudges/illegible lines.", table_cell)
        ],
        [
            Paragraph("<b>Stage 2</b>", table_cell_bold),
            Paragraph("Symbolic AST Compiler<br/>(tree-sitter / pycparser / ast)", table_cell),
            Paragraph("Runs locally on backend. Verifies braces, parentheses, and syntax trees. Triggers micro-crop re-reads upon error to prevent docking marks for OCR typos.", table_cell)
        ],
        [
            Paragraph("<b>Stage 3</b>", table_cell_bold),
            Paragraph("Blind Dual-Pass Attestation<br/>(Pass 1: mini, Pass 2: gpt-4o)", table_cell),
            Paragraph("Evaluates atomic Boolean rubric predicates (P1..Pk). Pass 2 inspects raw visual pixels with ZERO knowledge of Pass 1, eliminating anchoring bias.", table_cell)
        ],
        [
            Paragraph("<b>Stage 4</b>", table_cell_bold),
            Paragraph("Discrepancy Matrix & Arbitrator<br/>(gpt-4o Adjudicator)", table_cell),
            Paragraph("Computes Discrepancy Index (Delta). If Delta > 0, arbitrates only contested predicates using Compiler Diagnostics and VTU scheme precedence.", table_cell)
        ],
        [
            Paragraph("<b>Stage 5</b>", table_cell_bold),
            Paragraph("Teacher-in-the-Loop Web UI<br/>(FastAPI / Vanilla JS)", table_cell),
            Paragraph("Renders side-by-side script image, line-numbered code, compiler AST status badge, cited evidence quotes, and single-click Accept / Override controls.", table_cell)
        ]
    ]
    t_stages = Table(stages_summary, colWidths=[60, 145, 299])
    t_stages.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), primary),
        ('BOX', (0,0), (-1,-1), 1, border_color),
        ('INNERGRID', (0,0), (-1,-1), 0.5, border_color),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, light_bg]),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 4),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(t_stages)

    story.append(PageBreak())

    # Section 3: In-Depth Engine & Model Specifications
    story.append(Paragraph("3. Detailed Engine & Model Mechanics", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=primary, spaceAfter=6))

    story.append(Paragraph("3.1 The Vision Scribe (Multimodal Extraction)", h2_style))
    story.append(Paragraph(
        "<b>Model:</b> OpenAI gpt-4o-mini (Vision API) | <b>Temperature:</b> 0.0 | <b>Format:</b> Strict JSON Schema.<br/>"
        "The Scribe operates as a pure transcriber. It processes canonicalized 1400px page images, generating structured code indexed by line numbers. "
        "It outputs explicit confidence metrics and flags scratched-out text or torn margins as <font face='Courier'>visual_uncertainty</font>.",
        body_style
    ))

    story.append(Paragraph("3.2 The Deterministic Symbolic Verification Layer (Compiler AST)", h2_style))
    story.append(Paragraph(
        "<b>Engines:</b> <font face='Courier'>tree-sitter-c / pycparser</font> (C), <font face='Courier'>javalang</font> (Java), Python built-in <font face='Courier'>ast</font>.<br/>"
        "AI models frequently hallucinate missing semicolons or loops. The Symbolic Layer acts as a strict compiler referee:",
        body_style
    ))
    story.append(Paragraph("• <b>Grammar & Structural Validation:</b> Parses syntax trees to verify loop terminations, function signatures (<font face='Courier'>push, pop, p</font>), and memory arrays.", bullet_style))
    story.append(Paragraph("• <b>Targeted Micro-Correction Loop:</b> If the AST fails on an isolated token (e.g., OCR misread <font face='Courier'>printf</font> as <font face='Courier'>prntf</font>), it triggers an instant visual crop check against the raw image to verify if the student wrote valid code before penalizing.", bullet_style))

    story.append(Paragraph("3.3 Atomic Rubric Predicate Matrix (VTU C Example: Infix to Postfix)", h2_style))
    story.append(Paragraph(
        "Subjective marks out of 10 are mapped to a <b>Boolean Predicate Vector</b>: P = [p<sub>1</sub>, ..., p<sub>5</sub>], where each p<sub>i</sub> ∈ {0, 1}:",
        body_style
    ))

    rubric_example = [
        [Paragraph("<b>Predicate ID</b>", table_header), Paragraph("<b>Target Technical Competency (VTU Scheme)</b>", table_header), Paragraph("<b>Weight</b>", table_header), Paragraph("<b>Pass 1</b>", table_header), Paragraph("<b>Pass 2</b>", table_header)],
        [Paragraph("<b>P1_headers</b>", table_cell_bold), Paragraph("Standard headers included (&lt;stdio.h&gt;, &lt;ctype.h&gt;) & stack array defined", table_cell), Paragraph("1.0 M", table_cell), Paragraph("✅ 1.0", table_cell), Paragraph("✅ 1.0", table_cell)],
        [Paragraph("<b>P2_stack_ops</b>", table_cell_bold), Paragraph("Valid stack push() and pop() implementations with index bounds checking", table_cell), Paragraph("2.0 M", table_cell), Paragraph("✅ 2.0", table_cell), Paragraph("✅ 2.0", table_cell)],
        [Paragraph("<b>P3_precedence</b>", table_cell_bold), Paragraph("Operator precedence mapping function (returns hierarchy for +, -, *, /, ^)", table_cell), Paragraph("2.0 M", table_cell), Paragraph("✅ 2.0", table_cell), Paragraph("✅ 2.0", table_cell)],
        [Paragraph("<b>P4_scan_loop</b>", table_cell_bold), Paragraph("Expression scanning while loop correctly routing operands vs operators", table_cell), Paragraph("3.0 M", table_cell), Paragraph("✅ 3.0", table_cell), Paragraph("✅ 3.0", table_cell)],
        [Paragraph("<b>P5_paren_flush</b>", table_cell_bold), Paragraph("Parentheses handling, stack flush loop, and postfix null-termination", table_cell), Paragraph("2.0 M", table_cell), Paragraph("❌ 0.0", table_cell), Paragraph("✅ 2.0", table_cell)],
    ]
    t_rubric = Table(rubric_example, colWidths=[80, 254, 50, 60, 60])
    t_rubric.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), secondary),
        ('BOX', (0,0), (-1,-1), 1, border_color),
        ('INNERGRID', (0,0), (-1,-1), 0.5, border_color),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, light_bg]),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
        ('LEFTPADDING', (0,0), (-1,-1), 5),
        ('RIGHTPADDING', (0,0), (-1,-1), 5),
    ]))
    story.append(t_rubric)
    story.append(Spacer(1, 4))

    story.append(Paragraph("3.4 Discrepancy Metric & Conflict Adjudication", h2_style))
    story.append(Paragraph(
        "<b>Discrepancy Formula:</b> <font face='Helvetica-Bold' color='#1E3A8A'>Δ = Σ [ w<sub>i</sub> · | p<sub>1,i</sub> - p<sub>2,i</sub> | ]</font><br/>"
        "• <b>Δ = 0:</b> Automatic Grade Certification. Total Marks = Σ (w<sub>i</sub> · p<sub>i</sub>).<br/>"
        "• <b>Syntax Conflict:</b> Compiler AST Diagnostics report supersedes any probabilistic model deduction.<br/>"
        "• <b>Semantic Dispute (Δ ≥ 1.5):</b> The <b>Arbitrator (gpt-4o)</b> is called ONLY on the disputed item (e.g. P5), cites verbatim evidence lines, and issues an auditable justification.",
        body_style
    ))

    story.append(PageBreak())

    # Section 4: Complete FastAPI Backend Architecture & Connections
    story.append(Paragraph("4. Complete FastAPI Backend Architecture & Connections", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=primary, spaceAfter=6))
    story.append(Paragraph(
        "The backend is built with <b>FastAPI</b> running under <b>Uvicorn</b> (ASGI), implementing asynchronous worker queues, "
        "Pydantic request/response validation, static UI asset serving, and RESTful lifecycle management.",
        body_style
    ))

    story.append(Paragraph("4.1 Server Startup & Core Infrastructure", h2_style))
    story.append(Paragraph(
        "• <b>Entrypoint:</b> <font face='Courier'>backend/app/main.py</font><br/>"
        "• <b>Host & Port:</b> <font face='Courier'>http://0.0.0.0:8000</font> (Swagger docs at <font face='Courier'>/docs</font>, Interactive UI at <font face='Courier'>/</font>)<br/>"
        "• <b>CORS Middleware:</b> Configured with wildcard origins (<font face='Courier'>*</font>) to permit seamless multi-port frontend integrations.<br/>"
        "• <b>Background Tasks:</b> Utilizes FastAPI's native <font face='Courier'>BackgroundTasks</font> worker so script evaluation runs asynchronously without blocking HTTP client requests.",
        body_style
    ))

    story.append(Paragraph("4.2 Comprehensive REST Endpoint Connection Matrix", h2_style))

    api_data = [
        [Paragraph("<b>Method & Route</b>", table_header), Paragraph("<b>Input Parameters</b>", table_header), Paragraph("<b>Response / Payload</b>", table_header), Paragraph("<b>Pipeline Role</b>", table_header)],
        
        # Health & UI
        [Paragraph("<b>GET</b> /api/health", verb_get), Paragraph("None", table_cell), Paragraph("Service health status, version, endpoint map", table_cell), Paragraph("Server monitoring & ping check", table_cell)],
        [Paragraph("<b>GET</b> /", verb_get), Paragraph("None", table_cell), Paragraph("HTML5 Single Page Application", table_cell), Paragraph("Serves Web Dashboard to browser", table_cell)],
        
        # Subjects Router
        [Paragraph("<b>GET</b> /api/subjects", verb_get), Paragraph("None", table_cell), Paragraph("List of subjects with ID, code, name & Q-count", table_cell), Paragraph("Populates UI subject dropdown", table_cell)],
        [Paragraph("<b>GET</b> /api/subjects/{id}/questions", verb_get), Paragraph("Path: <font face='Courier'>subject_id</font>", table_cell), Paragraph("Full VTU rubric JSON with atomic weights", table_cell), Paragraph("Loads grading criteria into pipeline", table_cell)],
        
        # Submissions Router
        [Paragraph("<b>POST</b> /api/submissions", verb_post), Paragraph("JSON: <font face='Courier'>student_usn, subject_id, teacher_id</font>", table_cell), Paragraph("<font face='Courier'>{submission_id, status: 'created'}</font>", table_cell), Paragraph("Initializes isolated disk directory in storage", table_cell)],
        [Paragraph("<b>POST</b> /api/submissions/{id}/images", verb_post), Paragraph("Multipart: <font face='Courier'>files: List[UploadFile]</font>", table_cell), Paragraph("<font face='Courier'>{uploaded_count, files: [...]}</font>", table_cell), Paragraph("Saves normalized images (<font face='Courier'>page_01.jpg</font>, etc.)", table_cell)],
        [Paragraph("<b>POST</b> /api/submissions/{id}/front-sheet", verb_post), Paragraph("Multipart: <font face='Courier'>file: UploadFile</font>", table_cell), Paragraph("<font face='Courier'>{status: 'front_sheet_uploaded'}</font>", table_cell), Paragraph("Ingests original marksheet table", table_cell)],
        [Paragraph("<b>POST</b> /api/submissions/{id}/process", verb_post), Paragraph("Path: <font face='Courier'>sub_id</font>", table_cell), Paragraph("<font face='Courier'>{status: 'queued', job_id}</font>", table_cell), Paragraph("Dispatches async background evaluation job", table_cell)],
        [Paragraph("<b>GET</b> /api/submissions/{id}/status", verb_get), Paragraph("Path: <font face='Courier'>sub_id</font>", table_cell), Paragraph("<font face='Courier'>{status, progress_percent, message}</font>", table_cell), Paragraph("Polled every 2s by UI for progress bar", table_cell)],
        [Paragraph("<b>GET</b> /api/submissions/{id}/results", verb_get), Paragraph("Path: <font face='Courier'>sub_id</font>", table_cell), Paragraph("Full JSON evaluation report with questions", table_cell), Paragraph("Renders side-by-side review dashboard", table_cell)],
        [Paragraph("<b>GET</b> /api/submissions/{id}/pages/{file}", verb_get), Paragraph("Path: <font face='Courier'>sub_id, filename</font>", table_cell), Paragraph("Raw binary image (JPEG / PNG)", table_cell), Paragraph("Serves script image to browser viewer", table_cell)],
        [Paragraph("<b>POST</b> /api/submissions/{id}/results/{q}/review", verb_post), Paragraph("JSON: <font face='Courier'>action, final_marks, reason</font>", table_cell), Paragraph("<font face='Courier'>{message, final_total}</font>", table_cell), Paragraph("Teacher Accept / Override recording", table_cell)],
        [Paragraph("<b>DELETE</b> /api/submissions/{id}", verb_del), Paragraph("Path: <font face='Courier'>sub_id</font>", table_cell), Paragraph("<font face='Courier'>{message: 'Deleted'}</font>", table_cell), Paragraph("Cleans up disk artifacts and cache", table_cell)]
    ]

    t_api = Table(api_data, colWidths=[115, 115, 140, 134])
    t_api.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), primary),
        ('BOX', (0,0), (-1,-1), 1, border_color),
        ('INNERGRID', (0,0), (-1,-1), 0.5, border_color),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, light_bg]),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
        ('LEFTPADDING', (0,0), (-1,-1), 4),
        ('RIGHTPADDING', (0,0), (-1,-1), 4),
    ]))
    story.append(t_api)

    story.append(Spacer(1, 8))
    story.append(Paragraph("4.3 Backend File System & Data Storage Structure", h2_style))
    story.append(Paragraph(
        "Each student evaluation creates an isolated directory inside <font face='Courier'>storage/{submission_id}/</font>:<br/>"
        "• <font face='Courier'>metadata.json</font>: Stores student USN, subject code, semester, and timestamp.<br/>"
        "• <font face='Courier'>page_01.jpeg, page_02.jpeg</font>: High-resolution normalized answer script images.<br/>"
        "• <font face='Courier'>transcript.txt</font>: Verbatim Scribe output with line-by-line code and annotations.<br/>"
        "• <font face='Courier'>result.json</font>: Final audited evaluation payload containing atomic predicates, compiler flags, and teacher override logs.",
        body_style
    ))

    story.append(PageBreak())

    # Section 5: Multi-Subject Extensibility (Domain-Strategy Pattern)
    story.append(Paragraph("5. Scaling Across Curricula: The Domain-Strategy Pattern", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=primary, spaceAfter=6))
    story.append(Paragraph(
        "To evaluate diverse university subjects beyond coding, RevalAI implements a <b>Domain-Strategy Pattern</b>. "
        "The subject metadata routes the submission to the appropriate deterministic verification engine:",
        body_style
    ))

    domain_data = [
        [Paragraph("<b>Curriculum Domain</b>", table_header), Paragraph("<b>Representative Subjects</b>", table_header), Paragraph("<b>Verification Engine</b>", table_header), Paragraph("<b>Target Competencies</b>", table_header)],
        [
            Paragraph("<b>Coding / Algorithms</b>", table_cell_bold),
            Paragraph("C Programming, Java, Python, Data Structures", table_cell),
            Paragraph("<b>AST Compiler Parser</b><br/>(tree-sitter, pycparser, ast)", table_cell),
            Paragraph("Bracket closure, memory management, syntax validity, algorithmic complexity.", table_cell)
        ],
        [
            Paragraph("<b>Descriptive / Systems</b>", table_cell_bold),
            Paragraph("Software Engineering, Operating Systems, DBMS", table_cell),
            Paragraph("<b>Semantic Concept Graph</b><br/>(Entailment & Keyword Trees)", table_cell),
            Paragraph("Technical definitions, architectural phases (Scrum/Waterfall), component diagrams.", table_cell)
        ],
        [
            Paragraph("<b>Formal / Mathematical</b>", table_cell_bold),
            Paragraph("Theory of Computation (TOC), Automata, Discrete Math", table_cell),
            Paragraph("<b>Automata Validator</b><br/>(State Machine Simulation)", table_cell),
            Paragraph("Valid 5-tuple (Q, Sigma, delta, q0, F), DFA state transitions, test string acceptance.", table_cell)
        ]
    ]
    t_domain = Table(domain_data, colWidths=[90, 120, 140, 154])
    t_domain.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), secondary),
        ('BOX', (0,0), (-1,-1), 1, border_color),
        ('INNERGRID', (0,0), (-1,-1), 0.5, border_color),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, light_bg]),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 4),
        ('LEFTPADDING', (0,0), (-1,-1), 5),
        ('RIGHTPADDING', (0,0), (-1,-1), 5),
    ]))
    story.append(t_domain)

    story.append(Spacer(1, 10))

    # Section 6: Key Project Defense Arguments (Viva Cheat-Sheet)
    story.append(Paragraph("6. Project Viva / Defense Summary Cheatsheet", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=primary, spaceAfter=6))
    story.append(Paragraph("Top talking points for college project evaluations and external examinations:", body_style))
    story.append(Paragraph("1. <b>Overcoming OCR Mode Collapse:</b> Standalone TrOCR fine-tuning collapsed on real handwriting due to limited dataset diversity; RevalAI resolves this using Multimodal Vision-Language Models backed by local compilers.", bullet_style))
    story.append(Paragraph("2. <b>Symbolic Verification (No Hallucinations):</b> Probabilistic VLMs are cross-checked against deterministic Abstract Syntax Trees, preventing false penalties for valid code.", bullet_style))
    story.append(Paragraph("3. <b>Blind Dual-Attestation:</b> Primary (mini) and Secondary (gpt-4o) evaluators run independently on different data representations (text vs raw pixels) to eliminate anchoring bias.", bullet_style))
    story.append(Paragraph("4. <b>Objective Discrepancy Index (Δ):</b> Instead of arbitrary confidence scores, escalation is triggered mathematically when atomic rubric predicate disagreement exceeds threshold.", bullet_style))
    story.append(Paragraph("5. <b>Teacher Authority:</b> The system acts as an automated auditor and evidence presenter, leaving final re-evaluation endorsement in human hands.", bullet_style))

    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"Updated comprehensive PDF successfully built at: {PDF_PATH}")

if __name__ == "__main__":
    build_pdf()
