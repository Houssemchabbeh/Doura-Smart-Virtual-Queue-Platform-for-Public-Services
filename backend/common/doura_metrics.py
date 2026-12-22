"""Métriques métier de Doura, publiées dans CloudWatch au format EMF (Embedded Metric Format).

Responsable : Houssem Eddine.
Une ligne JSON écrite sur la sortie standard de la Lambda est transformée par CloudWatch Logs en métrique, sans
appel à l'API CloudWatch : les Lambdas du sous-réseau privé (sans NAT ni endpoint CloudWatch) peuvent donc en
publier. Espace de noms : Doura/<stage> ; dimensions : Stage, et Stage + AgencyId.

Métriques (tableau de bord infra/dashboard.py) :
    TicketsCreated, TicketsCalled, TicketsServed, TicketsNoShow, TicketsCancelled   (Count)
    WaitMinutes      attente entre la prise du ticket et l'appel au guichet          (None, en minutes)
    ServiceMinutes   durée au guichet, entre l'appel et « servi »                   (None, en minutes)
Règle : une métrique ne bloque jamais l'opération métier (aucune exception propagée). Aucune donnée personnelle.
"""
import json
import os
import time
from datetime import datetime

STATUS_METRICS = {"CALLED": "TicketsCalled", "SERVED": "TicketsServed", "NO_SHOW": "TicketsNoShow",
                  "CANCELLED": "TicketsCancelled"}


def namespace() -> str:
    return f"Doura/{os.environ.get('STAGE', 'local')}"


def emit(agency_id: str, counts: dict = None, values: dict = None) -> dict:
    """Écrit une ligne EMF : counts {nom: nombre} (Count), values {nom: minutes} (None). Renvoie la ligne."""
    try:
        metrics = [{"Name": k, "Unit": "Count"} for k in (counts or {})]
        metrics += [{"Name": k, "Unit": "None"} for k in (values or {})]
        if not metrics:
            return {}
        record = {
            "_aws": {"Timestamp": int(time.time() * 1000), "CloudWatchMetrics": [{
                "Namespace": namespace(),
                "Dimensions": [["Stage"], ["Stage", "AgencyId"]],
                "Metrics": metrics,
            }]},
            "Stage": os.environ.get("STAGE", "local"),
            "AgencyId": agency_id or "unknown",
            **(counts or {}),
            **{k: round(float(v), 2) for k, v in (values or {}).items()},
        }
        print(json.dumps(record), flush=True)  # ligne JSON brute : obligatoire pour l'EMF
        return record
    except Exception:  # noqa: BLE001 - une métrique ne doit jamais faire échouer la requête
        return {}


def minutes_between(start_iso: str, end_iso: str):
    """Minutes entre deux dates ISO (…Z) ; None si l'une manque ou est illisible."""
    try:
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        delta = datetime.strptime(end_iso, fmt) - datetime.strptime(start_iso, fmt)
        return max(0.0, delta.total_seconds() / 60)
    except (TypeError, ValueError):
        return None


def ticket_created(ticket: dict) -> dict:
    return emit(ticket.get("agency_id"), counts={"TicketsCreated": 1})


def ticket_status_changed(ticket: dict) -> dict:
    """Compteur du nouveau statut, avec l'attente (appel) ou la durée au guichet (service)."""
    status = ticket.get("status")
    if status not in STATUS_METRICS:
        return {}
    values = {}
    if status == "CALLED":
        wait = minutes_between(ticket.get("created_at"), ticket.get("called_at"))
        if wait is not None:
            values["WaitMinutes"] = wait
    elif status == "SERVED":
        service = minutes_between(ticket.get("called_at"), ticket.get("served_at"))
        if service is not None:
            values["ServiceMinutes"] = service
    return emit(ticket.get("agency_id"), counts={STATUS_METRICS[status]: 1}, values=values)
