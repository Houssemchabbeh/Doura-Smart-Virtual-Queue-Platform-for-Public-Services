"""Textes des e-mails envoyés aux citoyens (utilisés par doura_notify).

Responsable : Adem.
Règle : seul le numéro de ticket identifie le citoyen ; aucune donnée personnelle (nom, CIN, téléphone).
L'objet reste en ASCII (sans accents) pour être compatible avec tous les clients e-mail.
"""

FOOTER = "Ce message est automatique, merci de ne pas y répondre."

TEMPLATES = {
    "CALLED": {
        "subject": "Doura - C'est votre tour : ticket {number}, guichet {counter_id}",
        "body": (
            "Bonjour,\n\n"
            "C'est votre tour ! Votre ticket {number} ({service}) est appelé au guichet {counter_id}.\n"
            "Présentez-vous dès maintenant au guichet.\n"
            "Agence : {agency_name}\n"
            "Heure d'appel : {when}\n\n" + FOOTER
        ),
    },
    "SERVED": {
        "subject": "Doura - Ticket {number} servi",
        "body": (
            "Bonjour,\n\n"
            "Votre ticket {number} pour le service {service} a été servi au guichet {counter_id}.\n"
            "Agence : {agency_name}\n"
            "Date : {when}\n\n"
            "Merci d'avoir utilisé Doura.\n" + FOOTER
        ),
    },
    "NO_SHOW": {
        "subject": "Doura - Ticket {number} : absence constatee",
        "body": (
            "Bonjour,\n\n"
            "Votre ticket {number} ({service}) a été appelé au guichet {counter_id}, "
            "mais vous ne vous êtes pas présenté(e).\n"
            "Agence : {agency_name}\n"
            "Date : {when}\n\n"
            "Vous pouvez reprendre un ticket depuis l'application Doura.\n" + FOOTER
        ),
    },
    "CANCELLED": {
        "subject": "Doura - Ticket {number} annule",
        "body": (
            "Bonjour,\n\n"
            "Votre ticket {number} pour le service {service} a été annulé.\n"
            "Agence : {agency_name}\n"
            "Date : {when}\n\n"
            "Vous pouvez reprendre un ticket à tout moment depuis l'application Doura.\n" + FOOTER
        ),
    },
}

WHEN_FIELD = {"CALLED": "called_at", "SERVED": "served_at", "NO_SHOW": "no_show_at", "CANCELLED": "cancelled_at"}


def _when(status: str, ticket: dict) -> str:
    """Date lisible (UTC) de l'événement : 2026-11-30T09:15:40Z -> 30/11/2026 09:15 UTC."""
    raw = ticket.get(WHEN_FIELD.get(status)) or ticket.get("updated_at") or ""
    if len(raw) >= 16 and raw[4] == "-" and "T" in raw:
        return f"{raw[8:10]}/{raw[5:7]}/{raw[0:4]} {raw[11:16]} UTC"
    return raw


def build_message(status: str, ticket: dict) -> tuple:
    """Renvoie (objet, corps) pour un ticket passé au statut donné."""
    template = TEMPLATES[status]
    values = {
        "number": ticket.get("number", "?"),
        "service": ticket.get("service", "?"),
        "counter_id": ticket.get("counter_id") or "-",
        "agency_name": ticket.get("agency_name") or ticket.get("agency_id", "?"),
        "when": _when(status, ticket),
    }
    return template["subject"].format(**values), template["body"].format(**values)
