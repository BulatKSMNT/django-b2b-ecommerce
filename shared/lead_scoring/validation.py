"""Small strict validators shared by the HTTP client and rule engine; no frameworks."""
import math
import re

FEATURE_TYPES = {
    'source': str, 'has_profile': bool, 'has_visitor': bool,
    'items_count': int, 'total_quantity': int, 'total_amount': float,
    'has_unpriced_items': bool, 'is_business_email': bool, 'comment_length': int,
    'page_visits_24h': int, 'page_visits_7d': int, 'product_views_7d': int,
    'cart_adds_7d': int, 'favorite_adds_7d': int, 'viewed_requested_products_7d': int,
    'previous_leads_90d': int, 'has_utm': bool,
}


class ScoringValidationError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ScoringValidationError(message)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def clean_features(features):
    require(isinstance(features, dict), 'features must be an object')
    cleaned = {}
    for key, kind in FEATURE_TYPES.items():
        value = features.get(key)
        if kind is str:
            # Django TextChoices are str subclasses until an instance is reloaded.
            require(isinstance(value, str) and value in {'cart', 'product', 'contact'}, 'invalid source')
            value = str(value)
        elif kind is bool:
            require(type(value) is bool, 'invalid boolean feature: ' + key)
        else:
            require(number(value) and value >= 0 and (kind is float or type(value) is int), 'invalid numeric feature: ' + key)
        cleaned[key] = value
    return cleaned  # Deliberately excludes email_domain, contacts, text and unrelated metadata.


def validate_result(result):
    require(isinstance(result, dict), 'result must be an object')
    require(number(result.get('score')) and 0 <= result['score'] <= 100, 'invalid score')
    require(result.get('priority') in ('low', 'medium', 'high'), 'invalid priority')
    for field, limit in [('model_name', 255), ('model_version', 50)]:
        require(isinstance(result.get(field), str) and 0 < len(result[field]) <= limit, 'invalid ' + field)
    require(isinstance(result.get('rules_hash'), str) and re.fullmatch(r'[0-9a-f]{64}', result['rules_hash']), 'invalid rules_hash')
    require(type(result.get('features_schema_version')) is int and result['features_schema_version'] == 1, 'unsupported features schema')
    reasons = result.get('explanation')
    require(isinstance(reasons, list) and len(reasons) <= 256, 'invalid explanation')
    codes = set()
    for reason in reasons:
        require(isinstance(reason, dict), 'invalid reason')
        require(isinstance(reason.get('code'), str) and re.fullmatch(r'[a-z0-9_]{1,80}', reason['code']), 'invalid reason code')
        require(reason['code'] not in codes, 'duplicate reason')
        codes.add(reason['code'])
        require(isinstance(reason.get('label'), str) and 0 < len(reason['label']) <= 500, 'invalid reason label')
        require(type(reason.get('points')) is int and 0 <= reason['points'] <= 100, 'invalid reason points')
    require(result['score'] == min(100, sum(reason['points'] for reason in reasons)), 'score does not match explanation')
    return result
