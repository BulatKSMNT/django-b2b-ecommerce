"""Versioned rule-based scoring. Every group contributes its first matching tier."""
import hashlib
import json
import os
from pathlib import Path
import re

from .validation import FEATURE_TYPES, clean_features, number, require

DEFAULT_RULES_PATH = Path(__file__).with_name('config') / 'rules.json'


def validate_rules(data):
    require(isinstance(data, dict) and set(data) == {'version', 'features_schema_version', 'priority_thresholds', 'groups'}, 'invalid rules structure')
    require(isinstance(data['version'], str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,49}', data['version']), 'invalid rules version')
    require(type(data['features_schema_version']) is int and data['features_schema_version'] == 1, 'unsupported features schema')
    limits = data['priority_thresholds']
    require(isinstance(limits, dict) and set(limits) == {'medium', 'high'}, 'invalid priority thresholds')
    require(all(type(v) is int for v in limits.values()) and 0 < limits['medium'] < limits['high'] <= 100, 'priority thresholds must increase')
    require(isinstance(data['groups'], list) and 0 < len(data['groups']) <= 64, 'invalid rule groups')
    codes = set()
    for group in data['groups']:
        require(isinstance(group, list) and 0 < len(group) <= 32, 'invalid tiers')
        previous = {}
        for index, tier in enumerate(group):
            require(isinstance(tier, dict), 'invalid tier')
            base = {'code', 'label', 'points'}
            require(type(tier.get('points')) is int and 0 <= tier['points'] <= 100, 'invalid points')
            require(isinstance(tier.get('label'), str) and 0 < len(tier['label']) <= 500, 'invalid label')
            code = tier.get('code')
            require(isinstance(code, str) and re.fullmatch(r'[a-z0-9_]{1,80}', code) and code not in codes, 'invalid or duplicate code')
            codes.add(code)
            if 'otherwise' in tier:
                require(set(tier) == base | {'otherwise'} and tier['otherwise'] is True and index == len(group) - 1, 'fallback must be last')
                continue
            require(set(tier) == base | {'feature', 'op', 'value'}, 'invalid condition')
            feature, op, value = tier['feature'], tier['op'], tier['value']
            require(isinstance(feature, str) and feature in FEATURE_TYPES, 'unknown feature')
            require(op in ('eq', 'gte'), 'unknown operator')
            kind = FEATURE_TYPES[feature]
            if kind in (int, float):
                require(number(value) and value >= 0 and (kind is float or type(value) is int), 'invalid threshold')
                if op == 'gte':
                    require(feature not in previous or value < previous[feature], 'tiers must descend')
                    previous[feature] = value
            elif kind is bool:
                require(op == 'eq' and type(value) is bool, 'invalid boolean condition')
            else:
                require(op == 'eq' and isinstance(value, str) and value in ('contact', 'product', 'cart'), 'invalid source condition')
    return data


def load_rules(path=None):
    with open(path or os.getenv('SCORING_RULES_FILE') or DEFAULT_RULES_PATH, encoding='utf-8') as stream:
        data = validate_rules(json.load(stream))
    canonical = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    return data, hashlib.sha256(canonical).hexdigest()


def calculate_score(features, *, rules=None):
    features = clean_features(features)
    data, checksum = rules if rules is not None else load_rules()
    reasons = []
    for group in data['groups']:
        for tier in group:
            matches = tier.get('otherwise', False)
            if not matches:
                actual = features[tier['feature']]
                matches = actual >= tier['value'] if tier['op'] == 'gte' else actual == tier['value']
            if matches:
                if tier['points']:
                    reasons.append({key: tier[key] for key in ('code', 'label', 'points')})
                break
    score = min(100, sum(reason['points'] for reason in reasons))
    thresholds = data['priority_thresholds']
    priority = 'high' if score >= thresholds['high'] else 'medium' if score >= thresholds['medium'] else 'low'
    return {'score': score, 'priority': priority, 'explanation': reasons,
            'model_name': 'rule_based_lead_scoring', 'model_version': data['version'],
            'rules_hash': checksum, 'features_schema_version': data['features_schema_version']}
