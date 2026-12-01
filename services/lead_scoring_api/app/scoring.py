from shared.lead_scoring.engine import calculate_score as evaluate
from app.schemas import LeadScoringRequest, LeadScoringResponse


def calculate_score(features: LeadScoringRequest, *, rules=None) -> LeadScoringResponse:
    # Same engine, same identifier as the local backend; calculation_backend tells them apart.
    return LeadScoringResponse(**evaluate(features.model_dump(), rules=rules))
