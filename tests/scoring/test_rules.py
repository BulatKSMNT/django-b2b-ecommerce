import copy
import json
import random

import pytest
from shared.lead_scoring.engine import calculate_score, load_rules, validate_rules
from shared.lead_scoring.validation import FEATURE_TYPES, ScoringValidationError, validate_result
from app.schemas import LeadScoringRequest
from app.scoring import calculate_score as fast_score


def features(**values):
    result = {key: 'contact' if kind is str else False if kind is bool else 0 for key, kind in FEATURE_TYPES.items()}
    return {**result, **values}


def test_known_scores_and_explanations():
    assert calculate_score(features())['score'] == 8
    result = calculate_score(features(source='cart', items_count=1, total_quantity=2, total_amount=10000))
    assert result['score'] == 42 and result['priority'] == 'medium'
    assert [r['code'] for r in result['explanation']] == ['source_cart', 'single_item', 'small_quantity', 'low_amount']


def test_tiers_do_not_add_lower_tiers_and_cap_at_100():
    result = calculate_score(features(source='cart', items_count=5, total_quantity=10, total_amount=200000, has_profile=True, comment_length=150, cart_adds_7d=3, product_views_7d=8))
    assert result['score'] == 100
    codes = [r['code'] for r in result['explanation']]
    assert 'many_items' in codes and 'single_item' not in codes
    assert 'high_amount' in codes and 'low_amount' not in codes


def test_local_and_fastapi_adapters_match_500_cases():
    rng = random.Random(42)
    for _ in range(500):
        f = {key: rng.choice(['contact','cart','product']) if kind is str else rng.choice([True,False]) if kind is bool else rng.choice([0,1,2,3,5,8,10,15,50,150,10000,50000,100000,200000]) for key,kind in FEATURE_TYPES.items()}
        local = calculate_score(f)
        remote = fast_score(LeadScoringRequest(**f)).model_dump()
        assert {k:v for k,v in local.items() if k != 'model_name'} == {k:v for k,v in remote.items() if k != 'model_name'}
        validate_result(remote)


@pytest.mark.parametrize('change', [
    lambda c: c.update(version=''),
    lambda c: c['priority_thresholds'].update(medium=80,high=70),
    lambda c: c['groups'][0][0].update(points=-1),
    lambda c: c['groups'][0][0].update(points=True),
    lambda c: c['groups'][0][0].update(feature='email'),
    lambda c: c['groups'][2][0].update(value=0),
    lambda c: c['groups'][0][1].update(code=c['groups'][0][0]['code']),
])
def test_invalid_rules_rejected(change):
    config = copy.deepcopy(load_rules()[0]); change(config)
    with pytest.raises(ScoringValidationError): validate_rules(config)


def test_new_version_and_weights_are_reflected_in_result(tmp_path):
    data = copy.deepcopy(load_rules()[0])
    data['version'] = '1.1'; data['groups'][0][0]['points'] = 35
    path = tmp_path / 'rules.json'; path.write_text(json.dumps(data))
    result = calculate_score(features(source='cart'), rules=load_rules(path))
    assert result['score'] == 35 and result['model_version'] == '1.1'
    assert result['rules_hash'] != load_rules()[1]


def test_priority_boundaries_are_configured(tmp_path):
    data = copy.deepcopy(load_rules()[0]); data['priority_thresholds'] = {'medium':8,'high':25}
    path = tmp_path/'rules.json'; path.write_text(json.dumps(data))
    assert calculate_score(features(), rules=load_rules(path))['priority'] == 'medium'
    assert calculate_score(features(source='cart'), rules=load_rules(path))['priority'] == 'high'
