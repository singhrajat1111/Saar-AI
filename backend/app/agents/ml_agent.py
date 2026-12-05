import structlog
from typing import Dict, Any
import pandas as pd
import numpy as np
from app.core.reliability_helper import ReliabilityHelper
from app.agents.ml_targets import rank_targets, feature_columns

logger = structlog.get_logger()

_MODELS_BY_TASK = {
    "Classification": ["Logistic Regression", "Random Forest Classifier", "LightGBM"],
    "Regression": ["Linear Regression", "Random Forest Regressor", "XGBoost"],
}

class MLAgent:
    """
    Agent responsible for recommending suitable Machine Learning models
    based on the dataset schema and EDA statistics.
    Does NOT train the model yet, just identifies the best ML approaches.
    """
    
    def __init__(self, schema_data: Dict[str, Any], eda_data: Dict[str, Any]):
        self.schema = schema_data
        self.eda = eda_data

    def execute(self) -> Dict[str, Any]:
        logger.info("ml_agent_start")
        
        try:
            recommendations = []
            features = []
            potential_targets = []
            
            # Retrieve rows from eda_data
            total_rows = self.eda.get("quality", {}).get("total_rows", 0)
            assessment = ReliabilityHelper.assess(total_rows)

            schema_list = self.schema.get("schema", [])
            potential_targets = rank_targets(schema_list, total_rows, top=3)
            for t in potential_targets:
                t["suggested_models"] = _MODELS_BY_TASK.get(t["task"], [])

            if not assessment.can_model:
                action_str = " ".join(f"{i+1}) {action}" for i, action in enumerate(assessment.recommended_actions))
                reasoning = (
                    "Modeling is not recommended due to dataset limitations. "
                    "This dataset does not contain sufficient statistical reliability for predictive modeling. "
                    f"Limitations: {assessment.explanation} Recommended action: {action_str}"
                )
                recommendations = [{
                    "task": "Data Collection / Sample Expansion Required",
                    "suggested_models": [],
                    "reasoning": reasoning
                }]
                potential_targets = []
                features = feature_columns(schema_list, total_rows)
            else:
                target_cols = {t["column"] for t in potential_targets}
                features = feature_columns(schema_list, total_rows, exclude=target_cols)
                if not potential_targets:
                    recommendations.append({
                        "task": "Clustering / Unsupervised Learning",
                        "suggested_models": ["K-Means", "DBSCAN", "PCA"],
                        "reasoning": "No obvious target variable detected. Clustering can help find hidden segments."
                    })
                 
            logger.info("ml_agent_success")
            return {
                "status": "success",
                "potential_features": features,
                "potential_targets": potential_targets,
                "unsupervised_recommendations": recommendations if not potential_targets or not assessment.can_model else []
            }
        except Exception as e:
            logger.error("ml_agent_error", error=str(e))
            return {"status": "failed", "reason": "ML recommendation step failed"}
