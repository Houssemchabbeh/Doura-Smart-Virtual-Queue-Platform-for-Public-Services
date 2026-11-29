"""Notification e-mail d'un changement de statut de ticket, publiée sur le topic SNS ticket-events.

Responsable : Houssem.
Appelée directement par les Lambdas qui changent le statut, juste après l'écriture conditionnelle :
    queue   : CALLED                       tickets : SERVED, NO_SHOW, CANCELLED
Pourquoi pas le Stream DynamoDB : dans AWS Academy Learner Lab, une politique de l'organisation (SCP) interdit
explicitement dynamodb:DescribeStream au rôle LabRole ; le déclencheur Stream -> Lambda est donc désactivé.
Réseau : les Lambdas sont dans le sous-réseau privé sans NAT ; SNS est joint par un endpoint d'interface du VPC
(infra/network.py).
Destinataire : l'attribut owner_sub (identifiant Cognito du propriétaire) est comparé à la politique de filtre de
chaque abonnement (posée à l'inscription par la Lambda signup) : seul le citoyen concerné reçoit l'e-mail.
Règle : une notification ne bloque jamais l'opération métier (délais courts, aucune exception propagée).
"""
import os

import boto3
from botocore.config import Config

import doura_common as dc
from doura_messages import build_message

NOTIFY_ON = ("CALLED", "SERVED", "NO_SHOW", "CANCELLED")
_CONFIG = Config(connect_timeout=2, read_timeout=3, retries={"max_attempts": 2, "mode": "standard"})
_client = None


def _sns():
    global _client
    if _client is None:
        _client = boto3.client("sns", config=_CONFIG)
    return _client


def ticket_status_changed(ticket: dict) -> bool:
    """Publie l'e-mail du nouveau statut du ticket ; renvoie True si le message a été publié."""
    topic_arn = os.environ.get("TOPIC_ARN")
    status = ticket.get("status")
    if not topic_arn or status not in NOTIFY_ON:
        return False
    try:
        subject, body = build_message(status, ticket)
        attributes = {
            "event_type": {"DataType": "String", "StringValue": f"TICKET_{status}"},
            "agency_id": {"DataType": "String", "StringValue": str(ticket.get("agency_id", "unknown"))},
        }
        if ticket.get("owner_sub"):  # absent pour les tickets de démonstration du seed
            attributes["owner_sub"] = {"DataType": "String", "StringValue": str(ticket["owner_sub"])}
        _sns().publish(TopicArn=topic_arn, Subject=subject, Message=body, MessageAttributes=attributes)
        dc.log("notification_sent", ticket=ticket.get("number"), agency_id=ticket.get("agency_id"), status=status)
        return True
    except Exception as exc:  # noqa: BLE001 - le ticket est déjà à jour : on journalise seulement
        dc.log("notification_failed", ticket=ticket.get("number"), status=status, error=str(exc)[:300])
        return False
