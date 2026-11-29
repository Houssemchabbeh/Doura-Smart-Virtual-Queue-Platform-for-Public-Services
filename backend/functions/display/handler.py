"""Lambda display : GET /display?agency_id=AG-TUN-03 (public, utilisée par l'écran de la salle d'attente).

Responsable : Mouhamed.
Renvoie les 5 derniers tickets appelés de l'agence, avec leur guichet, et le nombre de personnes en attente
par service (utilisé par l'écran public et les espaces agent et responsable).
Index AgencyCalled de la table tickets : PK agency_id, SK called_at (seuls les tickets appelés y figurent).
Index WaitingQueue : PK queue_key (<agence>#<date>#<lettre>), Select=COUNT pour le nombre en attente.
"""
import os

import boto3
from boto3.dynamodb.conditions import Key

import doura_common as dc

DYNAMODB = boto3.resource("dynamodb")
TICKETS = DYNAMODB.Table(os.environ["TICKETS_TABLE"])
AGENCIES = DYNAMODB.Table(os.environ["AGENCIES_TABLE"])
LIMIT = 5


def _waiting_counts(agency_id: str) -> list:
    """Nombre de tickets WAITING aujourd'hui, pour chaque service de l'agence (ordre des lettres)."""
    day, _ = dc.today()
    services = AGENCIES.query(KeyConditionExpression=Key("agency_id").eq(agency_id)
                              & Key("item").begins_with("SERVICE#")).get("Items", [])
    result = []
    for service in sorted(services, key=lambda s: s.get("letter", "")):
        letter = service.get("letter")
        kwargs = {"IndexName": "WaitingQueue", "Select": "COUNT",
                  "KeyConditionExpression": Key("queue_key").eq(f"{agency_id}#{day}#{letter}")}
        count = 0
        while True:
            page = TICKETS.query(**kwargs)
            count += page.get("Count", 0)
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        result.append({"letter": letter, "service": service.get("code"), "name": service.get("name"),
                       "waiting": count})
    return result


def lambda_handler(event, context):
    agency_id = dc.query_param(event, "agency_id")
    if not agency_id:
        return dc.error(400, "VALIDATION_ERROR", "Paramètre agency_id obligatoire.", dc.request_id(context))

    agency = AGENCIES.get_item(Key={"agency_id": agency_id, "item": "META"}).get("Item")
    if not agency:
        return dc.error(404, "AGENCY_NOT_FOUND", f"Agence {agency_id} inconnue.", dc.request_id(context))

    page = TICKETS.query(
        IndexName="AgencyCalled",
        KeyConditionExpression=Key("agency_id").eq(agency_id),
        ScanIndexForward=False,  # le plus récent en premier
        Limit=LIMIT,
    )
    called = [{
        "number": t.get("number"),
        "service": t.get("service"),
        "counter_id": t.get("counter_id"),
        "status": t.get("status"),
        "called_at": t.get("called_at"),
    } for t in page.get("Items", [])]

    return dc.response(200, {
        "agency_id": agency_id,
        "agency_name": agency.get("name"),
        "called": called,
        "waiting": _waiting_counts(agency_id),
        "generated_at": dc.now_iso(),
    })
