"""Mesures du simulateur : latence par route, codes de réponse, compteurs métier ; rapport texte et JSON.

Responsable : Houssem Eddine.
Thread-safe : tous les agents et citoyens virtuels écrivent dans le même objet Stats.
"""
import json
import math
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


def percentile(values, p: float):
    """Percentile par rang le plus proche (p entre 0 et 100) ; None si aucune valeur."""
    data = sorted(values)
    if not data:
        return None
    rank = max(1, min(len(data), math.ceil(p / 100 * len(data))))
    return data[rank - 1]


def duplicates(values) -> list:
    """Valeurs présentes plus d'une fois, triées."""
    return sorted(v for v, n in Counter(values).items() if n > 1)


def gaps(numbers) -> list:
    """Numéros manquants entre le plus petit et le plus grand (ex. A-001, A-003 -> [2])."""
    ints = sorted({int(str(n).split("-")[-1]) for n in numbers})
    return [i for i in range(ints[0], ints[-1] + 1) if i not in set(ints)] if ints else []


class Stats:
    def __init__(self):
        self._lock = threading.Lock()
        self.started = time.time()
        self.latency = defaultdict(list)       # route -> [ms]
        self.statuses = defaultdict(Counter)   # route -> {statut: nombre}
        self.counters = Counter()              # tickets pris, servis...
        self.values = defaultdict(list)        # attente observée...

    def record(self, route: str, status: int, ms: float) -> None:
        with self._lock:
            self.latency[route].append(ms)
            self.statuses[route][status] += 1

    def incr(self, name: str, n: int = 1) -> None:
        with self._lock:
            self.counters[name] += n

    def add(self, name: str, value: float) -> None:
        with self._lock:
            self.values[name].append(value)

    def report(self) -> dict:
        with self._lock:
            routes = {}
            for route, ms in sorted(self.latency.items()):
                routes[route] = {"calls": len(ms), "p50_ms": round(percentile(ms, 50)), "p95_ms": round(percentile(ms, 95)),
                                 "max_ms": round(max(ms)), "statuses": dict(sorted(self.statuses[route].items()))}
            values = {name: {"count": len(v), "mean": round(sum(v) / len(v), 2), "max": round(max(v), 2)}
                      for name, v in self.values.items() if v}
            return {"duration_s": round(time.time() - self.started), "counters": dict(self.counters),
                    "values": values, "routes": routes}

    def errors(self) -> int:
        with self._lock:
            return sum(n for c in self.statuses.values() for s, n in c.items() if s >= 500 or s in (0, 429))


def format_report(report: dict, title: str) -> str:
    lines = [f"\n=== {title} ({report['duration_s']} s) ==="]
    if report["counters"]:
        lines.append("  " + ", ".join(f"{k} : {v}" for k, v in sorted(report["counters"].items())))
    for name, v in sorted(report["values"].items()):
        lines.append(f"  {name} : moyenne {v['mean']}, max {v['max']} ({v['count']} mesures)")
    lines.append(f"  {'route':<48} {'appels':>6} {'p50':>6} {'p95':>6} {'max':>6}  statuts")
    for route, r in report["routes"].items():
        statuses = " ".join(f"{s}x{n}" for s, n in r["statuses"].items())
        lines.append(f"  {route:<48} {r['calls']:>6} {r['p50_ms']:>5}ms {r['p95_ms']:>5}ms {r['max_ms']:>5}ms  {statuses}")
    return "\n".join(lines)


def save_report(report: dict, folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
