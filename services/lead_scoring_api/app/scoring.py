from shared.lead_scoring.engine import calculate_score as evaluate
from app.schemas import LeadScoringRequest, LeadScoringResponse


def calculate_score(features: LeadScoringRequest, *, rules=None) -> LeadScoringResponse:
    result = evaluate(features.model_dump(), rules=rules)
    # Preserve the existing v1 API identifier; rules version/hash identify the algorithm.
    result['model_name'] = 'rule_based_fastapi_scoring'
    return LeadScoringResponse(**result)
