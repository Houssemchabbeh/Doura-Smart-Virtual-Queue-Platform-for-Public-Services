"""Lambda signup : déclencheur Cognito « PostConfirmation », appelé quand un citoyen confirme son e-mail.

Responsable : Houssem.
1. Ajoute le nouvel utilisateur au groupe CITIZEN (l'inscription libre crée uniquement des citoyens ;
   agents et responsables sont créés par l'administration).
2. Abonne SON adresse e-mail au topic SNS ticket-events avec une politique de filtre sur SON identifiant
   Cognito (sub) : il ne reçoit que les notifications de ses propres tickets (appel, service, absence,
   annulation). SNS lui envoie d'abord un e-mail « Subscription Confirmation » à valider une seule fois.
Hors VPC (accès à Cognito et SNS sans NAT). Ne lève jamais d'exception : une erreur ici empêcherait la
confirmation du compte ; elle est journalisée (alarme CloudWatch) et l'événement est renvoyé tel quel.
L'adresse e-mail n'est jamais journalisée (seul le sub l'est).
"""
import json
import os

import boto3

import doura_common as dc

COGNITO = boto3.client("cognito-idp")
SNS = boto3.client("sns")
TOPIC_ARN = os.environ["TOPIC_ARN"]
CITIZEN_GROUP = "CITIZEN"


def filter_policy(sub: str) -> str:
    """Politique de filtre SNS : seuls les messages dont l'attribut owner_sub vaut ce sub sont livrés."""
    return json.dumps({"owner_sub": [sub]})


def lambda_handler(event, context):
    if event.get("triggerSource") != "PostConfirmation_ConfirmSignUp":
        return event  # ex. mot de passe oublié : rien à faire
    attributes = (event.get("request") or {}).get("userAttributes") or {}
    sub, email = attributes.get("sub"), attributes.get("email")

    try:
        COGNITO.admin_add_user_to_group(UserPoolId=event["userPoolId"], Username=event["userName"],
                                        GroupName=CITIZEN_GROUP)
        dc.log("citizen_registered", sub=sub)
    except Exception as exc:  # noqa: BLE001 - ne jamais bloquer la confirmation du compte
        dc.log("citizen_group_failed", sub=sub, error=str(exc)[:300])

    if sub and email:
        try:
            SNS.subscribe(TopicArn=TOPIC_ARN, Protocol="email", Endpoint=email,
                          Attributes={"FilterPolicy": filter_policy(sub)})
            dc.log("notifications_subscribed", sub=sub)
        except Exception as exc:  # noqa: BLE001
            dc.log("notifications_subscribe_failed", sub=sub, error=str(exc)[:300])
    return event
