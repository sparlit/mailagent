import os
import json
from dotenv import load_dotenv

load_dotenv()

__all__ = [
    'ACCOUNTS_JSON',
    'CHECK_INTERVAL',
    'MAX_WORKERS',
    'RULES_PATH',
    'DRY_RUN',
    'DASHBOARD_ENABLED',
    'DASHBOARD_PORT',
    'ML_CONFIDENCE_THRESHOLD',
    'MAX_MESSAGES_PER_CYCLE',
    'LOG_LEVEL',
    'DB_RETENTION_DAYS',
    'get_accounts'
]

def get_bool_env(key, default):
    val = os.getenv(key, str(default)).lower()
    return val in ('true', '1', 't', 'y', 'yes')

# ACCOUNTS_JSON should be a string containing a list of objects:
# For Gmail: [{"type": "gmail", "credentials": "creds1.json", "token": "token1.json"}, ...]
# For FOSS:  [{"type": "foss", "imap_server": "...", "smtp_server": "...", "email": "...", "password": "..."}, ...]
ACCOUNTS_JSON = os.getenv('MAIL_ACCOUNTS', os.getenv('GMAIL_ACCOUNTS', '[{"type": "gmail", "credentials": "credentials.json", "token": "token.json"}]'))
CHECK_INTERVAL = int(os.getenv('CHECK_INTERVAL', '1800'))
MAX_WORKERS = int(os.getenv('MAX_WORKERS', '10'))
RULES_PATH = os.getenv('RULES_PATH', 'rules.json')
DRY_RUN = get_bool_env('DRY_RUN', False)
DASHBOARD_ENABLED = get_bool_env('DASHBOARD_ENABLED', True)
DASHBOARD_PORT = int(os.getenv('DASHBOARD_PORT', '5000'))
ML_CONFIDENCE_THRESHOLD = float(os.getenv('ML_CONFIDENCE_THRESHOLD', '0.5'))
MAX_MESSAGES_PER_CYCLE = int(os.getenv('MAX_MESSAGES_PER_CYCLE', '50'))
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO').upper()
DB_RETENTION_DAYS = int(os.getenv('DB_RETENTION_DAYS', '30'))

def get_accounts():
    """
    Parse the MAIL_ACCOUNTS or GMAIL_ACCOUNTS environment variable.

    Returns:
        list: Parsed list of account configuration dictionaries.
    """
    try:
        accounts = json.loads(ACCOUNTS_JSON)
        # Add default type if missing
        for acc in accounts:
            if 'type' not in acc:
                acc['type'] = 'gmail'
        return accounts
    except json.JSONDecodeError:
        return [{"type": "gmail", "credentials": "credentials.json", "token": "token.json"}]
