"""Lambda admin : agences, guichets et comptes du personnel.

Responsable : Houssem.
Routes (toutes protégées par Cognito) :
    POST   /agencies                                       ADMIN       créer une agence              -> 201
    PUT    /agencies/{agency_id}                           ADMIN       modifier nom, ville, adresse  -> 200
    DELETE /agencies/{agency_id}                           ADMIN       supprimer l'agence            -> 204
    POST   /agencies/{agency_id}/counters                  MANAGER*    ajouter un guichet            -> 201
    PUT    /agencies/{agency_id}/counters/{counter_id}     MANAGER*    services traités, ouvert      -> 200
    DELETE /agencies/{agency_id}/counters/{counter_id}     MANAGER*    supprimer un guichet          -> 204
    GET    /admin/users                                    ADMIN       comptes du personnel          -> 200
    POST   /admin/users                                    ADMIN       créer un compte               -> 201
    PATCH  /admin/users/{username}                         ADMIN       rôle, agence, activé          -> 200
    DELETE /admin/users/{username}                         ADMIN       supprimer un compte           -> 204
* responsable de l'agence, ou administrateur (toutes les agences).

Hors VPC : Cognito n'a pas d'endpoint de passerelle ; DynamoDB est joint par son point d'accès public.
Comptes : créés sans e-mail d'invitation, avec un mot de passe provisoire que l'utilisateur remplace à sa
première connexion (défi NEW_PASSWORD_REQUIRED géré par la page de connexion). Les comptes citoyens ne
sont jamais listés ni modifiés ici (inscription libre). Un administrateur ne peut pas modifier son propre compte.
"""
import os

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

import doura_common as dc
import doura_validation as dv

DYNAMODB = boto3.resource("dynamodb")
AGENCIES = DYNAMODB.Table(os.environ["AGENCIES_TABLE"])
TICKETS = DYNAMODB.Table(os.environ["TICKETS_TABLE"])
COGNITO = boto3.client("cognito-idp")
USER_POOL_ID = os.environ["USER_POOL_ID"]

AGENCY_FIELDS = ("agency_id", "name", "city", "address")
AGENCY_SCHEMA = {"agency_id": dv.agency_id, "name": dv.name, "city": dv.city, "address": dv.address}
COUNTER_SCHEMA = {"counter_id": dv.counter_id, "services": dv.counter_services, "open": dv.boolean}
USER_SCHEMA = {"email": dv.email, "role": dv.staff_role, "agency_id": dv.agency_id,
               "temporary_password": dv.temporary_password}
USER_UPDATE_SCHEMA = {"role": dv.staff_role, "agency_id": dv.agency_id, "enabled": dv.boolean}
STAFF_GROUPS = dv.STAFF_ROLES


def _conditional_failed(exc: ClientError) -> bool:
    return exc.response["Error"]["Code"] == "ConditionalCheckFailedException"


def _partition(agency_id: str, prefix: str = None) -> list:
    condition = Key("agency_id").eq(agency_id)
    if prefix:
        condition = condition & Key("item").begins_with(prefix)
    items, kwargs = [], {"KeyConditionExpression": condition}
    while True:
        page = AGENCIES.query(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _require_agency(agency_id: str) -> dict:
    meta = AGENCIES.get_item(Key={"agency_id": agency_id, "item": "META"}).get("Item")
    if not meta:
        raise dc.ApiError(404, "AGENCY_NOT_FOUND", f"Agence {agency_id} introuvable.")
    return meta


def _waiting_today(agency_id: str, letters) -> bool:
    day, _ = dc.today()
    for letter in letters:
        page = TICKETS.query(IndexName="WaitingQueue", Limit=1,
                             KeyConditionExpression=Key("queue_key").eq(f"{agency_id}#{day}#{letter}"))
        if page.get("Items"):
            return True
    return False


# --- Agences (administrateur) --------------------------------------------------------------------------------

def create_agency(event):
    data = dv.validate(dv.parse_body(event), AGENCY_SCHEMA, required=AGENCY_FIELDS)
    user = dc.require_role(event, "ADMIN")
    item = {**data, "item": "META", "updated_at": dc.now_iso()}
    try:
        AGENCIES.put_item(Item=item, ConditionExpression="attribute_not_exists(agency_id)")
    except ClientError as exc:
        if _conditional_failed(exc):
            raise dc.ApiError(409, "AGENCY_EXISTS", f"L'agence {data['agency_id']} existe déjà.") from exc
        raise
    dc.log("agency_created", agency_id=data["agency_id"], by=user.get("sub"))
    return dc.response(201, {**data, "services": [], "counters": []})


def update_agency(event):
    agency_id = dv.path_params(event, {"agency_id": dv.agency_id})["agency_id"]
    schema = {k: v for k, v in AGENCY_SCHEMA.items() if k != "agency_id"}  # l'identifiant est la clé
    data = dv.validate(dv.parse_body(event), schema, at_least_one=True)
    dc.require_role(event, "ADMIN")
    data["updated_at"] = dc.now_iso()
    try:
        updated = AGENCIES.update_item(
            Key={"agency_id": agency_id, "item": "META"},
            UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in data),
            ConditionExpression="attribute_exists(agency_id)",
            ExpressionAttributeNames={f"#{k}": k for k in data},
            ExpressionAttributeValues={f":{k}": v for k, v in data.items()}, ReturnValues="ALL_NEW")["Attributes"]
    except ClientError as exc:
        if _conditional_failed(exc):
            raise dc.ApiError(404, "AGENCY_NOT_FOUND", f"Agence {agency_id} introuvable.") from exc
        raise
    dc.log("agency_updated", agency_id=agency_id, fields=sorted(data))
    return dc.response(200, {k: updated[k] for k in AGENCY_FIELDS if k in updated})


def delete_agency(event):
    agency_id = dv.path_params(event, {"agency_id": dv.agency_id})["agency_id"]
    dc.require_role(event, "ADMIN")
    items = _partition(agency_id)
    if not any(i["item"] == "META" for i in items):
        raise dc.ApiError(404, "AGENCY_NOT_FOUND", f"Agence {agency_id} introuvable.")
    letters = [i.get("letter") for i in items if i["item"].startswith("SERVICE#")]
    if _waiting_today(agency_id, letters):
        raise dc.ApiError(409, "AGENCY_HAS_WAITING_TICKETS",
                          "Des citoyens attendent encore dans cette agence aujourd'hui : suppression impossible.")
    with AGENCIES.batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={"agency_id": agency_id, "item": item["item"]})
    dc.log("agency_deleted", agency_id=agency_id, items=len(items))
    return dc.response(204)


# --- Guichets (responsable de l'agence ou administrateur) ----------------------------------------------------

def _check_letters(agency_id: str, letters: list) -> None:
    known = {i.get("letter") for i in _partition(agency_id, "SERVICE#")}
    unknown = [letter for letter in letters if letter not in known]
    if unknown:
        raise dc.ApiError(400, "SERVICE_NOT_FOUND", "Service(s) inconnu(s) dans cette agence : " + ", ".join(unknown) + ".")


def _counter(item: dict) -> dict:
    return {k: item[k] for k in ("counter_id", "services", "open") if k in item}


def create_counter(event):
    agency_id = dv.path_params(event, {"agency_id": dv.agency_id})["agency_id"]
    data = dv.validate(dv.parse_body(event), COUNTER_SCHEMA, required=("counter_id", "services"))
    user = dc.require_agency_staff(event, agency_id, "MANAGER")
    _require_agency(agency_id)
    _check_letters(agency_id, data["services"])
    data.setdefault("open", True)
    item = {"agency_id": agency_id, "item": f"COUNTER#{data['counter_id']}", **data, "updated_at": dc.now_iso()}
    try:
        AGENCIES.put_item(Item=item, ConditionExpression="attribute_not_exists(agency_id)")
    except ClientError as exc:
        if _conditional_failed(exc):
            raise dc.ApiError(409, "COUNTER_EXISTS", f"Le guichet {data['counter_id']} existe déjà.") from exc
        raise
    dc.log("counter_created", agency_id=agency_id, counter_id=data["counter_id"], by=user.get("sub"))
    return dc.response(201, _counter(item))


def update_counter(event):
    params = dv.path_params(event, {"agency_id": dv.agency_id, "counter_id": dv.counter_id})
    schema = {k: v for k, v in COUNTER_SCHEMA.items() if k != "counter_id"}
    data = dv.validate(dv.parse_body(event), schema, at_least_one=True)
    dc.require_agency_staff(event, params["agency_id"], "MANAGER")
    if "services" in data:
        _check_letters(params["agency_id"], data["services"])
    data["updated_at"] = dc.now_iso()
    try:
        updated = AGENCIES.update_item(
            Key={"agency_id": params["agency_id"], "item": f"COUNTER#{params['counter_id']}"},
            UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in data),
            ConditionExpression="attribute_exists(agency_id)",
            ExpressionAttributeNames={f"#{k}": k for k in data},  # "open" est un mot réservé DynamoDB
            ExpressionAttributeValues={f":{k}": v for k, v in data.items()}, ReturnValues="ALL_NEW")["Attributes"]
    except ClientError as exc:
        if _conditional_failed(exc):
            raise dc.ApiError(404, "COUNTER_NOT_FOUND", f"Guichet {params['counter_id']} introuvable.") from exc
        raise
    dc.log("counter_updated", agency_id=params["agency_id"], counter_id=params["counter_id"], fields=sorted(data))
    return dc.response(200, _counter(updated))


def delete_counter(event):
    params = dv.path_params(event, {"agency_id": dv.agency_id, "counter_id": dv.counter_id})
    dc.require_agency_staff(event, params["agency_id"], "MANAGER")
    try:
        AGENCIES.delete_item(Key={"agency_id": params["agency_id"], "item": f"COUNTER#{params['counter_id']}"},
                             ConditionExpression="attribute_exists(agency_id)")
    except ClientError as exc:
        if _conditional_failed(exc):
            raise dc.ApiError(404, "COUNTER_NOT_FOUND", f"Guichet {params['counter_id']} introuvable.") from exc
        raise
    dc.log("counter_deleted", agency_id=params["agency_id"], counter_id=params["counter_id"])
    return dc.response(204)


# --- Comptes du personnel (administrateur) -------------------------------------------------------------------

def _attributes(raw: list) -> dict:
    return {a["Name"]: a["Value"] for a in raw or []}


def _user_view(user: dict, role: str) -> dict:
    attrs = _attributes(user.get("Attributes") or user.get("UserAttributes"))
    created = user.get("UserCreateDate")
    return {"username": user["Username"], "email": attrs.get("email"), "role": role,
            "agency_id": attrs.get("custom:agency_id"), "enabled": user.get("Enabled", True),
            "status": user.get("UserStatus"), "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ") if created else None}


def _staff_role(username: str) -> str:
    """Rôle du personnel d'un compte ; 404 si le compte n'existe pas ou n'est pas un compte du personnel."""
    try:
        groups = [g["GroupName"] for g in COGNITO.admin_list_groups_for_user(
            UserPoolId=USER_POOL_ID, Username=username).get("Groups", [])]
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "UserNotFoundException":
            raise dc.ApiError(404, "USER_NOT_FOUND", "Compte introuvable.") from exc
        raise
    staff = [g for g in STAFF_GROUPS if g in groups]
    if not staff:
        raise dc.ApiError(404, "USER_NOT_FOUND", "Compte introuvable.")
    return staff[0]


def _not_self(event, username: str) -> None:
    user = dc.claims(event)
    if username in (user.get("sub"), user.get("cognito:username"), user.get("email")):
        raise dc.ApiError(409, "SELF_MODIFICATION", "Vous ne pouvez pas modifier ou supprimer votre propre compte.")


def list_users(event):
    dc.require_role(event, "ADMIN")
    users = []
    for group in STAFF_GROUPS:
        kwargs = {"UserPoolId": USER_POOL_ID, "GroupName": group}
        while True:
            page = COGNITO.list_users_in_group(**kwargs)
            users.extend(_user_view(u, group) for u in page.get("Users", []))
            if not page.get("NextToken"):
                break
            kwargs["NextToken"] = page["NextToken"]
    users.sort(key=lambda u: (STAFF_GROUPS.index(u["role"]), u["agency_id"] or "", u["email"] or ""))
    return dc.response(200, {"users": users})


def create_user(event):
    data = dv.validate(dv.parse_body(event), USER_SCHEMA, required=("email", "role", "temporary_password"))
    admin = dc.require_role(event, "ADMIN")
    if data["role"] != "ADMIN":
        if "agency_id" not in data:
            raise dv.ValidationError(["agency_id"])
        _require_agency(data["agency_id"])
    else:
        data.pop("agency_id", None)  # un administrateur n'est rattaché à aucune agence

    attributes = [{"Name": "email", "Value": data["email"]}, {"Name": "email_verified", "Value": "true"}]
    if data.get("agency_id"):
        attributes.append({"Name": "custom:agency_id", "Value": data["agency_id"]})
    try:
        created = COGNITO.admin_create_user(UserPoolId=USER_POOL_ID, Username=data["email"], UserAttributes=attributes,
                                            TemporaryPassword=data["temporary_password"], MessageAction="SUPPRESS")
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code == "UsernameExistsException":
            raise dc.ApiError(409, "USER_EXISTS", "Un compte existe déjà avec cet e-mail.") from exc
        if code == "InvalidPasswordException":
            raise dc.ApiError(400, "WEAK_PASSWORD", "Mot de passe provisoire trop faible : 8 caractères minimum, "
                                                    "avec majuscule, minuscule, chiffre et symbole.") from exc
        raise
    username = created["User"]["Username"]
    try:
        COGNITO.admin_add_user_to_group(UserPoolId=USER_POOL_ID, Username=username, GroupName=data["role"])
    except Exception:
        COGNITO.admin_delete_user(UserPoolId=USER_POOL_ID, Username=username)  # pas de compte sans rôle
        raise
    dc.log("staff_created", role=data["role"], agency_id=data.get("agency_id"), by=admin.get("sub"))
    return dc.response(201, _user_view(created["User"], data["role"]))


def update_user(event):
    username = dv.path_params(event, {"username": dv.username})["username"]
    data = dv.validate(dv.parse_body(event), USER_UPDATE_SCHEMA, at_least_one=True)
    dc.require_role(event, "ADMIN")
    _not_self(event, username)
    role = _staff_role(username)
    new_role = data.get("role", role)

    if new_role == "ADMIN":
        if "agency_id" in data:
            raise dv.ValidationError(["agency_id"])
    elif "agency_id" in data:
        _require_agency(data["agency_id"])
    elif role == "ADMIN":  # un administrateur qui devient agent ou responsable doit recevoir une agence
        raise dv.ValidationError(["agency_id"])

    if data.get("agency_id"):
        COGNITO.admin_update_user_attributes(UserPoolId=USER_POOL_ID, Username=username,
                                             UserAttributes=[{"Name": "custom:agency_id", "Value": data["agency_id"]}])
    elif new_role == "ADMIN" and role != "ADMIN":
        COGNITO.admin_delete_user_attributes(UserPoolId=USER_POOL_ID, Username=username,
                                             UserAttributeNames=["custom:agency_id"])
    if new_role != role:
        COGNITO.admin_add_user_to_group(UserPoolId=USER_POOL_ID, Username=username, GroupName=new_role)
        COGNITO.admin_remove_user_from_group(UserPoolId=USER_POOL_ID, Username=username, GroupName=role)
    if "enabled" in data:
        action = COGNITO.admin_enable_user if data["enabled"] else COGNITO.admin_disable_user
        action(UserPoolId=USER_POOL_ID, Username=username)

    user = COGNITO.admin_get_user(UserPoolId=USER_POOL_ID, Username=username)
    dc.log("staff_updated", username=username, fields=sorted(data))
    return dc.response(200, _user_view(user, new_role))


def delete_user(event):
    username = dv.path_params(event, {"username": dv.username})["username"]
    dc.require_role(event, "ADMIN")
    _not_self(event, username)
    _staff_role(username)
    COGNITO.admin_delete_user(UserPoolId=USER_POOL_ID, Username=username)
    dc.log("staff_deleted", username=username)
    return dc.response(204)


ROUTES = {
    ("/agencies", "POST"): create_agency,
    ("/agencies/{agency_id}", "PUT"): update_agency,
    ("/agencies/{agency_id}", "DELETE"): delete_agency,
    ("/agencies/{agency_id}/counters", "POST"): create_counter,
    ("/agencies/{agency_id}/counters/{counter_id}", "PUT"): update_counter,
    ("/agencies/{agency_id}/counters/{counter_id}", "DELETE"): delete_counter,
    ("/admin/users", "GET"): list_users,
    ("/admin/users", "POST"): create_user,
    ("/admin/users/{username}", "PATCH"): update_user,
    ("/admin/users/{username}", "DELETE"): delete_user,
}


def lambda_handler(event, context):
    return dc.dispatch(event, context, ROUTES)
