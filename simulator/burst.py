"""Mode burst : test de charge et contrôles d'intégrité de la file.

Responsable : Houssem Eddine.
1. --tickets POST /tickets simultanés (--workers en parallèle, CIN distincts) sur un même service :
   aucun numéro en double, numérotation continue.
2. --callers guichets appellent en parallèle jusqu'à la file vide : aucun ticket appelé deux fois.
3. Nettoyage : tickets appelés clôturés (SERVED), tickets restés en attente annulés.
"""
import random
import threading
from concurrent.futures import ThreadPoolExecutor

from flow import random_cin
from stats import duplicates, gaps


def waiting_counts(api, agency_id: str) -> dict:
    """{lettre: tickets en attente} d'après l'écran public GET /display."""
    status, data = api.request("GET", f"/display?agency_id={agency_id}", "/display")
    if status != 200 or not data:
        return {}
    return {w["letter"]: w["waiting"] for w in data.get("waiting", [])}


def pick_target(agencies: list, waiting_of, agency_id: str = None, letter: str = None) -> tuple:
    """(agence, lettre, guichets) : un service dont les guichets ouverts n'ont AUCUN ticket en attente.

    call-next prend le plus ancien ticket de tous les services du guichet : on exige donc des files vides pour ne
    jamais appeler le ticket d'un vrai citoyen pendant le test.
    """
    for agency in agencies:
        if agency_id and agency["agency_id"] != agency_id:
            continue
        waiting = waiting_of(agency["agency_id"])
        for service in agency.get("services", []):
            if letter and service["letter"] != letter:
                continue
            counters = [c for c in agency.get("counters", [])
                        if c.get("open") and service["letter"] in c.get("services", [])]
            free = [c["counter_id"] for c in counters if not any(waiting.get(x, 0) for x in c.get("services", []))]
            if free:
                return agency, service["letter"], free
    raise SystemExit("Aucun service avec un guichet ouvert et des files vides pour ce choix d'agence/service "
                     "(attendez que les tickets en attente soient traités, ou choisissez --agency/--service).")


def distinct_cins(n: int, rng: random.Random) -> list:
    cins = set()
    while len(cins) < n:
        cins.add(random_cin(rng))
    return sorted(cins, key=lambda _: rng.random())


def create_burst(api, citizens: list, agency_id: str, letter: str, n: int, workers: int, rng) -> list:
    """Renvoie [(session, ticket)] des tickets créés."""
    cins = distinct_cins(n, rng)

    def take(i):
        session = citizens[i % len(citizens)]
        status, ticket = session.call(api, "POST", "/tickets", "/tickets",
                                      {"agency_id": agency_id, "service": letter, "cin": cins[i]})
        return (session, ticket) if status == 201 and ticket else None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [r for r in pool.map(take, range(n)) if r]


def call_all(api, agents: list, agency_id: str, counters: list, callers: int) -> list:
    """Chaque appelant vide la file en parallèle ; renvoie [(session agent, ticket appelé)]."""
    called, lock = [], threading.Lock()

    def worker(i):
        counter_id = counters[i % len(counters)]
        session = agents[i % len(agents)]
        while True:
            status, ticket = session.call(api, "POST", f"/agencies/{agency_id}/counters/{counter_id}/call-next",
                                          "/agencies/{id}/counters/{counter}/call-next")
            if status != 200 or not ticket:
                return
            with lock:
                called.append((session, ticket))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(callers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return called


def run_burst(api, stats, agencies: list, citizens: list, agent_sessions: dict, *, tickets: int, workers: int,
              callers: int, agency_id: str = None, letter: str = None, seed: int = None, log=print) -> dict:
    rng = random.Random(seed)
    agency, letter, counters = pick_target(agencies, lambda a: waiting_counts(api, a), agency_id, letter)
    agency_id = agency["agency_id"]
    agents = [agent_sessions[f"{agency_id}#{c}"] for c in counters if f"{agency_id}#{c}" in agent_sessions]
    if not agents:
        raise SystemExit(f"Aucun agent virtuel pour {agency_id} : relancer setup.")
    counters = [c for c in counters if f"{agency_id}#{c}" in agent_sessions]

    log(f"Burst : {tickets} tickets {agency_id}/{letter}, {workers} en parallèle...")
    created = create_burst(api, citizens, agency_id, letter, tickets, workers, rng)
    numbers = [t["number"] for _, t in created]
    checks = {"tickets_demandés": tickets, "tickets_créés": len(created),
              "numéros_en_double": duplicates(numbers), "numéros_manquants": gaps(numbers)}

    log(f"Appels : {callers} appelant(s) en parallèle sur les guichets {', '.join(counters)}...")
    called = call_all(api, agents, agency_id, counters, callers)
    ours = {t["ticket_id"] for _, t in created}
    called_ids = [t["ticket_id"] for _, t in called]
    checks.update({"tickets_appelés": len(called), "appelés_deux_fois": duplicates(called_ids),
                   "non_appelés": sorted(ours - set(called_ids)),
                   "autres_tickets_appelés": sorted(set(called_ids) - ours)})

    for session, ticket in called:
        if ticket["ticket_id"] not in ours:
            continue  # arrivé pendant le test : laissé CALLED au guichet, à traiter depuis l'espace agent
        session.call(api, "PATCH", f"/tickets/{ticket['ticket_id']}", "/tickets/{id}", {"status": "SERVED"})
    called_set = set(called_ids)
    for session, ticket in created:
        if ticket["ticket_id"] not in called_set:
            session.call(api, "DELETE", f"/tickets/{ticket['ticket_id']}", "/tickets/{id}")
    checks["intègre"] = not (checks["numéros_en_double"] or checks["appelés_deux_fois"])
    stats.incr("tickets pris", len(created))
    stats.incr("appelés", len(called))
    return checks
