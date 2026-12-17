# backend/app/services/subjects/registry.py
"""
Subject Plugin & Adapter Registry
=================================
Isolates subject-specific routing hints, disambiguation logic, code-level
checkers, and deterministic equivalence rules from the core pipeline.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from backend.app.services.synonyms import (
    apply_diagram_synonym_rules,
    apply_theory_synonym_rules,
    classify_coffee_scenarios_2d,
    verify_uml_graph_against_rubric,
)


class SubjectAdapter:
    """Base plugin interface used by routing and specialist graders."""

    subject_id: str = "default"

    def get_topic_rules(self, rubric_data: Optional[Dict[str, Any]]) -> List[Tuple[List[str], str, int]]:
        rules: List[Tuple[List[str], str, int]] = []
        if not rubric_data:
            return rules
        for q in rubric_data.get("questions", []):
            qno = str(q.get("question_no", "")).strip()
            if not qno:
                continue
            kws = [str(a).lower() for a in q.get("aliases", []) if len(str(a).strip()) >= 4]
            topic = str(q.get("topic", "")).lower().strip()
            if len(topic) >= 4:
                kws.append(topic)
            if kws:
                rules.append((kws, qno, 7))
        return rules

    def disambiguate_block(self, q_no: str, text_low: str) -> bool:
        """Returns True if `q_no` is allowed for this block, False to veto."""
        return True

    def get_prompt_examples(self, eval_mode: str) -> str:
        return (
            "   - If the student explains the core mechanism accurately in their own valid wording -> mark `\"semantic_match\": \"full\"`.\n"
            "   - If the student uses surface keywords without the core mechanism -> mark `\"semantic_match\": \"partial_superficial\"` (score_fraction <= 0.5).\n"
            "   - If completely off-topic or missing -> `\"wrong_or_missing\"` (0.0)."
        )

    def run_code_checker(
        self,
        checker_name: str,
        pred_id: str,
        transcript: str,
    ) -> Optional[Tuple[float, str]]:
        return None

    def run_theory_post_checks(
        self,
        pred_id: str,
        transcript: str,
        passed: bool,
        final_frac: float,
        kw_ratio: float,
        ev: str,
    ) -> Tuple[float, str, bool]:
        return final_frac, ev, False

    def run_diagram_post_checks(
        self,
        pred_id: str,
        blind_data: Dict[str, Any],
        obs_labels: List[str],
        final_frac: float,
        ev: str,
    ) -> Tuple[float, str, bool]:
        return final_frac, ev, False


class DefaultSubjectAdapter(SubjectAdapter):
    """Generic rubric-only adapter for any newly added JSON subject."""

    subject_id = "default"


class OOMSubjectAdapter(SubjectAdapter):
    """Object Oriented Modelling (23CS5PCOOM) subject plugin."""

    subject_id = "oom"

    OOM_TOPIC_RULES: List[Tuple[List[str], str, int]] = [
        (["guard condition", "guard", "square bracket", "boolean transition", "traffic intersection", "traffic light", "importance of"], "1b", 10),
        (["association class", "qualified association", "qualifier box", "employee-company", "file-accessibleby"], "1a", 10),
        (["book", "author", "page", "library", "cascade deletion"], "2a", 9),
        (["security camera", "standby", "recording", "motiondetected", "motion detected", "monitormotion", "streamvideo", "battery < 5", "battery <5", "turnonlight", "turnofflight"], "2b", 10),
        (["multiple inheritance", "disjoint", "overlapping", "nested generalization", "delegation"], "2c", 9),
        (["signal event", "change event", "time event", "coffee machine", "coffee", "espresso", "brewing", "when(", "after("], "2d", 10),
        (["atm", "dispensing", "verify balance", "cash withdrawal", "open_shutter", "count_cash"], "3a", 10),
        (["vehicle", "icevehicle", "evvehicle", "hev", "phev", "bev", "gascar"], "3b", 10),
        (["telephone", "phonecall", "dial tone", "dialtone", "dialing", "off-hook", "offhook", "on-hook", "onhook", "busy tone", "recorded message", "ringing", "idle tone"], "4a", 10),
        (["university course", "course management", "department", "sections", "sectionteaching", "enrollment", "professor", "student", "<<abstract>> user", "courses", "semester"], "4b", 10),
    ]

    def get_topic_rules(self, rubric_data: Optional[Dict[str, Any]]) -> List[Tuple[List[str], str, int]]:
        return list(self.OOM_TOPIC_RULES) + super().get_topic_rules(rubric_data)

    def disambiguate_block(self, q_no: str, text_low: str) -> bool:
        if q_no == "1b" and any(k in text_low for k in ("security camera", "standby", "recording", "coffee", "low bean", "11 pm", "self clean", "brewing", "dispensing")):
            return False
        if q_no == "2d" and any(cam in text_low for cam in ("security camera", "standby", "recording", "motion")):
            return False
        if q_no == "2c" and any(veh in text_low for veh in ("vehicle", "icevehicle", "evvehicle", "hev", "phev")):
            return False
        if q_no == "4b" and ("association class" in text_low or "qualified" in text_low or "college" in text_low):
            return False
        return True

    def get_prompt_examples(self, eval_mode: str) -> str:
        return (
            "   - If the student explains the core mechanism in their own valid wording (e.g. \"degrades/reduces multiplicity from many to one/1..1\" with a qualifier example like `Bank [account_no] - Bank Account`) -> mark `\"semantic_match\": \"full\"`.\n"
            "   - If the student uses rough keywords without the core mechanism from the benchmark (e.g. \"association class is a class associated to two classes\" without attributes / dashed line) -> mark `\"semantic_match\": \"partial_superficial\"` (score_fraction <= 0.5).\n"
            "   - If a drawn UML diagram shows rough notation (e.g. square box without domain attributes, or hollow diamond for composition), give proportional partial credit (`partial_superficial` / 0.5–0.75).\n"
            "   - If completely off-topic -> `\"wrong_or_missing\"` (0.0).\n"
            "3. In UML multiplicities, `*`, `0..*`, and `1..*`/`1..N` all mean \"many\"; \"dotted line\" = \"dashed line\"."
        )

    def run_code_checker(
        self,
        checker_name: str,
        pred_id: str,
        transcript: str,
    ) -> Optional[Tuple[float, str]]:
        if checker_name == "oom_2d_coffee" and pred_id in ("P_2d_scenarios_ac", "P_2d_scenarios_df"):
            coffee = classify_coffee_scenarios_2d(transcript)
            prefix = "ac" if pred_id == "P_2d_scenarios_ac" else "df"
            if coffee[f"{prefix}_found"] >= 2:
                correct_n = coffee[f"{prefix}_correct"]
                return round(correct_n / 3.0, 2), (
                    f"Code-verified {prefix} scenarios: {correct_n}/3 matched key ({coffee['parsed']})"
                )
        return None

    def run_theory_post_checks(
        self,
        pred_id: str,
        transcript: str,
        passed: bool,
        final_frac: float,
        kw_ratio: float,
        ev: str,
    ) -> Tuple[float, str, bool]:
        if kw_ratio <= 0.0:
            return final_frac, ev, False
        _, ev_syn, boosted = apply_theory_synonym_rules(pred_id, transcript, passed, ev)
        if boosted:
            return max(final_frac, min(0.85, kw_ratio)), ev_syn, True
        return final_frac, ev, False

    def run_diagram_post_checks(
        self,
        pred_id: str,
        blind_data: Dict[str, Any],
        obs_labels: List[str],
        final_frac: float,
        ev: str,
    ) -> Tuple[float, str, bool]:
        graph_res = verify_uml_graph_against_rubric(pred_id, blind_data)
        if graph_res is not None:
            g_frac, g_ev, g_boost = graph_res
            if g_frac > final_frac:
                return g_frac, f"{ev} {g_ev}".strip(), g_boost
            return final_frac, f"{ev} {g_ev}".strip(), False
        return_bus = bool(blind_data.get("return_paths_to_idle"))
        return apply_diagram_synonym_rules(
            pred_id, obs_labels, final_frac, ev, return_bus_detected=return_bus, blind_data=blind_data
        )


class AAMSubjectAdapter(SubjectAdapter):
    """Advanced Algorithms (23CS5PEAAM) subject plugin."""

    subject_id = "aam"

    AAM_TOPIC_RULES: List[Tuple[List[str], str, int]] = [
        (["characteristics of dp", "greedy vs", "greedy approach", "overlapping subproblem", "local choice"], "1a", 10),
        (["top down", "top-down", "bottom up", "bottom-up", "memoization", "tabulation", "fibonacci"], "1b", 10),
        (["residual graph", "equivalent graph", "residual path", "0/15", "7/12", "c->s"], "2a", 10),
        (["bipartite", "super source", "super sink", "s1", "p1", "p2", "p3", "p4", "matching"], "2b", 10),
        (["egg drop", "eggfloor", "prototype phone", "5 floors"], "2c", 10),
        (["rod cutting", "rod-cutting", "maximum revenue", "dp[top]", "dp[n-i]", "15"], "2d", 10),
        (["matrix chain", "matrix-chain", "parenthesization", "scalar multiplications", "10x20", "30000", "30,000"], "3a", 10),
        (["edit distance", "intention", "execution", "minimum steps", "minimum number of operations"], "3b", 10),
        (["ford-fulkerson", "ford fulkerson", "min-cut", "min cut", "emergency communication", "max flow = 14"], "4a", 10),
        (["longest increasing subsequence", "strictly increases", "lis[i]", "10, 22, 9, 33"], "4b", 10),
    ]

    def get_topic_rules(self, rubric_data: Optional[Dict[str, Any]]) -> List[Tuple[List[str], str, int]]:
        return list(self.AAM_TOPIC_RULES) + super().get_topic_rules(rubric_data)

    def disambiguate_block(self, q_no: str, text_low: str) -> bool:
        if q_no == "1a" and ("top down" in text_low or "top-down" in text_low or "fibonacci" in text_low):
            return False
        if q_no == "2a" and ("bipartite" in text_low or "super source" in text_low or "min-cut" in text_low or "min cut" in text_low):
            return False
        if q_no == "4a" and ("bipartite" in text_low or "residual graph" in text_low):
            return False
        return True

    @staticmethod
    def _flatten_blind_text(blind_data: Dict[str, Any]) -> str:
        parts = [
            " ".join(str(x) for x in blind_data.get("final_answers", [])),
            " ".join(str(x) for x in blind_data.get("complexity", [])),
            " ".join(str(x) for x in blind_data.get("recurrence_and_algorithm", [])),
            " ".join(str(x) for x in blind_data.get("paths_or_matchings", [])),
            " ".join(str(x) for x in blind_data.get("computed_totals", [])),
            " ".join(str(x) for x in blind_data.get("observed_labels", [])),
            str(blind_data.get("summary") or ""),
        ]
        for t in blind_data.get("tables", []):
            if isinstance(t, dict):
                parts.append(str(t))
        return re.sub(r"\s+", " ", " ".join(parts)).lower()

    def run_diagram_post_checks(
        self,
        pred_id: str,
        blind_data: Dict[str, Any],
        obs_labels: List[str],
        final_frac: float,
        ev: str,
    ) -> Tuple[float, str, bool]:
        flat = self._flatten_blind_text(blind_data)
        compact = re.sub(r"[\s,]+", "", flat)

        # Strict guard: never award graph/table predicate marks if student did not draw one
        if pred_id in ("P_2a_residual_nodes_edges", "P_2a_residual_weights", "P_2b_flow_graph"):
            if not blind_data.get("nodes") and not blind_data.get("edges"):
                return 0.0, f"{ev} [No graph drawn -> 0 marks]", False

        if pred_id in ("P_2c_dp_table_answer", "P_2d_dp_table_trace", "P_3a_m_table", "P_3a_s_table", "P_3b_dp_table"):
            if not blind_data.get("tables"):
                return 0.0, f"{ev} [No DP table extracted -> 0 marks]", False

        if pred_id in ("P_2c_algorithm", "P_2d_algorithm", "P_3a_algorithm", "P_3b_algorithm", "P_4a_algorithm", "P_4b_algorithm"):
            algo = blind_data.get("recurrence_and_algorithm") or blind_data.get("algorithm_or_steps") or []
            algo_txt = " ".join(str(x).lower() for x in algo)
            has_algo_structure = any(
                k in algo_txt or k in flat
                for k in ("for ", "while ", "step ", "step1", "step 1", "if ", "return ", "int ", "create ", "initialize", "initialise")
            )
            if not algo or not has_algo_structure:
                return 0.0, f"{ev} [No algorithm/pseudocode/loops written -> 0 marks]", False

        # Deterministic normalization boosts when blind extract contains exact scheme answers
        if pred_id == "P_3a_answer_complexity":
            has_cost = "30000" in compact
            has_paren = "a1" in compact and "a2" in compact and "a3" in compact and "a4" in compact
            has_tc = bool(re.search(r"o\s*\(\s*n\s*(\^|\*\*|³)?\s*3\s*\)", flat))
            score = (0.35 if has_cost else 0.0) + (0.35 if has_paren else 0.0) + (0.30 if has_tc else 0.0)
            if score > final_frac:
                return round(score, 2), f"{ev} [AAM Verified: cost={has_cost}, paren={has_paren}, O(n^3)={has_tc}]", True

        if pred_id == "P_4b_complexity":
            if re.search(r"o\s*\(\s*n\s*(\^|\*\*|²)?\s*2\s*\)", flat):
                return max(final_frac, 1.0), f"{ev} [AAM Verified: O(n^2)]", True

        if pred_id == "P_2d_optimal_cuts" and "15" in flat and ("2" in flat or "three" in flat):
            return max(final_frac, 1.0), f"{ev} [AAM Verified: max=15, cut length 2]", True

        if pred_id == "P_3b_operations" and ("5" in flat or "five" in flat):
            return max(final_frac, 0.5), f"{ev} [AAM Verified: min operations=5]", True

        return final_frac, ev, False


class DEVSubjectAdapter(SubjectAdapter):
    """Data Exploration and Visualization (23CS5PCDEV) subject plugin."""

    subject_id = "dev"

    DEV_TOPIC_RULES: List[Tuple[List[str], str, int]] = [
        (["exploratory data analysis", "classical data analysis", "prior distribution", "model is introduced"], "1a", 10),
        (["nominal", "ordinal", "interval", "ratio", "levels of measurement"], "1b", 10),
        (["employee id", "performance rating", "educational qualification", "work hours"], "2a", 10),
        (["df1", "df2", "inner join", "left outer", "right outer", "full outer", "pd.concat"], "2b", 10),
        (["ffill", "bfill", "stack()", "unstack()", "forward fill", "backward fill"], "2c", 10),
        (["pd.cut", "pd.qcut", "equal-width", "equal-frequency", "120, 122"], "3a", 10),
        (["absenteeism", "study_hours", "isnull().sum()", "dropna"], "3b", 10),
        (["duplicated()", "drop_duplicates", "bengaluru", "order_id", "98000"], "4a", 10),
        (["medical researcher", "meteorologist", "e-commerce", "manufacturer", "spam filter"], "4b", 10),
    ]

    def get_topic_rules(self, rubric_data: Optional[Dict[str, Any]]) -> List[Tuple[List[str], str, int]]:
        return list(self.DEV_TOPIC_RULES) + super().get_topic_rules(rubric_data)


_ADAPTERS: Dict[str, SubjectAdapter] = {
    "oom": OOMSubjectAdapter(),
    "aam": AAMSubjectAdapter(),
    "dev": DEVSubjectAdapter(),
}


def get_subject_adapter(subject_id: str) -> SubjectAdapter:
    sid = (subject_id or "").strip().lower()
    if sid in _ADAPTERS:
        return _ADAPTERS[sid]
    return DefaultSubjectAdapter()
