"""Workload Identity Federation for the Claude API (claude_auth)."""
import json

from vibpath_bot.services import claude_auth

FEDERATION_ENV = {
    "ANTHROPIC_FEDERATION_RULE_ID": "fdrl_test",
    "ANTHROPIC_ORGANIZATION_ID": "org-test",
    "ANTHROPIC_SERVICE_ACCOUNT_ID": "svac_test",
    "ANTHROPIC_WORKSPACE_ID": "wrkspc_test",
}


def _federation_on(monkeypatch, service_account="caller@example.iam.gserviceaccount.com"):
    for name, value in FEDERATION_ENV.items():
        monkeypatch.setenv(name, value)
    if service_account:
        monkeypatch.setenv("CLAUDE_GCP_SERVICE_ACCOUNT", service_account)
    else:
        monkeypatch.delenv("CLAUDE_GCP_SERVICE_ACCOUNT", raising=False)


def _federation_off(monkeypatch):
    for name in ("ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID", "CLAUDE_GCP_SERVICE_ACCOUNT"):
        monkeypatch.delenv(name, raising=False)


class _Response:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen(calls):
    def urlopen(request, timeout):
        calls.append(request)
        if request.full_url.endswith("/token"):
            return _Response(b'{"access_token": "google-access", "expires_in": 3599}')
        if "generateIdToken" in request.full_url:
            return _Response(b'{"token": "caller-id-token"}')
        return _Response(b"runtime-id-token\n")
    return urlopen


def test_federation_is_off_without_its_variables(monkeypatch):
    _federation_off(monkeypatch)
    assert not claude_auth.federation_configured()
    assert claude_auth.workload_identity_credentials() is None
    monkeypatch.setenv("ANTHROPIC_FEDERATION_RULE_ID", "fdrl_test")
    assert claude_auth.workload_identity_credentials() is None  # the organization is needed too


def test_federation_credentials_carry_the_console_ids(monkeypatch):
    from anthropic import WorkloadIdentityCredentials

    _federation_on(monkeypatch)
    credentials = claude_auth.workload_identity_credentials()
    assert isinstance(credentials, WorkloadIdentityCredentials)
    assert credentials._federation_rule_id == "fdrl_test"
    assert credentials._organization_id == "org-test"
    assert credentials._service_account_id == "svac_test"
    assert credentials._workspace_id == "wrkspc_test"


def test_id_token_for_another_account_goes_through_iam_credentials(monkeypatch):
    calls = []
    monkeypatch.setattr(claude_auth.urllib.request, "urlopen", _fake_urlopen(calls))
    token = claude_auth.google_id_token("caller@example.iam.gserviceaccount.com")
    assert token == "caller-id-token"
    metadata, iam = calls
    assert metadata.get_header("Metadata-flavor") == "Google"
    assert iam.full_url == (
        "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/"
        "caller@example.iam.gserviceaccount.com:generateIdToken"
    )
    assert iam.get_header("Authorization") == "Bearer google-access"
    assert json.loads(iam.data) == {"audience": "https://api.anthropic.com", "includeEmail": True}


def test_id_token_for_the_runtime_account_comes_from_the_metadata_server(monkeypatch):
    calls = []
    monkeypatch.setattr(claude_auth.urllib.request, "urlopen", _fake_urlopen(calls))
    assert claude_auth.google_id_token() == "runtime-id-token"
    (request,) = calls
    assert "/identity?audience=https%3A%2F%2Fapi.anthropic.com&format=full" in request.full_url
