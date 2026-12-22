"""Sign in to the Claude API with Workload Identity Federation instead of an API key.

Off unless ANTHROPIC_FEDERATION_RULE_ID and ANTHROPIC_ORGANIZATION_ID are set, so
the API-key path keeps working until those are added to the Cloud Run service.

On Cloud Run the service keeps its own runtime service account. When
CLAUDE_GCP_SERVICE_ACCOUNT names another account (the one the Console rule
matches), this asks Google for an ID token for that account; the runtime account
needs roles/iam.serviceAccountOpenIdTokenCreator on it. Without that variable the
ID token is the runtime account's own, from the metadata server.

Standard library only: the SDK caches the Claude token and calls this only when
it needs a new one (about every two hours).
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Callable, Optional

AUDIENCE = "https://api.anthropic.com"
_METADATA = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default"
_GENERATE_ID_TOKEN = "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{}:generateIdToken"
_TIMEOUT = 10


def _read(request: urllib.request.Request) -> bytes:
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
        return response.read()


def google_id_token(service_account: Optional[str] = None) -> str:
    """A Google ID token for the Claude API, for service_account or the runtime account."""
    metadata = {"Metadata-Flavor": "Google"}
    if not service_account:
        query = urllib.parse.urlencode({"audience": AUDIENCE, "format": "full"})
        return _read(urllib.request.Request(f"{_METADATA}/identity?{query}", headers=metadata)).decode().strip()
    access = json.loads(_read(urllib.request.Request(f"{_METADATA}/token", headers=metadata)))["access_token"]
    request = urllib.request.Request(
        _GENERATE_ID_TOKEN.format(urllib.parse.quote(service_account, safe="@.")),
        data=json.dumps({"audience": AUDIENCE, "includeEmail": True}).encode(),
        headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json"},
        method="POST",
    )
    return json.loads(_read(request))["token"]


def federation_configured() -> bool:
    return bool(os.environ.get("ANTHROPIC_FEDERATION_RULE_ID") and os.environ.get("ANTHROPIC_ORGANIZATION_ID"))


def workload_identity_credentials(token_provider: Optional[Callable[[], str]] = None):
    """WorkloadIdentityCredentials from the environment, or None when federation isn't set up."""
    if not federation_configured():
        return None
    from anthropic import WorkloadIdentityCredentials

    service_account = os.environ.get("CLAUDE_GCP_SERVICE_ACCOUNT") or None
    return WorkloadIdentityCredentials(
        identity_token_provider=token_provider or (lambda: google_id_token(service_account)),
        federation_rule_id=os.environ["ANTHROPIC_FEDERATION_RULE_ID"],
        organization_id=os.environ["ANTHROPIC_ORGANIZATION_ID"],
        service_account_id=os.environ.get("ANTHROPIC_SERVICE_ACCOUNT_ID") or None,
        workspace_id=os.environ.get("ANTHROPIC_WORKSPACE_ID") or None,
    )
