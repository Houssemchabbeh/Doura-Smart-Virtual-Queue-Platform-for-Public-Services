"""Tests des métriques métier (EMF) et du tableau de bord CloudWatch.

Responsable : Houssem Eddine.
"""
import json

import pytest

import dashboard
import doura_metrics as dm
from api_events import AGENT_TUN, CIN, CITIZEN, call, event, seeded_aws


def _emf_lines(captured: str) -> list:
    return [json.loads(line) for line in captured.splitlines() if line.startswith('{"_aws"')]


def test_emf_record_format(monkeypatch, capsys):
    monkeypatch.setenv("STAGE", "demo")
    record = dm.emit("AG-TUN-03", counts={"TicketsCalled": 1}, values={"WaitMinutes": 12.345})
    line = json.loads(capsys.readouterr().out.strip())
    assert line == record
    spec = line["_aws"]["CloudWatchMetrics"][0]
    assert spec["Namespace"] == "Doura/demo"
    assert spec["Dimensions"] == [["Stage"], ["Stage", "AgencyId"]]
    assert {m["Name"] for m in spec["Metrics"]} == {"TicketsCalled", "WaitMinutes"}
    assert line["Stage"] == "demo" and line["AgencyId"] == "AG-TUN-03"
    assert line["TicketsCalled"] == 1 and line["WaitMinutes"] == 12.35
    assert isinstance(line["_aws"]["Timestamp"], int)


def test_status_metrics():
    called = dm.ticket_status_changed({"agency_id": "AG-TUN-03", "status": "CALLED",
                                       "created_at": "2026-12-22T08:00:00Z", "called_at": "2026-12-22T08:12:30Z"})
    assert called["TicketsCalled"] == 1 and called["WaitMinutes"] == 12.5
    served = dm.ticket_status_changed({"agency_id": "AG-TUN-03", "status": "SERVED",
                                       "called_at": "2026-12-22T08:12:30Z", "served_at": "2026-12-22T08:16:30Z"})
    assert served["TicketsServed"] == 1 and served["ServiceMinutes"] == 4.0
    assert "WaitMinutes" not in dm.ticket_status_changed({"agency_id": "A", "status": "CALLED", "created_at": "?"})
    assert dm.ticket_status_changed({"status": "WAITING"}) == {}


def test_metrics_never_break_the_request():
    assert dm.emit("AG-TUN-03", counts={"TicketsCreated": object()}) == {}
    assert dm.minutes_between(None, "2026-12-22T08:00:00Z") is None


def test_ticket_flow_emits_metrics_without_personal_data(capsys):
    with seeded_aws("tickets", "queue") as (_, h):
        body = {"agency_id": "AG-TUN-03", "service": "C", "cin": CIN}
        status, ticket = call(h["tickets"], event("/tickets", "POST", body=body, user=CITIZEN))
        assert status == 201
        call(h["queue"], event("/agencies/{agency_id}/counters/{counter_id}/call-next", "POST",
                               {"agency_id": "AG-TUN-03", "counter_id": "C03"}, user=AGENT_TUN))
        call(h["tickets"], event("/tickets/{ticket_id}", "PATCH", {"ticket_id": ticket["ticket_id"]},
                                 {"status": "SERVED"}, AGENT_TUN))
    out = capsys.readouterr().out
    names = [k for line in _emf_lines(out) for k in ("TicketsCreated", "TicketsCalled", "TicketsServed") if k in line]
    assert names == ["TicketsCreated", "TicketsCalled", "TicketsServed"]
    assert all("WaitMinutes" in line for line in _emf_lines(out) if "TicketsCalled" in line)
    assert CIN not in out and "cin_hash" not in out and CITIZEN["sub"] not in out


@pytest.fixture
def body():
    return dashboard.build("demo", "us-east-1", ["doura-demo-tickets", "doura-demo-queue"], "doura-demo-api",
                           ["arn:aws:cloudwatch:us-east-1:1:alarm:doura-demo-tickets-errors"],
                           ["/aws/lambda/doura-demo-tickets", "/aws/lambda/doura-demo-queue"])


def test_dashboard_layout(body):
    widgets = body["widgets"]
    assert all(w["x"] + w["width"] <= 24 for w in widgets), "un widget dépasse la grille de 24 colonnes"
    text = json.dumps(body)
    for metric in ("TicketsCreated", "TicketsServed", "WaitMinutes", "ServiceMinutes", "5XXError", "Duration"):
        assert metric in text
    assert "Doura/demo" in text and "doura-demo-api" in text
    log = [w for w in widgets if w["type"] == "log"][0]
    assert log["properties"]["query"].startswith("SOURCE '/aws/lambda/doura-demo-tickets' | SOURCE ")
    assert [w for w in widgets if w["type"] == "alarm"]
