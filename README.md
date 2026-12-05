# RevalAI Backend

**Automated Answer Script Re-Evaluation Using Vision-Language Models**  
*UG CSE 5th Semester Mini Project | B.M.S. College of Engineering*

---

## Architecture Overview

```text
RevalAI/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI Application & CORS configuration
│   │   ├── config.py               # Paths, threshold settings, auto-purge rules
│   │   ├── schemas/
│   │   │   └── submission.py       # Pydantic schemas (Section 6 JSON schema)
│   │   ├── rubrics/                # Pre-stored digital rubrics (VTU Scheme)
│   │   │   ├── java.json
│   │   │   ├── c_programming.json
│   │   │   └── python.json
│   │   ├── services/
│   │   │   ├── line_separator.py   # Horizontal projection profile line slicer
│   │   │   ├── ocr_engine.py       # TrOCR inference & token confidence scoring (Item 9.2)
│   │   │   ├── question_segmenter.py # Splits page text into question-wise blocks
│   │   │   ├── frontsheet_parser.py # Extracts teacher's awarded marks
│   │   │   ├── grading_engine.py   # Stage 2: Rubric-grounded LLM evaluator & flagging
│   │   │   └── pipeline_worker.py  # Background async runner with auto-image purge
│   │   └── routers/
│   │       ├── subjects.py         # /api/subjects endpoints
│   │       └── submissions.py      # /api/submissions endpoints
├── models/
│   ├── fine_tuning/
│   │   ├── RevalAI_TrOCR_FineTuning_Kaggle.ipynb # Kaggle training notebook (Option D)
│   │   └── kaggle_trocr_finetuning.py
│   └── checkpoints/                # Place unzipped finetuned_trocr_model here
└── storage/                        # Temporary staging folder (auto-purged)
```

---

## Running the Backend

Start the FastAPI development server:

```bash
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive Swagger API Documentation is available at:
👉 **`http://localhost:8000/docs`**

---

## API Endpoints Implemented (Section 8)

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/subjects` | List available subjects (C, Java, Python) |
| `GET` | `/api/subjects/{id}/questions` | Get question structures and official rubrics |
| `POST` | `/api/submissions` | Create a new re-evaluation session |
| `POST` | `/api/submissions/{id}/images` | Upload answer script pages (multipart) |
| `POST` | `/api/submissions/{id}/front-sheet` | Upload teacher's marks table image |
| `POST` | `/api/submissions/{id}/process` | Trigger async OCR + Rubric Grading job |
| `GET` | `/api/submissions/{id}/status` | Poll stage progress (`ocr_in_progress`, etc.) |
| `GET` | `/api/submissions/{id}/results` | Full grading report with suggested marks & flags |
| `GET` | `/api/submissions/{id}/results/{q_no}` | Drill-down single question with highlighted evidence |
| `POST` | `/api/submissions/{id}/results/{q_no}/review` | Teacher's final accept/override action |
| `DELETE` | `/api/submissions/{id}` | Purge submission files from local disk |

---

## How to Plug in Your Fine-Tuned Kaggle Model

When your Kaggle training completes and you download `finetuned_trocr_model.zip`:
1. Unzip the archive into:
   ```text
   RevalAI/models/checkpoints/finetuned_trocr_exam_model/
   ```
2. The backend (`ocr_engine.py`) automatically detects the folder and switches from the base model to your fine-tuned weights with **zero code changes**!
