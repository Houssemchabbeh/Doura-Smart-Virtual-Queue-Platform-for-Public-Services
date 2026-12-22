"""Comptes du simulateur : création (setup) et suppression (cleanup) dans Cognito.

Responsable : Houssem Eddine.
- Citoyens fictifs : sim.citoyen.<hex>@doura.test, mots de passe générés ; MessageAction=SUPPRESS, donc aucun
  e-mail envoyé (le quota Cognito de 50 e-mails/jour n'est pas consommé).
- Un agent virtuel par guichet : sim.agent.<agence>.<guichet>@doura.test (groupe AGENT, custom:agency_id).
- Comptes de l'équipe (DOURA_SIM_TEAM_EMAILS) : vrais citoyens abonnés au topic ticket-events avec le même
  filtre owner_sub que l'inscription libre ; chacun confirme une fois l'e-mail « Subscription Confirmation ».
- Les identifiants générés sont gardés dans simulator/.state-<stage>.json (ignoré par Git), jamais affichés.
Utilise les identifiants AWS du Learner Lab (API admin de Cognito, SNS).
"""
import json
import os
import secrets
import string
from pathlib import Path

from botocore.exceptions import ClientError

SIM_DOMAIN = "doura.test"
CITIZEN_PREFIX = "sim.citoyen."
AGENT_PREFIX = "sim.agent."
SIM_DIR = Path(__file__).resolve().parent


def state_file(stage: str) -> Path:
    return SIM_DIR / f".state-{stage}.json"


def load_state(stage: str) -> dict:
    path = state_file(stage)
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    state.setdefault("citizens", [])
    state.setdefault("agents", {})
    state.setdefault("team", [])
    return state


def save_state(stage: str, state: dict) -> None:
    state_file(stage).write_text(json.dumps(state, indent=2), encoding="utf-8")


def generate_password() -> str:
    """16 caractères avec majuscule, minuscule, chiffre et symbole (politique du user pool)."""
    alphabet = string.ascii_letters + string.digits
    body = "".join(secrets.choice(alphabet) for _ in range(12))
    return (secrets.choice(string.ascii_uppercase) + secrets.choice(string.ascii_lowercase)
            + secrets.choice(string.digits) + "#" + body)


def team_emails() -> list:
    raw = os.environ.get("DOURA_SIM_TEAM_EMAILS", "")
    return [e.strip().lower() for e in raw.split(",") if e.strip()]


def team_password() -> str:
    return os.environ.get("DOURA_SIM_TEAM_PASSWORD", "")


def agent_email(agency_id: str, counter_id: str) -> str:
    return f"{AGENT_PREFIX}{agency_id.lower()}.{counter_id.lower()}@{SIM_DOMAIN}"


def filter_policy(sub: str) -> str:
    """Identique à signup.filter_policy : seuls les messages du propriétaire du ticket sont livrés."""
    return json.dumps({"owner_sub": [sub]})


def _sub(user: dict) -> str:
    attrs = user.get("Attributes") or user.get("UserAttributes") or []
    return next((a["Value"] for a in attrs if a["Name"] == "sub"), user.get("Username"))


def _ensure_user(cip, pool_id: str, email: str, password: str, group: str, agency_id: str = None) -> tuple:
    """Crée le compte s'il manque (mot de passe permanent) ; renvoie (sub, créé ?)."""
    attributes = [{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}]
    if agency_id:
        attributes.append({"Name": "custom:agency_id", "Value": agency_id})
    try:
        user = cip.admin_create_user(UserPoolId=pool_id, Username=email, UserAttributes=attributes,
                                     MessageAction="SUPPRESS")["User"]
        created = True
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "UsernameExistsException":
            raise
        user, created = cip.admin_get_user(UserPoolId=pool_id, Username=email), False
    if created or password:
        cip.admin_set_user_password(UserPoolId=pool_id, Username=email, Password=password, Permanent=True)
    cip.admin_add_user_to_group(UserPoolId=pool_id, Username=email, GroupName=group)
    return _sub(user), created


def setup(cip, sns, outputs: dict, stage: str, agencies: list, citizens: int, log=print) -> dict:
    pool_id, topic = outputs["user_pool_id"], outputs["ticket_topic_arn"]
    state = load_state(stage)

    missing = max(0, citizens - len(state["citizens"]))
    for _ in range(missing):
        email, password = f"{CITIZEN_PREFIX}{secrets.token_hex(4)}@{SIM_DOMAIN}", generate_password()
        sub, _ = _ensure_user(cip, pool_id, email, password, "CITIZEN")
        state["citizens"].append({"email": email, "password": password, "sub": sub})
    log(f"citoyens fictifs : {len(state['citizens'])} ({missing} créés)")

    created_agents = 0
    for agency in agencies:
        for counter in agency.get("counters", []):
            key = f"{agency['agency_id']}#{counter['counter_id']}"
            if key in state["agents"]:
                continue
            email, password = agent_email(agency["agency_id"], counter["counter_id"]), generate_password()
            _ensure_user(cip, pool_id, email, password, "AGENT", agency["agency_id"])
            state["agents"][key] = {"email": email, "password": password}
            created_agents += 1
    log(f"agents virtuels : {len(state['agents'])} ({created_agents} créés, un par guichet)")

    emails = team_emails()
    if emails and not team_password():
        raise SystemExit("DOURA_SIM_TEAM_PASSWORD est requis avec DOURA_SIM_TEAM_EMAILS.")
    known = {t["email"]: t for t in state["team"]}
    for email in emails:
        sub, created = _ensure_user(cip, pool_id, email, team_password(), "CITIZEN")
        entry = known.get(email) or {"email": email}
        entry["sub"] = sub
        if not entry.get("subscription_arn"):
            entry["subscription_arn"] = sns.subscribe(TopicArn=topic, Protocol="email", Endpoint=email,
                                                      Attributes={"FilterPolicy": filter_policy(sub)},
                                                      ReturnSubscriptionArn=True)["SubscriptionArn"]
            log(f"équipe : {email} abonné (confirmer l'e-mail « Subscription Confirmation » reçu)")
        else:
            log(f"équipe : {email} déjà {'créé' if not created else 'prêt'} et abonné")
        known[email] = entry
    state["team"] = list(known.values())
    save_state(stage, state)
    return state


def _delete_user(cip, pool_id: str, email: str) -> bool:
    try:
        cip.admin_delete_user(UserPoolId=pool_id, Username=email)
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "UserNotFoundException":
            raise
        return False


def _sim_users(cip, pool_id: str) -> list:
    """Comptes dont l'e-mail se termine par @doura.test et commence par sim. (y compris hors état local)."""
    found, kwargs = [], {"UserPoolId": pool_id, "Filter": 'email ^= "sim."'}
    while True:
        page = cip.list_users(**kwargs)
        for user in page.get("Users", []):
            email = next((a["Value"] for a in user.get("Attributes", []) if a["Name"] == "email"), "")
            if email.endswith("@" + SIM_DOMAIN):
                found.append(email)
        if not page.get("PaginationToken"):
            return found
        kwargs["PaginationToken"] = page["PaginationToken"]


def cleanup(cip, sns, outputs: dict, stage: str, team: bool = False, log=print) -> int:
    pool_id = outputs["user_pool_id"]
    state = load_state(stage)
    emails = {c["email"] for c in state["citizens"]} | {a["email"] for a in state["agents"].values()}
    emails |= set(_sim_users(cip, pool_id))
    deleted = sum(_delete_user(cip, pool_id, email) for email in sorted(emails))
    state["citizens"], state["agents"] = [], {}
    log(f"comptes sim.* supprimés : {deleted}")
    if team:
        for entry in state["team"]:
            arn = entry.get("subscription_arn", "")
            if arn.startswith("arn:"):  # « pending confirmation » n'est pas un ARN supprimable
                try:
                    sns.unsubscribe(SubscriptionArn=arn)
                except ClientError as exc:
                    log(f"équipe : désabonnement impossible ({exc.response['Error']['Code']})")
            deleted += _delete_user(cip, pool_id, entry["email"])
            log(f"équipe : {entry['email']} supprimé")
        state["team"] = []
    save_state(stage, state)
    return deleted
