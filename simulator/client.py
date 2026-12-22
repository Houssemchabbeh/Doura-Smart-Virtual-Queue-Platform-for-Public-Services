"""Client HTTP de l'API Doura et sessions Cognito des utilisateurs virtuels.

Responsable : Houssem Eddine.
- Api.request mesure chaque appel (latence, statut) dans Stats, sous le nom de la route (ex. POST /tickets).
- Session : connexion USER_PASSWORD_AUTH à la première utilisation, reconnexion automatique avant l'expiration
  du jeton (1 h) ou après un 401. InitiateAuth est une API publique : aucun identifiant AWS n'est nécessaire.
"""
import base64
import json
import threading
import time
import urllib.error
import urllib.request

import boto3
from botocore import UNSIGNED
from botocore.config import Config


class Api:
    def __init__(self, api_url: str, stats, timeout: float = 20):
        self.url = api_url.rstrip("/")
        self.stats = stats
        self.timeout = timeout

    def request(self, method: str, path: str, route: str, body=None, token: str = None):
        """Renvoie (statut, corps décodé). Statut 0 = erreur réseau."""
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = token
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status, text = resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            status, text = exc.code, exc.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            status, text = 0, ""
        self.stats.record(f"{method} {route}", status, (time.perf_counter() - started) * 1000)
        try:
            return status, (json.loads(text) if text else None)
        except ValueError:
            return status, None


def cognito_public(region: str):
    """Client Cognito non signé : connexion des utilisateurs sans identifiants AWS."""
    return boto3.client("cognito-idp", region_name=region, config=Config(signature_version=UNSIGNED))


def _exp(token: str) -> int:
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part)).get("exp", 0)


class Session:
    def __init__(self, cognito, client_id: str, email: str, password: str):
        self.cognito, self.client_id, self.email, self._password = cognito, client_id, email, password
        self._token, self._exp = None, 0
        self._lock = threading.Lock()

    def token(self, force: bool = False) -> str:
        with self._lock:
            if force or not self._token or self._exp - time.time() < 120:
                result = self.cognito.initiate_auth(ClientId=self.client_id, AuthFlow="USER_PASSWORD_AUTH",
                                                    AuthParameters={"USERNAME": self.email, "PASSWORD": self._password})
                self._token = result["AuthenticationResult"]["IdToken"]
                self._exp = _exp(self._token)
            return self._token

    def call(self, api: Api, method: str, path: str, route: str, body=None):
        """Appel authentifié ; un 401 (jeton refusé) provoque une reconnexion et un seul nouvel essai."""
        status, data = api.request(method, path, route, body, self.token())
        if status == 401:
            status, data = api.request(method, path, route, body, self.token(force=True))
        return status, data

    def __repr__(self):  # jamais le mot de passe dans un journal
        return f"Session({self.email})"
