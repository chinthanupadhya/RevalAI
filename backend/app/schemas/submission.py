# backend/app/schemas/submission.py
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

# ------------------------------------------------------------------------------
# Per-Question Output Schema (Section 6 of System Design Document)
# ------------------------------------------------------------------------------
class HighlightedMatch(BaseModel):
    text_span: str = Field(..., description="Student answer code/text snippet")
    rubric_point: str = Field(..., description="Rubric criterion satisfied")
    status: str = Field(default="correct", description="Status e.g. correct")

class HighlightedGap(BaseModel):
    expected_concept: str = Field(..., description="Concept or code construct missing")
    status: str = Field(default="missing_or_incorrect", description="Status")

class QuestionResult(BaseModel):
    question_no: str
    subject: str = "Object Oriented Modelling"
    max_marks: float
    original_marks: float = 0.0
    suggested_marks: float = 0.0
    flag: str = "no_recheck_needed"  # "recheck_recommended", "no_recheck_needed", "low_ocr_confidence_review", "diagram_discrepancy_flagged"
    transcribed_answer: str = ""
    ocr_confidence: float = 1.0  # OCR certainty score (Item 9.2)
    highlighted_matches: List[HighlightedMatch] = []
    highlighted_gaps: List[HighlightedGap] = []
    justification: str = ""
    teacher_final_marks: Optional[float] = None
    teacher_override_reason: Optional[str] = None
    # Industry-Grade Cascade & Symbolic Fields
    atomic_breakdown: Optional[List[Dict[str, Any]]] = None
    compiler_diagnostics: Optional[Dict[str, Any]] = None
    evaluation_stage: Optional[str] = "primary" # "primary", "dual_pass_certified", "arbitrated", "teacher_review"
    discrepancy_score: Optional[float] = 0.0
    arbitration_note: Optional[str] = None
    correct_model_answer: Optional[str] = None
    verification_status: Optional[str] = None
    reasoning: Optional[str] = None
    needs_review: Optional[bool] = False
    review_reasons: Optional[List[str]] = None
    page_numbers: Optional[List[int]] = None
    page_files: Optional[List[str]] = None
    mapping_confidence: Optional[float] = None
    mapping_evidence: Optional[str] = None
    deductions_summary: Optional[str] = None
    is_extra: Optional[bool] = None

    class Config:
        extra = "ignore"

class SubmissionResultReport(BaseModel):
    submission_id: str
    student_name: str
    usn: str
    subject: str
    semester: int
    original_total: float
    suggested_total: float
    final_total: Optional[float] = None
    recheck_recommended_count: int
    questions: List[QuestionResult]
    max_total_marks: Optional[float] = None
    page_mapping_table: Optional[List[Dict[str, Any]]] = None
    human_review_questions: Optional[List[Dict[str, Any]]] = None
    validation_summary: Optional[Dict[str, Any]] = None
    aam_strict_report: Optional[Dict[str, Any]] = None
    dev_strict_report: Optional[Dict[str, Any]] = None
    cost_summary: Optional[Dict[str, Any]] = None
    # Set when graded marks collapse vs teacher marks (signature of grading
    # against the wrong subject's rubric) so the UI can warn loudly.
    subject_mismatch_suspected: bool = False

# ------------------------------------------------------------------------------
# API Request / Response Schemas (Section 8 of System Design Document)
# ------------------------------------------------------------------------------
class SubmissionCreateRequest(BaseModel):
    student_name: str
    usn: str
    subject: str  # "C", "Java", "Python"
    semester: int = 5
    original_total: Optional[float] = None

class SubmissionStatusResponse(BaseModel):
    submission_id: str
    status: str  # "queued", "ocr_in_progress", "grading_in_progress", "completed", "failed"
    progress_message: str
    current_page: int = 0
    total_pages: int = 0

class TeacherReviewRequest(BaseModel):
    final_marks: float
    override_reason: Optional[str] = None
    action: str = "accept"  # "accept" or "override"

class SubjectQuestionStructure(BaseModel):
    question_no: str
    max_marks: float
    topic: str
    rubric_points: List[Dict[str, Any]]
