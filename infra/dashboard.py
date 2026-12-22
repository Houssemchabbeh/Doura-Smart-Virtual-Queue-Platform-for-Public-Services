"""CloudWatch : tableau de bord de supervision et conservation des journaux des Lambdas.

Responsable : Houssem Eddine.
Sorties : dashboard_name, dashboard_url.

Tableau de bord doura-<stage> :
- activité : tickets pris, appelés, servis, absents, annulés (total sur la période et courbe par 5 min) ;
- attente : attente moyenne et maximale avant l'appel, durée moyenne au guichet (métriques EMF, doura_metrics.py) ;
- tickets pris par agence (expression SEARCH : une courbe par agence, y compris les agences créées plus tard) ;
- technique : erreurs et durée des Lambdas, requêtes, erreurs 4XX/5XX et latence de l'API ;
- état des alarmes et dernières erreurs des journaux (CloudWatch Logs Insights).
Journaux : chaque groupe /aws/lambda/doura-<stage>-* est créé s'il manque, avec une conservation de 14 jours.
Idempotent : put_dashboard remplace le tableau de même nom ; put_retention_policy aussi.
"""
import json

from botocore.exceptions import ClientError

import common

RETENTION_DAYS = 14
PERIOD = 300  # 5 minutes : assez fin pour voir une démonstration en direct
COUNTS = [("TicketsCreated", "Pris"), ("TicketsCalled", "Appelés"), ("TicketsServed", "Servis"),
          ("TicketsNoShow", "Absents"), ("TicketsCancelled", "Annulés")]


def deploy(ctx: dict) -> dict:
    common.require(ctx, "functions", "api_id")
    functions = [f["name"] for f in ctx["outputs"]["functions"].values()]
    log_groups = [f"/aws/lambda/{name}" for name in functions]
    _ensure_log_groups(ctx["session"].client("logs"), log_groups)

    cw = ctx["session"].client("cloudwatch")
    alarm_arns = [a["AlarmArn"] for a in cw.describe_alarms(AlarmNamePrefix=common.name(ctx, ""))["MetricAlarms"]]
    name = common.name(ctx, "supervision")
    body = build(ctx["stage"], ctx["region"], functions, common.name(ctx, "api"), alarm_arns, log_groups)
    result = cw.put_dashboard(DashboardName=name, DashboardBody=json.dumps(body))
    for message in result.get("DashboardValidationMessages", []):
        common.log("dashboard", f"avertissement : {message.get('Message')}")
    url = f"https://{ctx['region']}.console.aws.amazon.com/cloudwatch/home?region={ctx['region']}#dashboards/dashboard/{name}"
    common.log("dashboard", f"tableau de bord {name} publié ({len(body['widgets'])} widgets)")
    return {"dashboard_name": name, "dashboard_url": url}


def _ensure_log_groups(logs, names: list) -> None:
    for group in names:
        try:
            logs.create_log_group(logGroupName=group)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ResourceAlreadyExistsException":
                raise
        logs.put_retention_policy(logGroupName=group, retentionInDays=RETENTION_DAYS)
    common.log("dashboard", f"{len(names)} groupes de journaux, conservation {RETENTION_DAYS} jours")


def build(stage: str, region: str, functions: list, api_name: str, alarm_arns: list, log_groups: list) -> dict:
    """Corps JSON du tableau de bord (fonction pure, testée sans AWS)."""
    ns = f"Doura/{stage}"
    widgets = []

    def add(x, y, w, h, kind, props):
        widgets.append({"type": kind, "x": x, "y": y, "width": w, "height": h, "properties": props})

    def metric_props(title, metrics, **extra):
        props = {"title": title, "region": region, "metrics": metrics, "period": PERIOD}
        props.update(extra)
        return props

    add(0, 0, 24, 2, "text", {"markdown": f"## Doura · supervision (stage {stage})\n"
                                          "Activité des files d'attente, temps d'attente et santé technique. "
                                          "Les métriques métier apparaissent dès le premier ticket."})

    # Activité
    add(0, 2, 24, 4, "metric", metric_props(
        "Tickets sur la période", [[ns, m, "Stage", stage, {"label": label, "stat": "Sum"}] for m, label in COUNTS],
        view="singleValue", setPeriodToTimeRange=True))
    add(0, 6, 12, 6, "metric", metric_props(
        "Tickets par 5 minutes", [[ns, m, "Stage", stage, {"label": label, "stat": "Sum"}] for m, label in COUNTS],
        view="timeSeries", stacked=False))
    add(12, 6, 12, 6, "metric", metric_props("Attente et durée au guichet (minutes)", [
        [ns, "WaitMinutes", "Stage", stage, {"label": "Attente moyenne avant l'appel", "stat": "Average"}],
        [ns, "WaitMinutes", "Stage", stage, {"label": "Attente maximale", "stat": "Maximum"}],
        [ns, "ServiceMinutes", "Stage", stage, {"label": "Durée moyenne au guichet", "stat": "Average"}],
    ], view="timeSeries", yAxis={"left": {"min": 0}}))
    add(0, 12, 12, 6, "metric", metric_props("Tickets pris par agence", [[{
        "expression": f"SEARCH('{{{ns},AgencyId,Stage}} MetricName=\"TicketsCreated\"', 'Sum', {PERIOD})",
        "id": "byagency", "label": ""}]], view="timeSeries"))
    add(12, 12, 12, 6, "metric", metric_props("Attente moyenne par agence (minutes)", [[{
        "expression": f"SEARCH('{{{ns},AgencyId,Stage}} MetricName=\"WaitMinutes\"', 'Average', {PERIOD})",
        "id": "waitbyagency", "label": ""}]], view="timeSeries", yAxis={"left": {"min": 0}}))

    # Technique
    add(0, 18, 8, 6, "metric", metric_props(
        "Erreurs des Lambdas", [["AWS/Lambda", "Errors", "FunctionName", f, {"stat": "Sum", "label": f.split("-")[-1]}]
                                for f in functions], view="timeSeries"))
    add(8, 18, 8, 6, "metric", metric_props(
        "Durée des Lambdas (p95, ms)", [["AWS/Lambda", "Duration", "FunctionName", f, {"stat": "p95", "label": f.split("-")[-1]}]
                                        for f in functions], view="timeSeries"))
    add(16, 18, 8, 6, "metric", metric_props("API : requêtes et erreurs", [
        ["AWS/ApiGateway", "Count", "ApiName", api_name, {"stat": "Sum", "label": "Requêtes"}],
        ["AWS/ApiGateway", "4XXError", "ApiName", api_name, {"stat": "Sum", "label": "Erreurs 4XX"}],
        ["AWS/ApiGateway", "5XXError", "ApiName", api_name, {"stat": "Sum", "label": "Erreurs 5XX"}],
        ["AWS/ApiGateway", "Latency", "ApiName", api_name, {"stat": "p95", "label": "Latence p95 (ms)", "yAxis": "right"}],
    ], view="timeSeries"))
    if alarm_arns:
        add(0, 24, 8, 6, "alarm", {"title": "État des alarmes", "alarms": alarm_arns[:100], "sortBy": "stateUpdatedTimestamp"})
    sources = " | ".join(f"SOURCE '{g}'" for g in log_groups)
    add(8 if alarm_arns else 0, 24, 16 if alarm_arns else 24, 6, "log", {
        "title": "Dernières erreurs (journaux des Lambdas)", "region": region, "view": "table",
        "query": f"{sources} | fields @timestamp, event, error_type, error, detail, @log "
                 "| filter event like /error|failed/ or @message like /Task timed out/ "
                 "| sort @timestamp desc | limit 20"})
    return {"start": "-PT3H", "periodOverride": "inherit", "widgets": widgets}
