# Security & Compliance Controls

- **Zero Plaintext Passwords**: `assert_no_plaintext_secrets` blocks secret keys from persistence and `SecretRedactingFilter` scrubs logs.
- **Encrypted Tokens**: `CredentialCipher` provides Fernet AEAD encryption for stored session tokens.
- **Human-in-the-Loop Approvals**: Required for initial bids, contract acceptance, final deliveries, and financial withdrawals.
- **Platform Policy Compliance**: `detect_captcha_or_verification` and `detect_expired_session` halt automation for manual login; single-account-per-platform uniqueness prevents duplicate accounts.
- **Remote Least Privilege**: `TelegramCommandHandler` fails closed unless `TELEGRAM_ALLOWED_USER_IDS` matches; local agent `/api/local/*` routes require `AGENCY_LOCAL_AGENT_SECRET` Bearer auth.
