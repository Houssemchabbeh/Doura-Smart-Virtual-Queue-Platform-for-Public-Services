"""Tests du simulateur : comptes (moto Cognito/SNS), agent virtuel et burst contre les vraies Lambdas (moto).

Responsable : Houssem Eddine.
"""
import json
import random
import sys
import threading
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from api_events import AGENT_TUN, Context, event, seeded_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "simulator"))

import accounts  # noqa: E402
import burst  # noqa: E402
import flow  # noqa: E402
from stats import Stats, duplicates, format_report, gaps, percentile  # noqa: E402

AGENCY = "AG-TUN-03"
ROUTES = {  # route du simulateur -> (Lambda, ressource API Gateway, nom du paramètre de chemin)
    ("GET", "/agencies"): ("agencies", "/agencies"),
    ("GET", "/display"): ("display", "/display"),
    ("POST", "/tickets"): ("tickets", "/tickets"),
    ("DELETE", "/tickets/{id}"): ("tickets", "/tickets/{ticket_id}"),
    ("PATCH", "/tickets/{id}"): ("tickets", "/tickets/{ticket_id}"),
    ("POST", "/agencies/{id}/counters/{counter}/call-next"):
        ("queue", "/agencies/{agency_id}/counters/{counter_id}/call-next"),
}


class LocalApi:
    """Remplace le client HTTP : la route est servie directement par le handler Lambda (moto)."""

    def __init__(self, handlers, stats):
        self.handlers, self.stats, self.lock = handlers, stats, threading.Lock()

    def request(self, method, path, route, body=None, token=None, user=None):
        function, resource = ROUTES[(method, route)]
        path, _, query = path.partition("?")
        query = dict(q.split("=") for q in query.split("&")) if query else None
        parts = path.strip("/").split("/")
        params = None
        if resource.startswith("/tickets/"):
            params = {"ticket_id": parts[1]}
        elif "call-next" in resource:
            params = {"agency_id": parts[1], "counter_id": parts[3]}
        with self.lock:  # moto n'est pas garanti thread-safe
            ev = event(resource, method, params, body, user, query)
            resp = self.handlers[function].lambda_handler(ev, Context())
        self.stats.record(f"{method} {route}", resp["statusCode"], 1.0)
        return resp["statusCode"], (json.loads(resp["body"]) if resp["body"] else None)


class LocalSession:
    def __init__(self, claims):
        self.claims, self.email = claims, claims.get("email", claims["sub"])

    def call(self, api, method, path, route, body=None):
        return api.request(method, path, route, body, user=self.claims)


def citizen(i):
    return LocalSession({"sub": f"sub-sim-{i}", "cognito:groups": "CITIZEN", "email": f"sim.citoyen.{i}@doura.test"})


@pytest.fixture
def local():
    with seeded_aws("agencies", "tickets", "queue", "display") as (_, handlers):
        stats = Stats()
        api = LocalApi(handlers, stats)
        _, data = api.request("GET", "/agencies", "/agencies")
        yield api, stats, data["agencies"]


# --- statistiques -------------------------------------------------------------------------------------------

def test_percentiles_duplicates_and_gaps():
    values = list(range(1, 101))
    assert percentile(values, 50) == 50 and percentile(values, 95) == 95 and percentile(values, 100) == 100
    assert percentile([], 50) is None and percentile([7], 95) == 7
    assert duplicates(["A-001", "A-002", "A-001"]) == ["A-001"]
    assert gaps(["A-001", "A-002", "A-005"]) == [3, 4] and gaps([]) == []


def test_report_format():
    stats = Stats()
    stats.record("POST /tickets", 201, 120)
    stats.record("POST /tickets", 429, 30)
    stats.incr("tickets pris")
    stats.add("attente réelle (s)", 12.5)
    report = stats.report()
    assert report["routes"]["POST /tickets"]["statuses"] == {201: 1, 429: 1}
    assert stats.errors() == 1
    text = format_report(report, "Test")
    assert "POST /tickets" in text and "429x1" in text and "tickets pris : 1" in text


# --- comptes (setup / cleanup) ------------------------------------------------------------------------------

@pytest.fixture
def cognito(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "SIM_DIR", tmp_path)
    with mock_aws():
        cip = boto3.client("cognito-idp", region_name="us-east-1")
        sns = boto3.client("sns", region_name="us-east-1")
        pool_id = cip.create_user_pool(PoolName="doura-test-users", UsernameAttributes=["email"],
                                       Schema=[{"Name": "agency_id", "AttributeDataType": "String",
                                                "Mutable": True}])["UserPool"]["Id"]
        for group in ("CITIZEN", "AGENT", "MANAGER", "ADMIN"):
            cip.create_group(UserPoolId=pool_id, GroupName=group)
        topic = sns.create_topic(Name="doura-test-ticket-events")["TopicArn"]
        yield cip, sns, {"user_pool_id": pool_id, "ticket_topic_arn": topic}, tmp_path


AGENCIES = [{"agency_id": "AG-TUN-03", "counters": [{"counter_id": "C01"}, {"counter_id": "C02"}]},
            {"agency_id": "AG-SFX-02", "counters": [{"counter_id": "C01"}]}]


def _members(cip, pool_id, group):
    return {next(a["Value"] for a in u["Attributes"] if a["Name"] == "email")
            for u in cip.list_users_in_group(UserPoolId=pool_id, GroupName=group)["Users"]}


def test_setup_is_idempotent_and_cleanup_removes_sim_accounts(cognito, monkeypatch, capsys):
    cip, sns, outputs, folder = cognito
    monkeypatch.setenv("DOURA_SIM_TEAM_EMAILS", " Equipe+sim@exemple.tn ")
    monkeypatch.setenv("DOURA_SIM_TEAM_PASSWORD", "Equipe#Sim2026")

    state = accounts.setup(cip, sns, outputs, "test", AGENCIES, citizens=3)
    again = accounts.setup(cip, sns, outputs, "test", AGENCIES, citizens=3)
    assert len(again["citizens"]) == 3 and again["citizens"] == state["citizens"]
    assert set(again["agents"]) == {"AG-TUN-03#C01", "AG-TUN-03#C02", "AG-SFX-02#C01"}

    pool_id = outputs["user_pool_id"]
    assert _members(cip, pool_id, "AGENT") == {"sim.agent.ag-tun-03.c01@doura.test", "sim.agent.ag-tun-03.c02@doura.test",
                                               "sim.agent.ag-sfx-02.c01@doura.test"}
    assert _members(cip, pool_id, "CITIZEN") == {c["email"] for c in state["citizens"]} | {"equipe+sim@exemple.tn"}
    agent = cip.admin_get_user(UserPoolId=pool_id, Username="sim.agent.ag-sfx-02.c01@doura.test")
    assert {"Name": "custom:agency_id", "Value": "AG-SFX-02"} in agent["UserAttributes"]

    subs = sns.list_subscriptions_by_topic(TopicArn=outputs["ticket_topic_arn"])["Subscriptions"]
    assert [s["Endpoint"] for s in subs] == ["equipe+sim@exemple.tn"]  # une seule fois malgré le second setup
    policy = sns.get_subscription_attributes(SubscriptionArn=subs[0]["SubscriptionArn"])["Attributes"]["FilterPolicy"]
    assert json.loads(policy) == {"owner_sub": [again["team"][0]["sub"]]}

    output = capsys.readouterr().out
    assert all(c["password"] not in output for c in state["citizens"]) and "Equipe#Sim2026" not in output
    assert (folder / ".state-test.json").exists()

    accounts.cleanup(cip, sns, outputs, "test")
    assert _members(cip, pool_id, "AGENT") == set()
    assert _members(cip, pool_id, "CITIZEN") == {"equipe+sim@exemple.tn"}  # l'équipe reste sans --team
    accounts.cleanup(cip, sns, outputs, "test", team=True)
    assert _members(cip, pool_id, "CITIZEN") == set()
    assert sns.list_subscriptions_by_topic(TopicArn=outputs["ticket_topic_arn"])["Subscriptions"] == []


def test_team_requires_password(cognito, monkeypatch):
    cip, sns, outputs, _ = cognito
    monkeypatch.setenv("DOURA_SIM_TEAM_EMAILS", "equipe@exemple.tn")
    monkeypatch.delenv("DOURA_SIM_TEAM_PASSWORD", raising=False)
    with pytest.raises(SystemExit):
        accounts.setup(cip, sns, outputs, "test", [], citizens=1)


def test_generated_passwords_are_strong_and_distinct():
    passwords = {accounts.generate_password() for _ in range(50)}
    assert len(passwords) == 50
    for p in passwords:
        assert len(p) >= 12 and any(c.isupper() for c in p) and any(c.islower() for c in p)
        assert any(c.isdigit() for c in p) and any(not c.isalnum() for c in p)


# --- agent virtuel et journée simulée (vraies Lambdas) ------------------------------------------------------

def test_virtual_agent_cycle(local):
    api, stats, agencies = local
    agency = next(a for a in agencies if a["agency_id"] == AGENCY)
    counter = next(c for c in agency["counters"] if c.get("open"))
    agent, rng, stop = LocalSession(AGENT_TUN), random.Random(1), threading.Event()
    stop.set()  # pas d'attente réelle au guichet

    outcomes = [flow.serve_once(api, agent, agency, counter["counter_id"], 20, rng, stats, stop) for _ in range(12)]
    assert outcomes[-1] == "empty" and set(outcomes) <= {"served", "no_show", "empty"}  # file du seed vidée
    stats = Stats()

    sim = flow.Simulation(api, stats, agencies, [citizen(1)], {}, [], speed=20, arrivals=6, team_every=3,
                          agency_id=AGENCY, seed=1)
    letter = counter["services"][0]
    status, ticket = citizen(1).call(api, "POST", "/tickets", "/tickets",
                                     {"agency_id": AGENCY, "service": letter, "cin": flow.random_cin(rng)})
    assert status == 201
    sim.waiting[ticket["ticket_id"]] = citizen(1)
    outcome = flow.serve_once(api, agent, agency, counter["counter_id"], 20, rng, stats, stop, sim._called)
    assert outcome in ("served", "no_show") and ticket["ticket_id"] not in sim.waiting
    counters = stats.report()["counters"]
    assert counters["appelés"] == 1 and counters.get("servis", 0) + counters.get("absents", 0) == 1

    closed = {**agency, "counters": [{**c, "open": False} for c in agency["counters"]]}
    assert flow.open_letters(closed) == sorted(s["letter"] for s in agency["services"])


def test_simulation_cancels_waiting_tickets_on_stop(local):
    api, stats, agencies = local
    sim = flow.Simulation(api, stats, agencies, [citizen(1), citizen(2)], {}, [], speed=20, arrivals=6,
                          team_every=3, agency_id=AGENCY, seed=2)
    agency = sim.agencies[AGENCY]
    tickets = [sim.take_ticket(citizen(i % 2 + 1), agency) for i in range(4)]
    assert all(tickets) and len(sim.waiting) == 4
    sim.cancel_waiting()
    assert sim.waiting == {} and stats.report()["counters"]["annulés à l'arrêt"] == 4


def test_burst_has_no_duplicates(local):
    api, stats, agencies = local
    waiting = burst.waiting_counts(api, AGENCY)
    assert waiting["A"] == 8  # tickets du seed : le burst ne doit pas les appeler
    agency, letter, counters = burst.pick_target(agencies, lambda a: burst.waiting_counts(api, a), AGENCY)
    assert letter != "A"
    agents = {f"{AGENCY}#{c}": LocalSession({**AGENT_TUN, "sub": f"sub-agent-{c}"}) for c in counters}
    citizens = [citizen(i) for i in range(5)]
    checks = burst.run_burst(api, stats, agencies, citizens, agents, tickets=20, workers=4, callers=3,
                             agency_id=AGENCY, letter=letter, seed=3, log=lambda *_: None)
    assert checks["tickets_créés"] == 20 and checks["numéros_en_double"] == [] and checks["numéros_manquants"] == []
    assert checks["tickets_appelés"] == 20 and checks["appelés_deux_fois"] == [] and checks["non_appelés"] == []
    assert checks["autres_tickets_appelés"] == []
    assert checks["intègre"] is True
    # tout est clôturé : la file est de nouveau vide
    status, _ = agents[f"{AGENCY}#{counters[0]}"].call(api, "POST", f"/agencies/{AGENCY}/counters/{counters[0]}/call-next",
                                                       "/agencies/{id}/counters/{counter}/call-next")
    assert status == 204


def test_pick_target_refuses_busy_queues():
    agencies = [{"agency_id": AGENCY, "services": [{"letter": "A"}, {"letter": "B"}],
                 "counters": [{"counter_id": "C01", "open": True, "services": ["A", "B"]},
                              {"counter_id": "C02", "open": False, "services": ["B"]}]}]
    with pytest.raises(SystemExit):
        burst.pick_target(agencies, lambda _: {"A": 2})
    assert burst.pick_target(agencies, lambda _: {})[1:] == ("A", ["C01"])


def test_seconds_since_and_random_cin():
    assert flow.seconds_since("2020-01-01T00:00:00Z") > 0 and flow.seconds_since(None) is None
    cins = burst.distinct_cins(100, random.Random(4))
    assert len(set(cins)) == 100 and all(len(c) == 8 and c.isdigit() for c in cins)
