from app.agents.llm_agent import LLMAgent
from app.core.reliability_helper import ReliabilityHelper


def test_quality_score_missingness_formula():
    # 100 rows, 10 columns => 1000 cells; 100 missing => 10% => deduction = min(25, 10 * 0.5) = 5
    schema = [{"column_name": f"c{i}", "semantic_type": "numeric"} for i in range(10)]
    eda = {
        "quality": {
            "total_rows": 100,
            "missing_values": {"c0": 100},
            "duplicate_rows": 0,
            "empty_columns": [],
            "constant_columns": [],
        },
        "numeric_stats": {},
        "correlations": {},
        "categorical_stats": {},
        "hypothesis_tests": [],
    }
    agent = LLMAgent(schema, eda, {"potential_targets": []})
    res = agent._calculate_quality_score()
    assert res["score"] == 95


def test_reliability_helper_thresholds():
    r1 = ReliabilityHelper.assess(1)
    assert r1.level == "UNRELIABLE" and not r1.can_model and r1.requires_caution()

    r3 = ReliabilityHelper.assess(3)
    assert r3.level == "VERY_LIMITED" and not r3.can_model and r3.requires_caution()

    r50 = ReliabilityHelper.assess(50)
    assert r50.level == "STANDARD" and r50.is_reliable() and r50.can_model
