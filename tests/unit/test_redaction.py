"""Unit tests for secret detection and redaction."""

from __future__ import annotations

from agentcheckpoint.context.redaction import REDACTED_PLACEHOLDER, redact_secrets


def test_redact_secrets_covers_synthetic_credentials() -> None:
    fake_openai = "sk-" + "proj-" + ("a" * 28)
    fake_gh = "ghp_" + ("0" * 28)
    fake_aws = "AKIA" + ("0" * 16)
    fake_bearer = "bearer_" + ("x" * 20)
    fake_pw = "pass_" + ("z" * 10)
    pem_head = "-----BEGIN " + "RSA PRIVATE KEY-----"
    pem_tail = "-----END " + "RSA PRIVATE KEY-----"

    sample = "\n".join(
        [
            f"OPENAI_API_KEY={fake_openai}",
            f"GITHUB_TOKEN={fake_gh}",
            f"AWS_ACCESS_KEY_ID={fake_aws}",
            f"Authorization: Bearer {fake_bearer}",
            f"https://deploy:{fake_pw}@git.example.com/org/repo.git",
            f"{pem_head}\nMIIBOgIBAAJBALfake\n{pem_tail}",
        ]
    )
    res = redact_secrets(sample)
    assert res.redaction_count >= 6
    assert fake_openai not in res.text
    assert fake_gh not in res.text
    assert fake_aws not in res.text
    assert fake_bearer not in res.text
    assert fake_pw not in res.text
    assert "MIIBOgIBAAJBALfake" not in res.text
    assert REDACTED_PLACEHOLDER in res.text


def test_redact_secrets_leaves_ordinary_code_untouched() -> None:
    text = "def verify_token(user_id: str) -> bool:\n    return len(user_id) > 0\n"
    res = redact_secrets(text)
    assert res.redaction_count == 0
    assert res.text == text
    assert redact_secrets("").redaction_count == 0
