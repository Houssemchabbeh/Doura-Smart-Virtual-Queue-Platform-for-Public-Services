"""Cognito : user pool, app client, groupes et utilisateurs de test fictifs.

Responsable : Houssem.
Sorties : user_pool_id, user_pool_arn, user_pool_client_id.
Idempotent : le pool et le client sont retrouvés par leur nom ; groupes et utilisateurs ne sont créés que s'ils manquent.

attach_triggers() (après l'étape lambdas) : branche la Lambda signup sur l'événement PostConfirmation du pool
(inscription libre d'un citoyen -> groupe CITIZEN + abonnement à SES notifications) et met le message du code de
vérification en français.
"""
import os

from botocore.exceptions import ClientError

import common

GROUPS = {
    "CITIZEN": "Citoyens",
    "AGENT": "Agents de guichet",
    "MANAGER": "Responsables d'agence",
    "ADMIN": "Administrateurs de la plateforme",
}

# Données fictives uniquement (aucune vraie personne, aucun vrai CIN).
TEST_USERS = [
    {"email": "citoyen1@doura.test", "group": "CITIZEN", "agency_id": None},
    {"email": "citoyen2@doura.test", "group": "CITIZEN", "agency_id": None},
    {"email": "agent.tunis@doura.test", "group": "AGENT", "agency_id": "AG-TUN-03"},
    {"email": "agent.ariana@doura.test", "group": "AGENT", "agency_id": "AG-ARI-01"},
    {"email": "manager.tunis@doura.test", "group": "MANAGER", "agency_id": "AG-TUN-03"},
    {"email": "admin@doura.test", "group": "ADMIN", "agency_id": None},
]

# Mot de passe des comptes de démo : variable d'environnement, jamais commité.
TEST_PASSWORD = os.environ.get("DOURA_TEST_PASSWORD", "Doura#Demo2026")


def deploy(ctx: dict) -> dict:
    cip = ctx["session"].client("cognito-idp")
    pool_name = common.name(ctx, "users")

    pool_id = _find_pool(cip, pool_name)
    if pool_id:
        common.log("cognito", f"user pool {pool_name} existe déjà ({pool_id})")
    else:
        pool_id = _create_pool(cip, pool_name, ctx)
        common.log("cognito", f"user pool {pool_name} créé ({pool_id})")
    pool_arn = cip.describe_user_pool(UserPoolId=pool_id)["UserPool"]["Arn"]

    client_id = _ensure_client(cip, pool_id, common.name(ctx, "web"))
    for group, description in GROUPS.items():
        _ensure_group(cip, pool_id, group, description)
    for user in TEST_USERS:
        _ensure_user(cip, pool_id, user)

    return {"user_pool_id": pool_id, "user_pool_arn": pool_arn, "user_pool_client_id": client_id}


def _find_pool(cip, pool_name: str):
    for page in cip.get_paginator("list_user_pools").paginate(MaxResults=60):
        for pool in page["UserPools"]:
            if pool["Name"] == pool_name:
                return pool["Id"]
    return None


def _create_pool(cip, pool_name: str, ctx: dict) -> str:
    response = cip.create_user_pool(
        PoolName=pool_name,
        UsernameAttributes=["email"],
        AutoVerifiedAttributes=["email"],
        Policies={"PasswordPolicy": {
            "MinimumLength": 8, "RequireUppercase": True, "RequireLowercase": True,
            "RequireNumbers": True, "RequireSymbols": True,
        }},
        # agency_id permet de vérifier dans les Lambdas qu'un agent n'agit que sur son agence.
        Schema=[{"Name": "agency_id", "AttributeDataType": "String", "Mutable": True,
                 "StringAttributeConstraints": {"MinLength": "1", "MaxLength": "32"}}],
        AdminCreateUserConfig={"AllowAdminCreateUserOnly": False},
        UserPoolTags=common.tags(ctx),
    )
    return response["UserPool"]["Id"]


def _ensure_client(cip, pool_id: str, client_name: str) -> str:
    for page in cip.get_paginator("list_user_pool_clients").paginate(UserPoolId=pool_id, MaxResults=60):
        for client in page["UserPoolClients"]:
            if client["ClientName"] == client_name:
                common.log("cognito", f"app client {client_name} existe déjà")
                return client["ClientId"]
    response = cip.create_user_pool_client(
        UserPoolId=pool_id,
        ClientName=client_name,
        GenerateSecret=False,  # client web public (JavaScript dans le navigateur)
        ExplicitAuthFlows=["ALLOW_USER_PASSWORD_AUTH", "ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
        PreventUserExistenceErrors="ENABLED",
        AccessTokenValidity=1, IdTokenValidity=1, RefreshTokenValidity=1,
        TokenValidityUnits={"AccessToken": "hours", "IdToken": "hours", "RefreshToken": "days"},
    )
    common.log("cognito", f"app client {client_name} créé")
    return response["UserPoolClient"]["ClientId"]


def _ensure_group(cip, pool_id: str, group: str, description: str) -> None:
    try:
        cip.create_group(UserPoolId=pool_id, GroupName=group, Description=description)
        common.log("cognito", f"groupe {group} créé")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "GroupExistsException":
            raise


def _ensure_user(cip, pool_id: str, user: dict) -> None:
    email = user["email"]
    attributes = [{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}]
    if user["agency_id"]:
        attributes.append({"Name": "custom:agency_id", "Value": user["agency_id"]})
    try:
        cip.admin_create_user(UserPoolId=pool_id, Username=email, UserAttributes=attributes,
                              MessageAction="SUPPRESS")  # pas d'e-mail d'invitation
        cip.admin_set_user_password(UserPoolId=pool_id, Username=email,
                                    Password=TEST_PASSWORD, Permanent=True)
        common.log("cognito", f"utilisateur de test {email} créé")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "UsernameExistsException":
            raise
    # Idempotent : réaffecter un utilisateur à son groupe ne crée pas de doublon.
    cip.admin_add_user_to_group(UserPoolId=pool_id, Username=email, GroupName=user["group"])


# --- Inscription libre des citoyens : déclencheur PostConfirmation ---------------------------------------------

VERIFICATION_TEMPLATE = {
    "DefaultEmailOption": "CONFIRM_WITH_CODE",
    "EmailSubject": "Doura - votre code de verification",
    "EmailMessage": "Bienvenue sur Doura. Votre code de vérification est : {####}. "
                    "Saisissez-le sur la page d'inscription pour activer votre compte citoyen.",
}
# Paramètres que update_user_pool remettrait à leur valeur par défaut s'ils étaient omis : on les recopie.
_UPDATABLE = ("Policies", "DeletionProtection", "AutoVerifiedAttributes", "UserAttributeUpdateSettings",
              "MfaConfiguration", "DeviceConfiguration", "EmailConfiguration", "SmsConfiguration",
              "UserPoolTags", "AdminCreateUserConfig", "UserPoolAddOns", "AccountRecoverySetting")


def attach_triggers(ctx: dict) -> dict:
    common.require(ctx, "user_pool_id", "user_pool_arn", "functions")
    cip = ctx["session"].client("cognito-idp")
    lam = ctx["session"].client("lambda")
    pool_id = ctx["outputs"]["user_pool_id"]
    function_arn = ctx["outputs"]["functions"]["signup"]["arn"]

    # Autorise Cognito (ce pool uniquement) à invoquer la Lambda : politique de ressource, aucun rôle IAM créé.
    try:
        lam.add_permission(FunctionName=function_arn, StatementId="cognito-post-confirmation",
                           Action="lambda:InvokeFunction", Principal="cognito-idp.amazonaws.com",
                           SourceArn=ctx["outputs"]["user_pool_arn"])
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ResourceConflictException":
            raise

    pool = cip.describe_user_pool(UserPoolId=pool_id)["UserPool"]
    trigger_ok = (pool.get("LambdaConfig") or {}).get("PostConfirmation") == function_arn
    template_ok = (pool.get("VerificationMessageTemplate") or {}).get("EmailSubject") == VERIFICATION_TEMPLATE["EmailSubject"]
    if trigger_ok and template_ok:
        common.log("cognito", "déclencheur PostConfirmation déjà branché")
        return {}

    update = {k: pool[k] for k in _UPDATABLE if pool.get(k)}
    if "AdminCreateUserConfig" in update:  # paramètre obsolète refusé s'il est renvoyé avec la nouvelle forme
        update["AdminCreateUserConfig"] = {k: v for k, v in update["AdminCreateUserConfig"].items()
                                           if k != "UnusedAccountValidityDays"}
    update["LambdaConfig"] = {**(pool.get("LambdaConfig") or {}), "PostConfirmation": function_arn}
    update["VerificationMessageTemplate"] = VERIFICATION_TEMPLATE
    cip.update_user_pool(UserPoolId=pool_id, **update)
    common.log("cognito", "déclencheur PostConfirmation -> Lambda signup branché ; e-mail de code en français")
    return {}
