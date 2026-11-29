"""Notifications par e-mail au citoyen propriétaire du ticket (AWS simulé, moto).

Responsable : Houssem.
- signup (déclencheur Cognito PostConfirmation) : groupe CITIZEN + abonnement SNS filtré sur le sub.
- queue (CALLED) et tickets (SERVED, NO_SHOW, CANCELLED) publient directement sur SNS (doura_notify) avec
  l'attribut owner_sub ; grâce au filtre, seul le propriétaire du ticket reçoit le message.
Les abonnements e-mail sont remplacés ici par des files SQS : même mécanisme de filtre SNS, mais vérifiable.
"""
import json
import os

import boto3
from moto import mock_aws

from api_events import AGENT_TUN, CIN, CITIZEN, CITIZEN_2, call, event, seeded_aws
from conftest import load_handler

CALL_NEXT = "/agencies/{agency_id}/counters/{counter_id}/call-next"


def _env(out):
    return {"AGENCIES_TABLE": out["agencies_table"], "TICKETS_TABLE": out["tickets_table"],
            "CONTROL_TABLE": out["control_table"], "CIN_SALT": "sel-de-test"}


def _queue_for(sns, sqs, topic_arn, name, sub):
    url = sqs.create_queue(QueueName=name)["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    sns.subscribe(TopicArn=topic_arn, Protocol="sqs", Endpoint=arn,
                  Attributes={"FilterPolicy": json.dumps({"owner_sub": [sub]}), "RawMessageDelivery": "true"})
    return url


def _bodies(sqs, url):
    return [m["Body"] for m in sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10).get("Messages", [])]


def test_owner_is_emailed_when_called_served_and_cancelled():
    with seeded_aws() as (out, _):
        sns, sqs = boto3.client("sns", region_name="us-east-1"), boto3.client("sqs", region_name="us-east-1")
        topic = sns.create_topic(Name="doura-test-ticket-events")["TopicArn"]
        mine = _queue_for(sns, sqs, topic, "citoyen1", CITIZEN["sub"])
        other = _queue_for(sns, sqs, topic, "citoyen2", CITIZEN_2["sub"])
        os.environ["TOPIC_ARN"] = topic
        try:
            env = _env(out)
            tickets, queue = load_handler("tickets", env), load_handler("queue", env)

            # Service C : file vide dans le seed, traité uniquement par le guichet C03.
            body = {"agency_id": "AG-TUN-03", "service": "C", "cin": CIN}
            _, ticket = call(tickets, event("/tickets", "POST", body=body, user=CITIZEN))
            status, called = call(queue, event(CALL_NEXT, "POST", path={"agency_id": "AG-TUN-03", "counter_id": "C03"},
                                               user=AGENT_TUN))
            assert status == 200 and called["ticket_id"] == ticket["ticket_id"]
            status, _ = call(tickets, event("/tickets/{ticket_id}", "PATCH", path={"ticket_id": ticket["ticket_id"]},
                                            body={"status": "SERVED"}, user=AGENT_TUN))
            assert status == 200
            body = {"agency_id": "AG-TUN-03", "service": "D", "cin": CIN}
            _, second = call(tickets, event("/tickets", "POST", body=body, user=CITIZEN))
            call(tickets, event("/tickets/{ticket_id}", "DELETE", path={"ticket_id": second["ticket_id"]}, user=CITIZEN))
        finally:
            os.environ.pop("TOPIC_ARN", None)

        bodies = _bodies(sqs, mine)
        assert len(bodies) == 3, bodies
        assert any("C'est votre tour" in b and "guichet C03" in b for b in bodies)
        assert any("a été servi" in b for b in bodies)
        assert any("a été annulé" in b for b in bodies)
        assert _bodies(sqs, other) == [], "un autre citoyen ne doit rien recevoir"


def test_notification_failure_never_blocks_the_operation():
    with seeded_aws() as (out, _):
        os.environ["TOPIC_ARN"] = "arn:aws:sns:us-east-1:123456789012:topic-inexistant"
        try:
            env = _env(out)
            queue = load_handler("queue", env)
            status, called = call(queue, event(CALL_NEXT, "POST", path={"agency_id": "AG-TUN-03", "counter_id": "C01"},
                                               user=AGENT_TUN))
        finally:
            os.environ.pop("TOPIC_ARN", None)
        assert status == 200 and called["status"] == "CALLED"  # publication échouée, appel quand même effectué


def _signup_event(pool_id, username, sub, email, source="PostConfirmation_ConfirmSignUp"):
    return {"triggerSource": source, "userPoolId": pool_id, "userName": username,
            "request": {"userAttributes": {"sub": sub, "email": email}}}


def test_signup_adds_citizen_group_and_filtered_email_subscription():
    with mock_aws():
        cip = boto3.client("cognito-idp", region_name="us-east-1")
        sns = boto3.client("sns", region_name="us-east-1")
        pool_id = cip.create_user_pool(PoolName="p")["UserPool"]["Id"]
        cip.create_group(UserPoolId=pool_id, GroupName="CITIZEN")
        user = cip.admin_create_user(UserPoolId=pool_id, Username="amira@example.com",
                                     UserAttributes=[{"Name": "email", "Value": "amira@example.com"}])["User"]
        topic = sns.create_topic(Name="t")["TopicArn"]
        signup = load_handler("signup", {"TOPIC_ARN": topic})

        ev = _signup_event(pool_id, user["Username"], "sub-amira", "amira@example.com")
        assert signup.lambda_handler(ev, None) == ev  # Cognito exige que l'événement soit renvoyé

        groups = cip.admin_list_groups_for_user(UserPoolId=pool_id, Username=user["Username"])["Groups"]
        assert [g["GroupName"] for g in groups] == ["CITIZEN"]
        subs = sns.list_subscriptions_by_topic(TopicArn=topic)["Subscriptions"]
        assert [(s["Protocol"], s["Endpoint"]) for s in subs] == [("email", "amira@example.com")]
        attrs = sns.get_subscription_attributes(SubscriptionArn=subs[0]["SubscriptionArn"])["Attributes"]
        assert json.loads(attrs["FilterPolicy"]) == {"owner_sub": ["sub-amira"]}


def test_signup_ignores_other_triggers_and_never_raises():
    with mock_aws():
        sns = boto3.client("sns", region_name="us-east-1")
        topic = sns.create_topic(Name="t")["TopicArn"]
        signup = load_handler("signup", {"TOPIC_ARN": topic})
        forgot = _signup_event("us-east-1_x", "u", "s", "e@example.com", "PostConfirmation_ConfirmForgotPassword")
        assert signup.lambda_handler(forgot, None) == forgot
        assert sns.list_subscriptions_by_topic(TopicArn=topic)["Subscriptions"] == []
        broken = _signup_event("us-east-1_unknown", "u", "s", "e@example.com")  # erreur journalisée, pas levée
        assert signup.lambda_handler(broken, None) == broken
