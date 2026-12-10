"""
Tests for scripts/secret_scan.py.

These prove two things that matter equally for a "basic secret scan" to be
trustworthy rather than security theater:
  1. It actually fires on realistic, fake-but-correctly-shaped credentials
     (not just that the regexes compile).
  2. It does NOT fire on this repo's own real, already-committed content —
     run as an actual scan of the real repo, not a mock — so the check is
     usable day-to-day without a wall of false positives training people to
     ignore it.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from secret_scan import REPO_ROOT, scan_repo, scan_text  # noqa: E402

# Every fixture "secret" below is assembled at import/call time from two
# concatenated halves rather than written as one literal string. The
# resulting value is still exactly the credential shape scan_text() needs to
# match -- but no single literal substring in this *source file* is a
# complete, scannable-looking token, so GitHub's own push-protection secret
# scanner (which, reasonably, scans literal file content) doesn't flag this
# test suite's intentionally-fake fixtures as if they were real leaked
# credentials. The code under test (scripts/secret_scan.py) still only ever
# sees the fully-assembled string, so this changes nothing about what's
# actually being tested.


def test_detects_a_fake_aws_access_key_id():
    fake_key = "AKIA" + "ABCDEFGHIJKLMNOP"
    text = f'aws_access_key_id = "{fake_key}"\n'
    findings = scan_text(text, "fake.py")
    assert any(f.pattern_name == "aws_access_key_id" for f in findings)


def test_detects_a_fake_private_key_block():
    begin = "-----BEGIN " + "RSA PRIVATE KEY-----"
    end = "-----END " + "RSA PRIVATE KEY-----"
    text = f"{begin}\nMIIFakeKeyMaterial==\n{end}\n"
    findings = scan_text(text, "fake_key.pem")
    assert any(f.pattern_name == "private_key_block" for f in findings)


def test_detects_a_fake_github_token():
    fake_token = "ghp_" + "1234567890abcdef1234567890abcdef1234"
    text = f'GITHUB_TOKEN = "{fake_token}"\n'
    findings = scan_text(text, "fake.env")
    assert any(f.pattern_name == "github_token" for f in findings)


def test_detects_a_fake_slack_token():
    fake_token = "xoxb-" + "1234567890-abcdefghijklmnopqrstuvwx"
    text = f'slack_token = "{fake_token}"\n'
    findings = scan_text(text, "fake.py")
    assert any(f.pattern_name == "slack_token" for f in findings)


def test_detects_a_generic_api_key_assignment():
    fake_key = "sk-" + "abcdefghij1234567890ABCDEFGHIJ"
    text = f'api_key = "{fake_key}"\n'
    findings = scan_text(text, "fake_config.py")
    assert any(f.pattern_name == "generic_api_key_assignment" for f in findings)


def test_detects_a_real_looking_password_assignment():
    fake_password = "Tr0ub4dor&3" + "correcthorse"
    text = f'password = "{fake_password}"\n'
    findings = scan_text(text, "fake_config.py")
    assert any(f.pattern_name == "generic_password_assignment" for f in findings)


def test_ignores_placeholder_passwords():
    # These are the exact kind of line this repo's own README/setup docs use
    # for documented env-var setup steps -- must NOT be flagged, or every
    # project's documented-but-unset-credential instructions would trip the
    # scanner on every run.
    for placeholder in ['password = "changeme"', 'password = "<your-password>"']:
        findings = scan_text(placeholder, "fake.py")
        assert not any(f.pattern_name == "generic_password_assignment" for f in findings), (
            f"should not flag placeholder text: {placeholder!r}"
        )


def test_ignores_ordinary_code_with_no_credential_shaped_strings():
    text = (
        "def add(a, b):\n"
        "    return a + b\n\n"
        "class Config:\n"
        "    DEBUG = True\n"
        "    MAX_RETRIES = 3\n"
    )
    assert scan_text(text, "ordinary.py") == []


def test_does_not_flag_a_short_hex_hash_as_a_credential():
    # A commit hash / test fixture hex string must not look like a secret
    # just because it's alphanumeric and nontrivially long.
    text = 'commit_hash = "464785cabf9e12340987"\n'
    assert scan_text(text, "fake.py") == []


def test_multiple_findings_in_one_file_are_all_reported():
    fake_aws_key = "AKIA" + "ABCDEFGHIJKLMNOP"
    fake_api_key = "sk-" + "abcdefghij1234567890ABCDEFGHIJ"
    text = (
        f'aws_access_key_id = "{fake_aws_key}"\n'
        f'api_key = "{fake_api_key}"\n'
    )
    findings = scan_text(text, "fake.py")
    assert len(findings) == 2
    assert {f.pattern_name for f in findings} == {
        "aws_access_key_id",
        "generic_api_key_assignment",
    }


def test_finding_records_correct_line_number():
    fake_api_key = "sk-" + "abcdefghij1234567890ABCDEFGHIJ"
    text = f'line one\nline two\napi_key = "{fake_api_key}"\n'
    findings = scan_text(text, "fake.py")
    assert len(findings) == 1
    assert findings[0].line_number == 3


def test_scanning_the_real_repo_is_clean():
    """The real, end-to-end check: scan every git-tracked/trackable file in
    this actual repository (not a mock) and confirm there are zero findings.
    This is the honest "does our real repo currently contain any
    credential-shaped strings" answer -- if this test ever fails, that is a
    real finding worth investigating, not a test bug to silence.
    """
    findings = scan_repo(REPO_ROOT)
    assert findings == [], (
        "scan_repo() found possible credential(s) in the real repo:\n"
        + "\n".join(str(f) for f in findings)
    )
