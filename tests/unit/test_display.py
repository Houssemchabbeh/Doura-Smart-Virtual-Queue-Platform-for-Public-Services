"""Tests de la Lambda display (GET /display) : derniers appels et nombre en attente par service.

Responsable : Mouhamed.
"""
import json

from api_events import AGENT_TUN, CITIZEN, CIN, event, seeded_aws

DISPLAY = "/display"


def _display(handlers, ctx, agency="AG-TUN-03"):
    res = handlers["display"].lambda_handler(event(DISPLAY, "GET", query={"agency_id": agency}), ctx)
    return res["statusCode"], json.loads(res["body"] or "null")


def test_display_counts_waiting_tickets_per_service(lambda_context):
    with seeded_aws("display") as (_, handlers):
        status, body = _display(handlers, lambda_context)
    assert status == 200
    waiting = {s["letter"]: s["waiting"] for s in body["waiting"]}
    assert waiting == {"A": 8, "B": 0, "C": 0, "D": 0}  # seed : 8 tickets en attente pour le service A
    assert body["called"] == []


def test_display_updates_after_ticket_and_call(lambda_context):
    with seeded_aws("display", "tickets", "queue") as (_, handlers):
        handlers["tickets"].lambda_handler(
            event("/tickets", "POST", body={"agency_id": "AG-TUN-03", "service": "B", "cin": CIN}, user=CITIZEN),
            lambda_context)
        handlers["queue"].lambda_handler(
            event("/agencies/{agency_id}/counters/{counter_id}/call-next", "POST",
                  path={"agency_id": "AG-TUN-03", "counter_id": "C01"}, user=AGENT_TUN), lambda_context)
        status, body = _display(handlers, lambda_context)
    assert status == 200
    waiting = {s["letter"]: s["waiting"] for s in body["waiting"]}
    assert waiting["A"] == 7 and waiting["B"] == 1  # A-001 (le plus ancien) appelé au C01, B-001 attend
    assert body["called"][0]["number"] == "A-001" and body["called"][0]["counter_id"] == "C01"


def test_display_errors(lambda_context):
    with seeded_aws("display") as (_, handlers):
        missing = handlers["display"].lambda_handler(event(DISPLAY, "GET"), lambda_context)
        unknown, _ = _display(handlers, lambda_context, agency="AG-XXX-99")
    assert missing["statusCode"] == 400
    assert unknown == 404
