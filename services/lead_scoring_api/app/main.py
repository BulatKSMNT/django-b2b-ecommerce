import hmac
import logging
import os
from contextlib import asynccontextmanager
from time import monotonic
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from shared.lead_scoring.engine import load_rules
from shared.lead_scoring.validation import ScoringValidationError
from app.schemas import HealthResponse, LeadScoringRequest, LeadScoringResponse
from app.scoring import calculate_score

logger = logging.getLogger('uvicorn.error')


@asynccontextmanager
async def lifespan(app):
    token = os.getenv('SCORING_API_TOKEN', '')
    if not token:
        raise RuntimeError('SCORING_API_TOKEN must be configured')
    app.state.token = token
    app.state.rules = load_rules()
    yield


app = FastAPI(title='Lead Scoring API', description='Versioned rule-based B2B lead scoring.', version='1.1.0', lifespan=lifespan)


def authorize(request: Request, authorization: str = Header(default='')):
    expected = getattr(request.app.state, 'token', '')
    if not expected or not hmac.compare_digest(authorization.encode(), ('Bearer ' + expected).encode()):
        raise HTTPException(status_code=401, detail='Service authentication required', headers={'WWW-Authenticate': 'Bearer'})


@app.get('/health', response_model=HealthResponse, tags=['health'])
async def health_check(request: Request):
    rules = getattr(request.app.state, 'rules', None)
    if rules is None:
        raise HTTPException(status_code=503, detail='Scoring configuration is not ready')
    return HealthResponse(status='ok', service='lead_scoring_api', model_version=rules[0]['version'], rules_hash=rules[1])


@app.post('/api/v1/score', response_model=LeadScoringResponse, tags=['scoring'], dependencies=[Depends(authorize)])
def score_lead(payload: LeadScoringRequest, request: Request):
    started = monotonic()
    try:
        request_id = str(UUID(request.headers.get('X-Request-ID', '')))
    except ValueError:
        request_id = str(uuid4())
    try:
        result = calculate_score(payload, rules=request.app.state.rules)
    except ScoringValidationError:
        raise HTTPException(status_code=422, detail='Invalid scoring features')
    logger.info('scoring request=%s version=%s duration_ms=%.1f', request_id, result.model_version, (monotonic() - started) * 1000)
    return result
