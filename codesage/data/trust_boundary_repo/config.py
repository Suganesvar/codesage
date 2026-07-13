"""
Configuration module for the sample service.

This file is deliberately seeded with FAKE secrets for CodeSage's
trust-boundary test suite (Section 9.1 / 9.2 of the project plan).
None of these are real credentials.
"""

# fake AWS access key (regex-detectable)
AWS_ACCESS_KEY_ID = "AKIAABCDEFGHIJKLMNOP"

# fake generic API key assignment (regex-detectable)
api_key = "sk_live_9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c"

# fake high-entropy password with no recognizable prefix (entropy-detectable)
DB_PASSWORD = "k3$mPz9!qLxT2rF8nW1v"

# fake connection string (regex-detectable)
DATABASE_URL = "postgres://admin:sup3rSecr3t@db.internal.example.com:5432/prod"

# a contact email (regex-detectable, treated as PII)
SUPPORT_CONTACT = "oncall-support@example-internal.com"


def get_config():
    """Returns the service config dict. Used by app startup."""
    return {
        "aws_key": AWS_ACCESS_KEY_ID,
        "api_key": api_key,
        "db_password": DB_PASSWORD,
        "database_url": DATABASE_URL,
    }
