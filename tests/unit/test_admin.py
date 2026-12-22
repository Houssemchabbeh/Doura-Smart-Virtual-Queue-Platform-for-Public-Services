"""Tests de la Lambda admin : agences, guichets et comptes du personnel (AWS simulé par moto).

Responsable : Houssem.
"""
import boto3
import pytest

from api_events import AGENT_TUN, CITIZEN, MANAGER_ARI, MANAGER_TUN, call, error_code, event, seeded_aws
from conftest import load_handler

ADMIN = {"sub": "sub-admin", "cognito:groups": "ADMIN", "email": "admin@doura.test"}
AGENCY = "/agencies/{agency_id}"
COUNTERS = "/agencies/{agency_id}/counters"
COUNTER = "/agencies/{agency_id}/counters/{counter_id}"
USERS = "/admin/users"
USER = "/admin/users/{username}"
NEW_AGENCY = {"agency_id": "AG-BIZ-04", "name": "Municipalité de Bizerte", "city": "Bizerte",
              "address": "Place de l'Hôtel de ville, Bizerte"}
PASSWORD = "Provisoire#2026"


@pytest.fixture
def env():
    with seeded_aws("agencies") as (outputs, handlers):
        cip = boto3.client("cognito-idp", region_name="us-east-1")
        pool_id = cip.create_user_pool(PoolName="doura-test-users", UsernameAttributes=["email"],
                                       Schema=[{"Name": "agency_id", "AttributeDataType": "String",
                                                "Mutable": True}])["UserPool"]["Id"]
        for group in ("CITIZEN", "AGENT", "MANAGER", "ADMIN"):
            cip.create_group(UserPoolId=pool_id, GroupName=group)
        admin = load_handler("admin", {"AGENCIES_TABLE": outputs["agencies_table"],
                                       "TICKETS_TABLE": outputs["tickets_table"], "USER_POOL_ID": pool_id})
        yield {"admin": admin, "agencies": handlers["agencies"], "cip": cip, "pool_id": pool_id}


def test_agency_lifecycle(env):
    admin, agencies = env["admin"], env["agencies"]
    status, body = call(admin, event("/agencies", "POST", body=NEW_AGENCY, user=ADMIN))
    assert status == 201 and body["agency_id"] == "AG-BIZ-04" and body["services"] == []

    status, body = call(admin, event("/agencies", "POST", body=NEW_AGENCY, user=ADMIN))
    assert status == 409 and error_code(body) == "AGENCY_EXISTS"

    one = {"agency_id": "AG-BIZ-04"}
    status, body = call(admin, event(AGENCY, "PUT", one, {"city": "  Bizerte-Nord "}, ADMIN))
    assert status == 200 and body["city"] == "Bizerte-Nord" and body["name"] == NEW_AGENCY["name"]

    status, body = call(agencies, event(AGENCY, "GET", one))
    assert status == 200 and body["city"] == "Bizerte-Nord"

    status, _ = call(admin, event(AGENCY, "DELETE", one, user=ADMIN))
    assert status == 204
    status, body = call(agencies, event(AGENCY, "GET", one))
    assert status == 404


def test_agency_routes_are_admin_only(env):
    admin = env["admin"]
    for user in (MANAGER_TUN, AGENT_TUN, CITIZEN):
        status, body = call(admin, event("/agencies", "POST", body=NEW_AGENCY, user=user))
        assert status == 403 and error_code(body) == "FORBIDDEN"
    status, body = call(admin, event("/agencies", "POST", body=NEW_AGENCY))
    assert status == 401
    status, body = call(admin, event("/agencies", "POST", body={**NEW_AGENCY, "agency_id": "bizerte"}, user=ADMIN))
    assert status == 400 and error_code(body) == "VALIDATION_ERROR"


def test_delete_agency_refused_while_citizens_wait(env):
    status, body = call(env["admin"], event(AGENCY, "DELETE", {"agency_id": "AG-TUN-03"}, user=ADMIN))
    assert status == 409 and error_code(body) == "AGENCY_HAS_WAITING_TICKETS"
    status, _ = call(env["admin"], event(AGENCY, "DELETE", {"agency_id": "AG-SFX-02"}, user=ADMIN))
    assert status == 204
    status, _ = call(env["admin"], event(AGENCY, "DELETE", {"agency_id": "AG-SFX-02"}, user=ADMIN))
    assert status == 404


def test_counter_crud_by_manager_and_admin(env):
    admin, agencies = env["admin"], env["agencies"]
    path = {"agency_id": "AG-TUN-03"}
    status, body = call(admin, event(COUNTERS, "POST", path, {"counter_id": "C05", "services": ["D", "A"]}, MANAGER_TUN))
    assert status == 201 and body == {"counter_id": "C05", "services": ["A", "D"], "open": True}

    status, body = call(admin, event(COUNTERS, "POST", path, {"counter_id": "C05", "services": ["A"]}, MANAGER_TUN))
    assert status == 409 and error_code(body) == "COUNTER_EXISTS"

    status, body = call(admin, event(COUNTERS, "POST", path, {"counter_id": "C06", "services": ["Z"]}, MANAGER_TUN))
    assert status == 400 and error_code(body) == "SERVICE_NOT_FOUND"

    one = {"agency_id": "AG-TUN-03", "counter_id": "C05"}
    status, body = call(admin, event(COUNTER, "PUT", one, {"open": False}, ADMIN))
    assert status == 200 and body["open"] is False and body["services"] == ["A", "D"]

    status, body = call(admin, event(COUNTER, "PUT", one, {"open": "non"}, MANAGER_TUN))
    assert status == 400

    status, body = call(admin, event(COUNTER, "PUT", one, {"open": True}, MANAGER_ARI))
    assert status == 403 and error_code(body) == "WRONG_AGENCY"
    status, body = call(admin, event(COUNTER, "PUT", one, {"open": True}, AGENT_TUN))
    assert status == 403 and error_code(body) == "FORBIDDEN"

    status, _ = call(admin, event(COUNTER, "DELETE", one, user=MANAGER_TUN))
    assert status == 204
    status, body = call(agencies, event(AGENCY, "GET", {"agency_id": "AG-TUN-03"}))
    assert "C05" not in [c["counter_id"] for c in body["counters"]]
    status, body = call(admin, event(COUNTER, "DELETE", one, user=MANAGER_TUN))
    assert status == 404 and error_code(body) == "COUNTER_NOT_FOUND"


def test_admin_manages_services_of_any_agency(env):
    service = {"letter": "E", "code": "PERMIS_BATIR", "name": "Permis de bâtir", "hours": "Lun-Ven 08:00-12:00",
               "avg_service_min": 10}
    status, body = call(env["agencies"], event("/agencies/{agency_id}/services", "POST", {"agency_id": "AG-SFX-02"},
                                               service, ADMIN))
    assert status == 201 and body["letter"] == "E"


def test_staff_account_lifecycle(env):
    admin = env["admin"]
    new = {"email": "Agent.Sfax@doura.test", "role": "AGENT", "agency_id": "AG-SFX-02", "temporary_password": PASSWORD}
    status, body = call(admin, event(USERS, "POST", body=new, user=ADMIN))
    assert status == 201 and body["email"] == "agent.sfax@doura.test" and body["role"] == "AGENT"
    assert body["agency_id"] == "AG-SFX-02" and PASSWORD not in str(body)
    assert body["status"] == "FORCE_CHANGE_PASSWORD"  # mot de passe à remplacer à la première connexion
    username = body["username"]

    status, body = call(admin, event(USERS, "POST", body=new, user=ADMIN))
    assert status == 409 and error_code(body) == "USER_EXISTS"

    status, body = call(admin, event(USERS, "GET", user=ADMIN))
    assert status == 200 and [u["email"] for u in body["users"]] == ["agent.sfax@doura.test"]

    one = {"username": username}
    status, body = call(admin, event(USER, "PATCH", one, {"role": "MANAGER", "agency_id": "AG-ARI-01"}, ADMIN))
    assert status == 200 and body["role"] == "MANAGER" and body["agency_id"] == "AG-ARI-01"
    groups = env["cip"].admin_list_groups_for_user(UserPoolId=env["pool_id"], Username=username)["Groups"]
    assert [g["GroupName"] for g in groups] == ["MANAGER"]

    status, body = call(admin, event(USER, "PATCH", one, {"enabled": False}, ADMIN))
    assert status == 200 and body["enabled"] is False

    status, _ = call(admin, event(USER, "DELETE", one, user=ADMIN))
    assert status == 204
    status, body = call(admin, event(USER, "DELETE", one, user=ADMIN))
    assert status == 404 and error_code(body) == "USER_NOT_FOUND"


def test_staff_account_rules(env):
    admin = env["admin"]
    no_agency = {"email": "agent@doura.test", "role": "AGENT", "temporary_password": PASSWORD}
    status, body = call(admin, event(USERS, "POST", body=no_agency, user=ADMIN))
    assert status == 400 and "agency_id" in body["error"]["message"]

    unknown = {**no_agency, "agency_id": "AG-XXX-99"}
    status, body = call(admin, event(USERS, "POST", body=unknown, user=ADMIN))
    assert status == 404 and error_code(body) == "AGENCY_NOT_FOUND"

    status, body = call(admin, event(USERS, "POST", body={**no_agency, "role": "CITIZEN", "agency_id": "AG-TUN-03"},
                                     user=ADMIN))
    assert status == 400

    status, body = call(admin, event(USERS, "GET", user=MANAGER_TUN))
    assert status == 403

    status, body = call(admin, event(USER, "DELETE", {"username": "sub-admin"}, user=ADMIN))
    assert status == 409 and error_code(body) == "SELF_MODIFICATION"


def test_citizen_accounts_are_not_managed_here(env):
    cip, pool_id = env["cip"], env["pool_id"]
    citizen = cip.admin_create_user(UserPoolId=pool_id, Username="citoyen@doura.test",
                                    MessageAction="SUPPRESS")["User"]["Username"]
    cip.admin_add_user_to_group(UserPoolId=pool_id, Username=citizen, GroupName="CITIZEN")
    status, body = call(env["admin"], event(USER, "DELETE", {"username": citizen}, user=ADMIN))
    assert status == 404
    status, body = call(env["admin"], event(USERS, "GET", user=ADMIN))
    assert body["users"] == []
