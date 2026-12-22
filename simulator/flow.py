"""Mode run : une journée d'agence en temps accéléré.

Responsable : Houssem Eddine.
- Citoyens : arrivées selon un processus de Poisson (--arrivals par minute réelle), service tiré au hasard parmi
  ceux servis par un guichet ouvert, CIN aléatoire à 8 chiffres ; 5 % annulent pendant l'attente.
- Un agent virtuel par guichet ouvert : appel du suivant, durée au guichet tirée d'une loi exponentielle de moyenne
  avg_service_min / speed, puis SERVED (92 %) ou NO_SHOW (8 %). File vide (204) : pause ; guichet fermé : ignoré.
- Les agences sont relues toutes les 30 s : fermer un guichet depuis l'espace responsable se voit en direct.
- Un compte de l'équipe prend un ticket toutes les --team-every minutes : il reçoit l'e-mail « C'est votre tour ».
- Arrêt (durée écoulée ou Ctrl+C) : les tickets appelés sont clôturés et ceux en attente annulés.
"""
import random
import threading
import time
from datetime import datetime, timezone

CANCEL_RATE = 0.05
NO_SHOW_RATE = 0.08
EMPTY_PAUSE_S = 3
CLOSED_PAUSE_S = 5
REFRESH_S = 30


def random_cin(rng: random.Random) -> str:
    return f"{rng.randrange(10 ** 8):08d}"


def seconds_since(iso: str) -> float:
    """Secondes écoulées depuis un horodatage ISO 8601 de l'API (None si illisible)."""
    try:
        moment = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - moment).total_seconds())


def open_letters(agency: dict) -> list:
    """Lettres des services servis par au moins un guichet ouvert (sinon tous les services)."""
    known = {s["letter"] for s in agency.get("services", [])}
    served = {letter for c in agency.get("counters", []) if c.get("open") for letter in c.get("services", [])}
    return sorted(served & known) or sorted(known)


def serve_once(api, session, agency: dict, counter_id: str, speed: float, rng: random.Random, stats, stop,
               on_called=None) -> str:
    """Un cycle d'un agent virtuel ; renvoie empty, closed, served, no_show ou error."""
    status, ticket = session.call(api, "POST", f"/agencies/{agency['agency_id']}/counters/{counter_id}/call-next",
                                  "/agencies/{id}/counters/{counter}/call-next")
    if status == 204:
        return "empty"
    if status == 409:
        return "closed"
    if status != 200 or not ticket:
        return "error"
    stats.incr("appelés")
    if on_called:
        on_called(ticket["ticket_id"])
    waited = seconds_since(ticket.get("created_at"))
    if waited is not None:
        stats.add("attente réelle (s)", waited)
    service = next((s for s in agency.get("services", []) if s.get("code") == ticket.get("service")), {})
    mean_s = float(service.get("avg_service_min", 5)) * 60 / speed
    stop.wait(min(rng.expovariate(1 / mean_s), mean_s * 4))  # durée au guichet, interrompue par l'arrêt
    final = "NO_SHOW" if rng.random() < NO_SHOW_RATE else "SERVED"
    status, _ = session.call(api, "PATCH", f"/tickets/{ticket['ticket_id']}", "/tickets/{id}", {"status": final})
    if status != 200:
        return "error"
    stats.incr("servis" if final == "SERVED" else "absents")
    return "served" if final == "SERVED" else "no_show"


class Simulation:
    def __init__(self, api, stats, agencies: list, citizens: list, agents: dict, team: list, *, speed: float,
                 arrivals: float, team_every: float, agency_id: str = None, seed: int = None, log=print):
        self.api, self.stats, self.log = api, stats, log
        self.agencies = {a["agency_id"]: a for a in agencies if not agency_id or a["agency_id"] == agency_id}
        if not self.agencies:
            raise SystemExit(f"Agence {agency_id} introuvable.")
        self.citizens, self.agents, self.team = citizens, agents, team
        self.speed, self.arrivals, self.team_every = speed, arrivals, team_every
        self.demo_agency = agency_id or sorted(self.agencies)[0]
        self.rng = random.Random(seed)
        self.stop = threading.Event()
        self._lock = threading.Lock()
        self.waiting = {}  # ticket_id -> session du propriétaire, pour annuler à l'arrêt

    # --- citoyens --------------------------------------------------------------------------------------------
    def take_ticket(self, session, agency: dict) -> dict:
        letters = open_letters(agency)
        if not letters:
            return None
        with self._lock:
            letter, cin = self.rng.choice(letters), random_cin(self.rng)
        status, ticket = session.call(self.api, "POST", "/tickets", "/tickets",
                                      {"agency_id": agency["agency_id"], "service": letter, "cin": cin})
        if status != 201:
            self.stats.incr(f"refus prise de ticket ({status})")
            return None
        self.stats.incr("tickets pris")
        with self._lock:
            self.waiting[ticket["ticket_id"]] = session
        return ticket

    def _maybe_cancel(self, session, ticket_id: str, delay: float) -> None:
        if self.stop.wait(delay):
            return
        with self._lock:
            if self.waiting.pop(ticket_id, None) is None:
                return  # déjà appelé
        status, _ = session.call(self.api, "DELETE", f"/tickets/{ticket_id}", "/tickets/{id}")
        if status == 200:
            self.stats.incr("annulés")

    def _arrivals(self) -> None:
        while not self.stop.wait(self.rng.expovariate(self.arrivals / 60)):
            agency = self.rng.choice(list(self.agencies.values()))
            session = self.rng.choice(self.citizens)
            ticket = self.take_ticket(session, agency)
            if ticket and self.rng.random() < CANCEL_RATE:
                delay = self.rng.uniform(10, 60)
                threading.Thread(target=self._maybe_cancel, args=(session, ticket["ticket_id"], delay),
                                 daemon=True).start()

    def _team_loop(self) -> None:
        index = 0
        while not self.stop.is_set() and self.team:
            session = self.team[index % len(self.team)]
            ticket = self.take_ticket(session, self.agencies[self.demo_agency])
            if ticket:
                self.log(f"  équipe : {session.email} a le ticket {ticket['number']} ({self.demo_agency})")
            index += 1
            if self.stop.wait(self.team_every * 60):
                return

    # --- agents ---------------------------------------------------------------------------------------------
    def _called(self, ticket_id: str) -> None:
        with self._lock:
            self.waiting.pop(ticket_id, None)

    def _counter(self, agency_id: str, counter_id: str, session) -> None:
        while not self.stop.is_set():
            agency = self.agencies[agency_id]
            counter = next((c for c in agency.get("counters", []) if c["counter_id"] == counter_id), None)
            if not counter or not counter.get("open"):
                self.stop.wait(CLOSED_PAUSE_S)
                continue
            outcome = serve_once(self.api, session, agency, counter_id, self.speed, self.rng, self.stats,
                                 self.stop, self._called)
            if outcome in ("empty", "error"):
                self.stop.wait(EMPTY_PAUSE_S)
            elif outcome == "closed":
                self.stop.wait(CLOSED_PAUSE_S)

    def _refresh(self) -> None:
        while not self.stop.wait(REFRESH_S):
            status, data = self.api.request("GET", "/agencies", "/agencies")
            if status == 200:
                for agency in data.get("agencies", []):
                    if agency["agency_id"] in self.agencies:
                        self.agencies[agency["agency_id"]] = agency

    # --- orchestration --------------------------------------------------------------------------------------
    def run(self, minutes: float) -> None:
        threads = [threading.Thread(target=self._arrivals, daemon=True),
                   threading.Thread(target=self._refresh, daemon=True)]
        if self.team:
            threads.append(threading.Thread(target=self._team_loop, daemon=True))
        counters = 0
        for agency_id, agency in self.agencies.items():
            for counter in agency.get("counters", []):
                session = self.agents.get(f"{agency_id}#{counter['counter_id']}")
                if session is None:
                    self.log(f"  {agency_id} {counter['counter_id']} : pas d'agent virtuel (relancer setup)")
                    continue
                threads.append(threading.Thread(target=self._counter, args=(agency_id, counter["counter_id"],
                                                                            session), daemon=True))
                counters += 1
        self.log(f"Simulation : {len(self.agencies)} agence(s), {counters} guichet(s), {self.arrivals} arrivées/min, "
                 f"x{self.speed}, {minutes} min. Ctrl+C pour arrêter.")
        for thread in threads:
            thread.start()
        deadline = time.time() + minutes * 60
        try:
            while time.time() < deadline and not self.stop.wait(1):
                pass
        except KeyboardInterrupt:
            self.log("\nArrêt demandé : clôture des tickets en cours...")
        self.stop.set()
        for thread in threads:
            thread.join(timeout=30)  # un agent au guichet clôture son ticket avant de sortir
        self.cancel_waiting()

    def cancel_waiting(self) -> None:
        with self._lock:
            pending, self.waiting = self.waiting, {}
        for ticket_id, session in pending.items():
            status, _ = session.call(self.api, "DELETE", f"/tickets/{ticket_id}", "/tickets/{id}")
            if status == 200:
                self.stats.incr("annulés à l'arrêt")
