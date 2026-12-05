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

PDF_PATH = "/Users/chinthangupadhya/RevalAI/Data_Science_Evaluation_Rubric_and_Key.pdf"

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
        self.setFillColor(colors.HexColor("#334155"))
        
        # Header (pages > 1)
        if self._pageNumber > 1:
            self.drawString(54, 11 * inch - 36, "VTU Engineering — Data Science Examination (21CS54)")
            self.setFont("Helvetica", 8)
            self.drawRightString(8.5 * inch - 54, 11 * inch - 36, "Official RevalAI Re-Evaluation Rubrics & Ground Truth Key")
            self.setStrokeColor(colors.HexColor("#CBD5E1"))
            self.setLineWidth(0.5)
            self.line(54, 11 * inch - 42, 8.5 * inch - 54, 11 * inch - 42)

        # Footer (all pages)
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        self.line(54, 46, 8.5 * inch - 54, 46)
        
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748B"))
        self.drawString(54, 32, "BMSCE Dept. of Computer Science & Engineering | RevalAI Automated Assessment System")
        page_str = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(8.5 * inch - 54, 32, page_str)
        self.restoreState()

def build_pdf():
    doc = SimpleDocTemplate(
        PDF_PATH,
        pagesize=letter,
        leftMargin=50,
        rightMargin=50,
        topMargin=50,
        bottomMargin=50
    )

    styles = getSampleStyleSheet()
    
    # Custom Palette
    primary = colors.HexColor("#0F172A")    # Slate 900
    brand_blue = colors.HexColor("#1D4ED8") # Blue 700
    brand_teal = colors.HexColor("#0F766E") # Teal 700
    text_dark = colors.HexColor("#1E293B")
    text_muted = colors.HexColor("#475569")
    light_bg = colors.HexColor("#F8FAFC")
    border_color = colors.HexColor("#E2E8F0")

    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=20,
        leading=24,
        textColor=primary,
        spaceAfter=3
    )

    subtitle_style = ParagraphStyle(
        'DocSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10.5,
        leading=14,
        textColor=brand_blue,
        spaceAfter=12
    )

    h1_style = ParagraphStyle(
        'Heading1_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=12,
        leading=16,
        textColor=primary,
        spaceBefore=10,
        spaceAfter=4,
        keepWithNext=True
    )

    h2_style = ParagraphStyle(
        'Heading2_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9.5,
        leading=13,
        textColor=brand_teal,
        spaceBefore=6,
        spaceAfter=3,
        keepWithNext=True
    )

    body_style = ParagraphStyle(
        'Body_Custom',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=11,
        textColor=text_dark,
        spaceAfter=4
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
        leading=9.5,
        textColor=text_dark
    )

    table_cell_bold = ParagraphStyle(
        'TableCellBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7.5,
        leading=9.5,
        textColor=primary
    )

    story = []

    # Title & Metadata Banner
    story.append(Paragraph("Data Science Examination: Standard Evaluation Rubrics & Key", title_style))
    story.append(Paragraph("Comprehensive Answer Key, Concept Attribution Spans & Atomic Marking Scheme (50 Marks Total)", subtitle_style))

    meta_data = [
        [
            Paragraph("<b>Subject:</b> Data Science & Machine Learning (21CS54)", table_cell),
            Paragraph("<b>Total Questions:</b> 35 (20 MCQs + 15 Short Answer)", table_cell)
        ],
        [
            Paragraph("<b>Part I:</b> Multiple Choice (Q1–Q20, 1 Mark Each = 20M)", table_cell),
            Paragraph("<b>Part II:</b> Short Answer (Q21–Q35, 2 Marks Each = 30M)", table_cell)
        ]
    ]
    meta_table = Table(meta_data, colWidths=[270, 242])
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

    # SECTION 1: PART I MCQS
    story.append(Paragraph("Part I: Multiple Choice Questions (Q1 to Q20 — 1 Mark Each)", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=brand_blue, spaceAfter=6))

    mcq_table_data = [
        [
            Paragraph("<b>Q#</b>", table_header),
            Paragraph("<b>Question Topic / Prompt</b>", table_header),
            Paragraph("<b>Correct Option & Answer</b>", table_header),
            Paragraph("<b>Evaluation Justification / Key Concept</b>", table_header),
            Paragraph("<b>Marks</b>", table_header)
        ],
        [Paragraph("<b>Q1</b>", table_cell_bold), Paragraph("Assumption of Linear Regression", table_cell), Paragraph("<b>B.</b> Little or no autocorrelation", table_cell_bold), Paragraph("OLS assumes residuals are independent (Durbin-Watson test). Multicollinearity and heteroscedasticity are violations.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q2</b>", table_cell_bold), Paragraph("Sum of residuals in perfectly fitted regression", table_cell), Paragraph("<b>C.</b> Zero", table_cell_bold), Paragraph("By definition, in an ideal OLS fit, positive and negative residuals cancel completely, summing to zero.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q3</b>", table_cell_bold), Paragraph("Distance metric for categorical / string variables", table_cell), Paragraph("<b>A.</b> Hamming Distance", table_cell_bold), Paragraph("Measures positions at which corresponding symbols are different for strings/vectors of equal length.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q4</b>", table_cell_bold), Paragraph("Two main branches of Supervised Learning", table_cell), Paragraph("<b>C.</b> Both A & B", table_cell_bold), Paragraph("Supervised learning is bifurcated into Classification (categorical) and Regression (continuous numerical).", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q5</b>", table_cell_bold), Paragraph("Ensemble method based on decision trees", table_cell), Paragraph("<b>B.</b> Random Forest", table_cell_bold), Paragraph("Bagging algorithm constructing multiple decorrelated decision trees during training.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q6</b>", table_cell_bold), Paragraph("Combining multiple classifiers (Bagging/Boosting)", table_cell), Paragraph("<b>A.</b> Voting (Ensemble)", table_cell_bold), Paragraph("Process of aggregating predictions from base estimators (majority voting or weighted averaging).", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q7</b>", table_cell_bold), Paragraph("Confusion matrix error value for perfect classifier", table_cell), Paragraph("<b>A.</b> Zero", table_cell_bold), Paragraph("False Positives (FP) and False Negatives (FN) are both 0 in a perfect classifier, giving zero error.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q8</b>", table_cell_bold), Paragraph("Visualizing correlation between 2 continuous variables", table_cell), Paragraph("<b>C.</b> Scatter Plot", table_cell_bold), Paragraph("Plots values along Cartesian coordinates to reveal bivariate relationships, trend, and clustering.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q9</b>", table_cell_bold), Paragraph("Representation of observations in scatter plot", table_cell), Paragraph("<b>A.</b> Points", table_cell_bold), Paragraph("Each observation tuple (x, y) is displayed as an individual geometric point marker.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q10</b>", table_cell_bold), Paragraph("Central tendency measure most sensitive to outliers", table_cell), Paragraph("<b>B.</b> Mean", table_cell_bold), Paragraph("Arithmetic average incorporates all numerical magnitudes directly, shifting heavily under extreme values.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q11</b>", table_cell_bold), Paragraph("Output (dependent target) in regression", table_cell), Paragraph("<b>B.</b> A real number", table_cell_bold), Paragraph("Target space for regression is continuous real values (R) rather than discrete class labels.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q12</b>", table_cell_bold), Paragraph("Identifying most relevant variables for a model", table_cell), Paragraph("<b>C.</b> Feature selection", table_cell_bold), Paragraph("Selection of subset of relevant features (filter/wrapper/embedded methods) to reduce dimensionality.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q13</b>", table_cell_bold), Paragraph("Technique used to predict continuous value", table_cell), Paragraph("<b>B.</b> Regression", table_cell_bold), Paragraph("Statistical modeling task where target variable is continuous quantitative real values.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q14</b>", table_cell_bold), Paragraph("Data points recorded at specific time intervals", table_cell), Paragraph("<b>C.</b> Time Series", table_cell_bold), Paragraph("Sequence of chronological data points indexed in successive time orders.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q15</b>", table_cell_bold), Paragraph("Classification algorithm despite 'Regression' in name", table_cell), Paragraph("<b>B.</b> Logistic Regression", table_cell_bold), Paragraph("Uses the sigmoid function to map linear combinations of inputs to discrete probability classes (0/1).", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q16</b>", table_cell_bold), Paragraph("Best description of Hyperparameters", table_cell), Paragraph("<b>C.</b> Algorithm parameters set prior to training", table_cell_bold), Paragraph("Configurable external parameters (learning rate, tree depth, K) set by user before model fitting.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q17</b>", table_cell_bold), Paragraph("Logistic regression predicts continuous outcomes", table_cell), Paragraph("<b>B.</b> False", table_cell_bold), Paragraph("Logistic regression outputs discrete classification decisions / class membership probabilities.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q18</b>", table_cell_bold), Paragraph("Location of Correct Predictions in confusion matrix", table_cell), Paragraph("<b>C.</b> Along the main diagonal", table_cell_bold), Paragraph("True Positives (TP) and True Negatives (TN) occupy the primary diagonal (top-left to bottom-right).", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q19</b>", table_cell_bold), Paragraph("Formula for Precision metric", table_cell), Paragraph("<b>B.</b> TP / (TP + FP)", table_cell_bold), Paragraph("Ratio of correctly predicted positive observations to total predicted positive observations.", table_cell), Paragraph("1.0", table_cell)],
        [Paragraph("<b>Q20</b>", table_cell_bold), Paragraph("SVM points closest to hyperplane defining margin", table_cell), Paragraph("<b>B.</b> Support vectors", table_cell_bold), Paragraph("Critical data points lying on margin boundaries that dictate the orientation and position of the hyperplane.", table_cell), Paragraph("1.0", table_cell)],
    ]

    t_mcq = Table(mcq_table_data, colWidths=[24, 130, 110, 218, 30])
    t_mcq.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), primary),
        ('BOX', (0,0), (-1,-1), 1, border_color),
        ('INNERGRID', (0,0), (-1,-1), 0.5, border_color),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, light_bg]),
        ('TOPPADDING', (0,0), (-1,-1), 2.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
        ('LEFTPADDING', (0,0), (-1,-1), 4),
        ('RIGHTPADDING', (0,0), (-1,-1), 4),
    ]))
    story.append(t_mcq)

    story.append(PageBreak())

    # SECTION 2: PART II SHORT ANSWER QUESTIONS
    story.append(Paragraph("Part II: Short Answer Questions (Q21 to Q35 — 2 Marks Each)", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=brand_teal, spaceAfter=6))
    story.append(Paragraph(
        "Each 2-mark question is decomposed into two atomic Boolean grading predicates (1.0 Mark each). "
        "The automated LLM evaluator checks for exact conceptual evidence spans rather than superficial keyword matching.",
        body_style
    ))

    saq_data = [
        [
            Paragraph("<b>Q# & Question Prompt</b>", table_header),
            Paragraph("<b>Atomic Rubric Predicates & Marking Criteria</b>", table_header),
            Paragraph("<b>Expected Concept Spans & Keywords</b>", table_header),
            Paragraph("<b>Marks</b>", table_header)
        ],

        # Q21
        [
            Paragraph("<b>Q21</b><br/>Define Supervised Learning.", table_cell_bold),
            Paragraph("<b>P1:</b> Defines training using labeled dataset / known input-output pairs.<br/><b>P2:</b> States objective to map function y = f(x) to predict unseen data (classification/regression).", table_cell),
            Paragraph("Keywords: <i>labeled data, input-output pairs, ground truth, mapping function, classification, regression.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q22
        [
            Paragraph("<b>Q22</b><br/>Case Study: 99% train accuracy vs 30% test accuracy.", table_cell_bold),
            Paragraph("<b>P1:</b> Identifies diagnosis as <b>Overfitting / High Variance</b>.<br/><b>P2:</b> Explains failure to generalize: model memorized training noise instead of underlying pattern.", table_cell),
            Paragraph("Keywords: <i>overfitting, high variance, failure to generalize, memorization of noise, poor test accuracy.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q23
        [
            Paragraph("<b>Q23</b><br/>What is Regression Analysis?", table_cell_bold),
            Paragraph("<b>P1:</b> Statistical method modeling relationship between dependent target and independent predictors.<br/><b>P2:</b> Highlights prediction of continuous quantitative real values.", table_cell),
            Paragraph("Keywords: <i>dependent variable, independent variable, continuous target, relationship modeling, trend line.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q24
        [
            Paragraph("<b>Q24</b><br/>Two major challenges in Machine Learning.", table_cell_bold),
            Paragraph("<b>P1:</b> Identifies two valid challenges (e.g. Overfitting/Underfitting, Data Quality/Missing Data, Imbalance, Curse of Dimensionality).<br/><b>P2:</b> Concise technical elucidation of both challenges.", table_cell),
            Paragraph("Keywords: <i>overfitting, data scarcity, poor quality, class imbalance, dimensionality, noisy labels.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q25
        [
            Paragraph("<b>Q25</b><br/>Two real-world applications of Data Science.", table_cell_bold),
            Paragraph("<b>P1:</b> Identifies two distinct real-world domains (e.g. Healthcare, Fraud Detection, Recommendation Systems, Autonomous Driving).<br/><b>P2:</b> Explains specific data-driven impact in those domains.", table_cell),
            Paragraph("Keywords: <i>disease diagnosis, fraud detection, recommendation engine (Netflix/Amazon), credit scoring, sentiment analysis.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q26
        [
            Paragraph("<b>Q26</b><br/>Structured vs Semi-structured data.", table_cell_bold),
            Paragraph("<b>P1:</b> Structured: Tabular schema, relational tables, strict rows/columns (RDBMS, SQL).<br/><b>P2:</b> Semi-structured: Lacks strict relational schema but possesses organizational tags/keys (JSON, XML).", table_cell),
            Paragraph("Keywords: <i>RDBMS, rows and columns, fixed schema, JSON, XML, tags, key-value, self-describing.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q27
        [
            Paragraph("<b>Q27</b><br/>Methods to detect and handle outliers.", table_cell_bold),
            Paragraph("<b>P1:</b> Detection: Mentions IQR (Boxplot, Q1 - 1.5*IQR), Z-Score (|z| > 3), or Scatter plot.<br/><b>P2:</b> Handling: Trimming/removal, Winsorizing/capping, or Imputation (median).", table_cell),
            Paragraph("Keywords: <i>IQR, Z-score, standard deviation, boxplot, trimming, capping, winsorization, imputation.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q28
        [
            Paragraph("<b>Q28</b><br/>What is Data Pre-processing?", table_cell_bold),
            Paragraph("<b>P1:</b> Definition: Transforming raw, imperfect data into a clean, normalized, structured ML-ready format.<br/><b>P2:</b> Enumerates core steps: cleaning missing values, scaling/normalization, encoding categorical variables.", table_cell),
            Paragraph("Keywords: <i>raw data transformation, data cleaning, handling missing values, scaling, encoding, feature transformation.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q29
        [
            Paragraph("<b>Q29</b><br/>Why Normalization is required for K-NN.", table_cell_bold),
            Paragraph("<b>P1:</b> Explains K-NN relies on distance metrics (Euclidean/Manhattan) between data points.<br/><b>P2:</b> Explains that features with large numerical magnitudes dominate distance metrics unless scaled uniformly.", table_cell),
            Paragraph("Keywords: <i>distance metric, Euclidean distance, scale sensitivity, dominant feature magnitude, feature scaling.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q30
        [
            Paragraph("<b>Q30</b><br/>How continuous attributes are discretized (with example).", table_cell_bold),
            Paragraph("<b>P1:</b> Concept: Partitioning continuous values into discrete bins/intervals (equal-width, equal-frequency).<br/><b>P2:</b> Concrete example: e.g. Age [0-100] converted into categories ['Child', 'Adult', 'Senior'].", table_cell),
            Paragraph("Keywords: <i>binning, intervals, bucketing, equal-width, equal-frequency, categorical conversion, age groups.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q31
        [
            Paragraph("<b>Q31</b><br/>What 'K' represents in K-Means clustering.", table_cell_bold),
            Paragraph("<b>P1:</b> 'K' is a user-defined hyperparameter indicating the target number of clusters/centroids.<br/><b>P2:</b> Describes mechanism: partitions N points into K distinct groups minimizing within-cluster variance.", table_cell),
            Paragraph("Keywords: <i>number of clusters, centroids, user-specified hyperparameter, within-cluster sum of squares.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q32
        [
            Paragraph("<b>Q32</b><br/>Name three common Hyperparameters in ML.", table_cell_bold),
            Paragraph("<b>P1:</b> Lists 3 valid hyperparameters (e.g. Learning rate, n_estimators, max_depth, C parameter, K in KNN).<br/><b>P2:</b> Associates hyperparameters correctly with their respective algorithms/roles.", table_cell),
            Paragraph("Keywords: <i>learning rate, tree depth (max_depth), number of estimators, regularization C / lambda, K neighbors.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q33
        [
            Paragraph("<b>Q33</b><br/>Define Gradient Descent.", table_cell_bold),
            Paragraph("<b>P1:</b> Definition: First-order iterative optimization algorithm to minimize cost/loss function.<br/><b>P2:</b> Mechanism: Updates parameters in the opposite direction of the gradient scaled by learning rate.", table_cell),
            Paragraph("Keywords: <i>optimization algorithm, cost/loss function minimization, negative gradient, learning rate, theta update.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q34
        [
            Paragraph("<b>Q34</b><br/>Compare three SVM classifiers (margins & boundaries).", table_cell_bold),
            Paragraph("<b>P1:</b> Hard-Margin: Linear boundary, strictly zero training violations allowed (requires linearly separable data).<br/><b>P2:</b> Soft-Margin (linear with slack/C) & Kernel SVM (non-linear decision boundary projected via kernel trick).", table_cell),
            Paragraph("Keywords: <i>hard margin, soft margin, slack variables, non-linear kernel, hyperplane, margin boundary.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],

        # Q35
        [
            Paragraph("<b>Q35</b><br/>Explain RBF Kernel in SVM.", table_cell_bold),
            Paragraph("<b>P1:</b> Maps non-linearly separable data into infinite-dimensional space using similarity/distance from support vectors.<br/><b>P2:</b> Formula/Gamma parameter: K(x, x') = exp(-gamma * ||x - x'||^2), controlling decision boundary curvature.", table_cell),
            Paragraph("Keywords: <i>Gaussian kernel, infinite dimensional space, distance metric, gamma parameter, non-linear separation.</i>", table_cell),
            Paragraph("1.0 M<br/>1.0 M", table_cell)
        ],
    ]

    t_saq = Table(saq_data, colWidths=[120, 185, 167, 40])
    t_saq.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), primary),
        ('BOX', (0,0), (-1,-1), 1, border_color),
        ('INNERGRID', (0,0), (-1,-1), 0.5, border_color),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, light_bg]),
        ('TOPPADDING', (0,0), (-1,-1), 3.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3.5),
        ('LEFTPADDING', (0,0), (-1,-1), 5),
        ('RIGHTPADDING', (0,0), (-1,-1), 5),
    ]))
    story.append(t_saq)

    story.append(Spacer(1, 10))
    story.append(Paragraph("Automated Re-Evaluation Protocol for Data Science", h1_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=primary, spaceAfter=6))
    story.append(Paragraph(
        "<b>Evaluation Strategy:</b> For Multiple Choice Questions (Part I), the system performs exact option character extraction [A-D] and semantic validation. "
        "For Short Answer Questions (Part II), RevalAI matches candidate answers against the <b>Atomic Rubric Predicates</b> using semantic entailment, "
        "verifying that both technical concepts (P1 and P2) are explicitly evidenced before awarding full marks.",
        body_style
    ))

    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"Data Science Rubrics PDF successfully compiled at: {PDF_PATH}")

if __name__ == "__main__":
    build_pdf()
