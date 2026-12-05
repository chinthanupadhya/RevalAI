import matplotlib.pyplot as plt
import matplotlib.patches as patches

def create_high_level_diagram():
    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=300)
    fig.patch.set_facecolor("#FAF9F6")
    ax.set_facecolor("#FAF9F6")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    # Title Banner
    ax.text(50, 96, "RevalAI: High-Level System Architecture (Data Science Examination)",
            fontsize=12, fontweight="bold", ha="center", va="center", color="#1C1917", family="sans-serif")
    ax.text(50, 92, "Cascaded Dual-Model Cross-Evaluation & Senior Arbitrator Framework",
            fontsize=9, fontstyle="italic", ha="center", va="center", color="#57534E", family="sans-serif")

    # Helper function to draw rounded boxes
    def draw_box(x, y, w, h, title, subtitle, bullets, bg_color, border_color, title_color="#1C1917"):
        # Shadow
        rect_s = patches.FancyBboxPatch((x+0.4, y-0.4), w, h, boxstyle="round,pad=0.5,rounding_size=1.5",
                                       facecolor="#E5E0D8", edgecolor="none", zorder=1)
        ax.add_patch(rect_s)
        # Main box
        rect = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.5,rounding_size=1.5",
                                      facecolor=bg_color, edgecolor=border_color, linewidth=1.4, zorder=2)
        ax.add_patch(rect)
        # Title
        ax.text(x + w/2, y + h - 2.8, title, fontsize=8.5, fontweight="bold", ha="center", va="top",
                color=title_color, family="sans-serif", zorder=3)
        if subtitle:
            ax.text(x + w/2, y + h - 5.5, subtitle, fontsize=7, fontstyle="italic", ha="center", va="top",
                    color="#57534E", family="sans-serif", zorder=3)
        # Bullets
        start_y = y + h - (8.5 if subtitle else 6.0)
        for i, b in enumerate(bullets):
            ax.text(x + 1.2, start_y - (i * 3.3), f"• {b}", fontsize=6.8, ha="left", va="top",
                    color="#292524", family="sans-serif", zorder=3)

    # 1. Input & Ingestion (Left Column)
    draw_box(2, 52, 22, 34, "1. Ingestion & Vision Scribe", "Multimodal Preprocessing",
             ["High-Res PDF Digitization (300 DPI)",
              "Visual Transcription Engine",
              "Teacher Red-Ink Suppression",
              "USN & Student Roster Alignment"],
             "#EFF6FF", "#93C5FD", "#1E40AF")

    draw_box(2, 10, 22, 36, "2. Structural Segmentation", "Question Demarcation",
             ["Front-Sheet Metadata Parsing",
              "Any-Order Answer Recognition",
              "Question Boundary Splitting",
              "Yields Q1–Q35 Text & Page Crops"],
             "#F0FDF4", "#86EFAC", "#166534")

    # 2. Fast-Path Filter (Middle-Left)
    draw_box(28, 56, 21, 30, "3. Fast-Path Determinism", "Zero-Latency Routing",
             ["Blank / Unanswered Detector",
              "  → Fast 0.0 Marks (No LLM Call)",
              "MCQ Ground-Truth Matching",
              "  → Binary 1.0 / 0.0 Mark Award"],
             "#ECFDF5", "#6EE7B7", "#065F46")

    # 3. Dual-Model Evaluation Tier (Center)
    draw_box(28, 10, 42, 38, "4. Dual-Model Cross-Evaluation Pipeline", "Blind Parallel Assessment on Atomic Rubrics",
             ["Evaluator A (Primary Pass: gpt-4o-mini): Strict JSON atomic predicate scoring",
              "Evaluator B (Blind Secondary Pass: gpt-4o): Independent evaluation, zero bias",
              "Atomic Rubric Breakdown: Concept mechanism, formula, semantic equivalence",
              "Line-Level Evidence Extraction: Quotes exact student answer text per predicate"],
             "#FAF5FF", "#D8B4FE", "#581C87")

    # 4. Discrepancy Matrix & Arbitrator (Middle-Right)
    draw_box(53, 56, 44, 30, "5. Discrepancy Matrix & Senior Arbitrator", "Formal Academic Conflict Resolution",
             ["Cross-Model Discrepancy Metric: D(Q) = Σ w_k · |V_A(P_k) - V_B(P_k)|",
              "If Agreement (D=0): Certified as 'dual_pass_certified'",
              "If Conflict (D>0): Escalates contested predicates to Senior Arbitrator (gpt-4o)",
              "Institutional Precedence Rules: Awards credit for valid conceptual understanding"],
             "#FFFBEB", "#FCD34D", "#92400E")

    # 5. Teacher Audit & Dashboard (Right)
    draw_box(74, 10, 23, 38, "6. Audit & Examiner UI", "Human-in-the-Loop Moderation",
             ["Mark Gap Auditing (|Δ| ≥ 2.0 M)",
              "Low OCR Confidence Flagging",
              "Split-Pane Script Inspection",
              "Teacher Discrepancy Overrides",
              "Printable Audit Certificates"],
             "#FDF2F8", "#F472B6", "#9D174D")

    # Connectors / Arrows
    def draw_arrow(x1, y1, x2, y2, label=""):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle="->", color="#4F46E5", lw=1.6, mutation_scale=12), zorder=4)
        if label:
            mx, my = (x1 + x2)/2, (y1 + y2)/2
            ax.text(mx, my + 1.2, label, fontsize=6.5, fontweight="bold", ha="center", va="bottom",
                    color="#4338CA", backgroundcolor="#FAF9F6", zorder=5)

    draw_arrow(24, 69, 28, 69, "Pass-Through")
    draw_arrow(13, 52, 13, 46, "Pages")
    draw_arrow(24, 28, 28, 28, "Q1–Q35")
    draw_arrow(38.5, 56, 38.5, 48, "Complex Qs")
    draw_arrow(49, 29, 53, 62, "Scored Predicates")
    draw_arrow(70, 29, 74, 29, "Final Scores")
    draw_arrow(75, 56, 85, 48, "Binding Verdict")

    plt.tight_layout()
    plt.savefig("high_level_design.png", dpi=300, bbox_inches="tight")
    plt.close()
    print("[Asset] Successfully generated high_level_design.png")

def create_detailed_design_diagram():
    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=300)
    fig.patch.set_facecolor("#FAF9F6")
    ax.set_facecolor("#FAF9F6")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    # Title Banner
    ax.text(50, 96, "RevalAI: Detailed Evaluation Sequence & Dataflow",
            fontsize=12, fontweight="bold", ha="center", va="center", color="#1C1917", family="sans-serif")
    ax.text(50, 92, "Atomic Predicate Decomposition, Dual-Pass Verification & Arbitration Protocol",
            fontsize=9, fontstyle="italic", ha="center", va="center", color="#57534E", family="sans-serif")

    # Step cards in a sequence
    steps = [
        ("Step 1: Ingestion & Fast-Path",
         ["Student PDF Upload", "Extract Front-Sheet USN", "Check Blank: Award 0 M", "Deterministic MCQ Check"],
         "#EFF6FF", "#93C5FD", "#1E40AF"),
        ("Step 2: Rubric Predicates",
         ["Load Topic Rubric JSON", "Decompose to Predicates", "Assign Weights Σ w_k = M_max", "Format Line-Numbered Text"],
         "#F0FDF4", "#86EFAC", "#166534"),
        ("Step 3: Primary Pass (Model A)",
         ["Execute gpt-4o-mini", "Strict JSON Enforcement", "Evaluate Predicates (P_A)", "Extract Evidence Snippets"],
         "#FAF5FF", "#D8B4FE", "#581C87"),
        ("Step 4: Blind Pass (Model B)",
         ["Execute gpt-4o Blind Pass", "Zero Knowledge of Model A", "Independent Scoring (P_B)", "Prevent Single-Model Drift"],
         "#FDF4FF", "#F0ABFC", "#701A75"),
        ("Step 5: Conflict Arbitration",
         ["Compute |V_A(P_k) - V_B(P_k)|", "If Disputed: Call Arbitrator", "Senior gpt-4o Rulings", "Apply Precedence Rules"],
         "#FFFBEB", "#FCD34D", "#92400E"),
        ("Step 6: Mark Audit & Review",
         ["Calculate Mark Gap |Δ|", "Flag If |Δ| ≥ 2.0 Marks", "Render Interactive UI", "Teacher Audit Certificate"],
         "#FFF1F2", "#FDA4AF", "#9F1239"),
    ]

    # Two rows of 3 cards
    card_w = 29
    card_h = 34
    # S-curve coordinates:
    # Row 1 (Left to Right): Step 1 (3, 49) -> Step 2 (35.5, 49) -> Step 3 (68, 49)
    # Row 2 (Right to Left): Step 4 (68, 7) <- Step 5 (35.5, 7) <- Step 6 (3, 7)
    coords = [
        (3, 49), (35.5, 49), (68, 49),
        (68, 7), (35.5, 7), (3, 7)
    ]

    for idx, (title, bullets, bg, border, t_color) in enumerate(steps):
        x, y = coords[idx]
        # Shadow
        rect_s = patches.FancyBboxPatch((x+0.4, y-0.4), card_w, card_h, boxstyle="round,pad=0.5,rounding_size=1.5",
                                       facecolor="#E5E0D8", edgecolor="none", zorder=1)
        ax.add_patch(rect_s)
        # Main box
        rect = patches.FancyBboxPatch((x, y), card_w, card_h, boxstyle="round,pad=0.5,rounding_size=1.5",
                                      facecolor=bg, edgecolor=border, linewidth=1.4, zorder=2)
        ax.add_patch(rect)
        # Title
        ax.text(x + card_w/2, y + card_h - 3.2, title, fontsize=8.5, fontweight="bold", ha="center", va="top",
                color=t_color, family="sans-serif", zorder=3)
        # Bullets
        for b_idx, b in enumerate(bullets):
            ax.text(x + 1.8, y + card_h - 8.0 - (b_idx * 5.2), f"• {b}", fontsize=7.2, ha="left", va="top",
                    color="#292524", family="sans-serif", zorder=3)

    # Sequence Arrows
    def draw_seq_arrow(x1, y1, x2, y2, label=""):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle="->", color="#4338CA", lw=2.0, mutation_scale=14), zorder=4)
        if label:
            mx, my = (x1 + x2)/2, (y1 + y2)/2
            ax.text(mx, my, label, fontsize=6.8, fontweight="bold", ha="center", va="center",
                    color="#4338CA", backgroundcolor="#FAF9F6", zorder=5)

    # Row 1: 1 -> 2 -> 3
    draw_seq_arrow(32, 66, 35.5, 66)
    draw_seq_arrow(64.5, 66, 68, 66)
    # Downward: 3 -> 4
    draw_seq_arrow(82.5, 49, 82.5, 41, "Blind Pass")
    # Row 2: 4 -> 5 -> 6
    draw_seq_arrow(68, 24, 64.5, 24)
    draw_seq_arrow(35.5, 24, 32, 24)

    plt.tight_layout()
    plt.savefig("detailed_design.png", dpi=300, bbox_inches="tight")
    plt.close()
    print("[Asset] Successfully generated detailed_design.png")

if __name__ == "__main__":
    create_high_level_diagram()
    create_detailed_design_diagram()
