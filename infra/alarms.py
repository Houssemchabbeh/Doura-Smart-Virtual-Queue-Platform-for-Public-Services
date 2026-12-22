"""CloudWatch : alarmes avec alerte e-mail sur le topic alerts (abonnés : DOURA_ALERT_EMAILS, voir sns.py).

Responsable : Houssem Eddine.
- une alarme d'erreurs par Lambda : au moins 1 erreur sur 5 minutes ;
- api-5xx : au moins 5 erreurs serveur de l'API sur 5 minutes ;
- wait-high : attente moyenne avant l'appel supérieure à 30 minutes sur 15 minutes (métrique métier EMF).
Pas de données = OK (fonction non appelée, aucun ticket appelé).
Idempotent : put_metric_alarm remplace l'alarme du même nom.
"""
import common

WAIT_ALARM_MIN = 30


def deploy(ctx: dict) -> dict:
    common.require(ctx, "functions", "alerts_topic_arn")
    cw = ctx["session"].client("cloudwatch")
    names = []
    for key, function in ctx["outputs"]["functions"].items():
        alarm_name = common.name(ctx, f"{key}-errors")
        cw.put_metric_alarm(
            AlarmName=alarm_name,
            AlarmDescription=f"Erreurs de la Lambda {function['name']}",
            Namespace="AWS/Lambda", MetricName="Errors",
            Dimensions=[{"Name": "FunctionName", "Value": function["name"]}],
            Statistic="Sum", Period=300, EvaluationPeriods=1, Threshold=1,
            ComparisonOperator="GreaterThanOrEqualToThreshold", TreatMissingData="notBreaching",
            AlarmActions=[ctx["outputs"]["alerts_topic_arn"]],
            Tags=common.tag_list(ctx),
        )
        names.append(alarm_name)
    topic = ctx["outputs"]["alerts_topic_arn"]
    if ctx["outputs"].get("api_id"):
        names.append(_put(cw, ctx, "api-5xx", "Erreurs serveur de l'API (5XX)", topic,
                          Namespace="AWS/ApiGateway", MetricName="5XXError",
                          Dimensions=[{"Name": "ApiName", "Value": common.name(ctx, "api")}],
                          Statistic="Sum", Period=300, EvaluationPeriods=1, Threshold=5))
    names.append(_put(cw, ctx, "wait-high", "Attente moyenne avant l'appel supérieure à 30 minutes", topic,
                      Namespace=f"Doura/{ctx['stage']}", MetricName="WaitMinutes",
                      Dimensions=[{"Name": "Stage", "Value": ctx["stage"]}],
                      Statistic="Average", Period=300, EvaluationPeriods=3, DatapointsToAlarm=3, Threshold=WAIT_ALARM_MIN))

    # Alarmes de fonctions supprimées (ex. ancienne Lambda notifier) : retirées pour ne pas rester orphelines.
    stale = [a["AlarmName"] for a in cw.describe_alarms(AlarmNamePrefix=common.name(ctx, ""))["MetricAlarms"]
             if a["AlarmName"].endswith("-errors") and a["AlarmName"] not in names]
    if stale:
        cw.delete_alarms(AlarmNames=stale)
        common.log("alarms", f"alarmes obsolètes supprimées : {', '.join(stale)}")
    common.log("alarms", f"{len(names)} alarmes configurées")
    return {"alarms": names}


def _put(cw, ctx: dict, short: str, description: str, topic: str, **metric) -> str:
    alarm_name = common.name(ctx, short)
    cw.put_metric_alarm(AlarmName=alarm_name, AlarmDescription=description,
                        ComparisonOperator="GreaterThanOrEqualToThreshold" if short != "wait-high" else "GreaterThanThreshold",
                        TreatMissingData="notBreaching", AlarmActions=[topic], OKActions=[topic],
                        Tags=common.tag_list(ctx), **metric)
    return alarm_name
