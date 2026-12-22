"""Simulateur Doura : comptes fictifs, journée d'agence accélérée et test de charge sur un stage déployé.

Responsable : Houssem Eddine.
Usage (depuis la racine du dépôt) :
  python simulator/simulate.py --stage test setup --citizens 30
  python simulator/simulate.py --stage test run --minutes 10 --speed 20 --arrivals 6 [--agency AG-TUN-03]
  python simulator/simulate.py --stage test burst --tickets 50 --workers 10 --callers 4
  python simulator/simulate.py --stage test cleanup [--team]
Rien n'est codé en dur : agences, services et guichets sont lus depuis GET /agencies ; les adresses de l'équipe
viennent de DOURA_SIM_TEAM_EMAILS et DOURA_SIM_TEAM_PASSWORD. setup et cleanup utilisent les identifiants du lab.
"""
import argparse
import json
import sys
from pathlib import Path

import boto3

SIM_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SIM_DIR))

import accounts  # noqa: E402
import burst  # noqa: E402
import flow  # noqa: E402
from client import Api, Session, cognito_public  # noqa: E402
from stats import Stats, format_report, save_report  # noqa: E402

REGION = "us-east-1"
REPORTS_DIR = SIM_DIR / "reports"


def load_outputs(stage: str) -> dict:
    path = SIM_DIR.parent / "infra" / f"outputs-{stage}.json"
    if not path.exists():
        sys.exit(f"{path} introuvable : déployez d'abord le stage {stage} (python infra/deploy.py --stage {stage}).")
    return json.loads(path.read_text())


def fetch_agencies(api: Api) -> list:
    status, data = api.request("GET", "/agencies", "/agencies")
    if status != 200:
        sys.exit(f"GET /agencies a répondu {status} : API indisponible ?")
    return data.get("agencies", [])


def sessions(outputs: dict, stage: str) -> tuple:
    state = accounts.load_state(stage)
    if not state["citizens"]:
        sys.exit("Aucun citoyen fictif : lancez d'abord la commande setup.")
    cip, client_id = cognito_public(REGION), outputs["user_pool_client_id"]
    citizens = [Session(cip, client_id, c["email"], c["password"]) for c in state["citizens"]]
    agents = {key: Session(cip, client_id, a["email"], a["password"]) for key, a in state["agents"].items()}
    password = accounts.team_password()
    team = [Session(cip, client_id, t["email"], password) for t in state["team"]] if password else []
    return citizens, agents, team


def finish(stats: Stats, title: str, name: str, extra: dict = None) -> None:
    report = stats.report()
    if extra:
        report["checks"] = extra
    print(format_report(report, title))
    print(f"\nRapport : {save_report(report, REPORTS_DIR, name)}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Simulateur de charge Doura")
    parser.add_argument("--stage", default="test")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("setup", help="crée les citoyens fictifs, les agents virtuels et les comptes de l'équipe")
    p.add_argument("--citizens", type=int, default=30)

    p = sub.add_parser("run", help="journée d'agence en temps accéléré")
    p.add_argument("--minutes", type=float, default=10, help="durée réelle")
    p.add_argument("--speed", type=float, default=20, help="1 minute réelle = SPEED minutes simulées")
    p.add_argument("--arrivals", type=float, default=6, help="arrivées de citoyens par minute réelle")
    p.add_argument("--agency", help="limiter à une agence (ex. AG-TUN-03)")
    p.add_argument("--team-every", type=float, default=3, help="minutes entre deux tickets de l'équipe")
    p.add_argument("--seed", type=int)

    p = sub.add_parser("burst", help="test de charge : doublons et double appel")
    p.add_argument("--tickets", type=int, default=50)
    p.add_argument("--workers", type=int, default=10)
    p.add_argument("--callers", type=int, default=4)
    p.add_argument("--agency")
    p.add_argument("--service", help="lettre du service (ex. A)")
    p.add_argument("--seed", type=int)

    p = sub.add_parser("cleanup", help="supprime les comptes sim.*")
    p.add_argument("--team", action="store_true", help="supprime aussi les comptes de l'équipe et leurs abonnements")

    args = parser.parse_args(argv)
    outputs = load_outputs(args.stage)
    stats = Stats()
    api = Api(outputs["api_url"], stats)

    if args.command in ("setup", "cleanup"):
        cip, sns = boto3.client("cognito-idp", region_name=REGION), boto3.client("sns", region_name=REGION)
        if args.command == "setup":
            accounts.setup(cip, sns, outputs, args.stage, fetch_agencies(api), args.citizens)
        else:
            accounts.cleanup(cip, sns, outputs, args.stage, team=args.team)
        return 0

    agencies = fetch_agencies(api)
    citizens, agents, team = sessions(outputs, args.stage)
    if args.command == "run":
        sim = flow.Simulation(api, stats, agencies, citizens, agents, team, speed=args.speed, arrivals=args.arrivals,
                              team_every=args.team_every, agency_id=args.agency, seed=args.seed)
        sim.run(args.minutes)
        finish(stats, "Simulation", "run")
        return 1 if stats.errors() else 0

    checks = burst.run_burst(api, stats, agencies, citizens, agents, tickets=args.tickets, workers=args.workers,
                             callers=args.callers, agency_id=args.agency, letter=args.service, seed=args.seed)
    for key, value in checks.items():
        print(f"  {key} : {value}")
    finish(stats, "Burst", "burst", checks)
    return 0 if checks["intègre"] else 1


if __name__ == "__main__":
    sys.exit(main())
