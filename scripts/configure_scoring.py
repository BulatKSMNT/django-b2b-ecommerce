"""Generate a shared service credential and select HTTP locally; never print secrets."""
import os
from pathlib import Path
import secrets

project = Path(__file__).resolve().parents[1]
env_path = project / '.env.docker'
if not env_path.exists():
    raise SystemExit('Create .env.docker from .env.docker.example first.')
token_path = project / '.env.scoring'
if not token_path.exists():
    descriptor = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        stream.write('SCORING_API_TOKEN=' + secrets.token_urlsafe(48) + '\n')
settings = {'SCORING_BACKEND': 'http', 'SCORING_API_URL': 'http://scoring-api:8001',
            'SCORING_TIMEOUT_SECONDS': '5', 'SCORING_MAX_ATTEMPTS': '3', 'SCORING_RETRY_BASE_SECONDS': '600'}
lines = env_path.read_text().splitlines()
existing = {line.split('=', 1)[0].strip() for line in lines if '=' in line and not line.lstrip().startswith('#')}
for key, value in settings.items():
    if key not in existing:
        lines.append(key + '=' + value)
env_path.write_text('\n'.join(lines) + '\n')
print('Scoring environment prepared. Existing settings preserved; credential not printed.')
