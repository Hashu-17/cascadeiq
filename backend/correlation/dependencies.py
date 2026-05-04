"""Service dependency graph used to relate failures across services."""
from __future__ import annotations

import os
from collections import deque

DEFAULT_TOPOLOGY = (
    "payment-service:auth-service|redis|postgres,"
    "auth-service:postgres,"
    "cascadeiq-backend:postgres|redis"
)


def parse_topology(raw: str) -> dict[str, set[str]]:
    """Parse "svc:dep|dep,svc:dep" into {svc: {deps}}."""
    graph: dict[str, set[str]] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        service, _, deps = entry.partition(":")
        service = service.strip()
        if not service:
            continue
        graph.setdefault(service, set()).update(d.strip() for d in deps.split("|") if d.strip())
    return graph


class DependencyGraph:
    def __init__(self, edges: dict[str, set[str]] | None = None) -> None:
        self.edges = {k: set(v) for k, v in (edges or {}).items()}

    @classmethod
    def from_env(cls) -> "DependencyGraph":
        return cls(parse_topology(os.getenv("SERVICE_DEPENDENCIES", DEFAULT_TOPOLOGY)))

    def dependencies(self, service: str) -> set[str]:
        return set(self.edges.get(service, set()))

    def path(self, source: str, target: str) -> list[str] | None:
        """Shortest dependency path from source down to target, if any."""
        if source == target:
            return [source]
        queue = deque([[source]])
        seen = {source}
        while queue:
            route = queue.popleft()
            for dep in self.edges.get(route[-1], ()):
                if dep in seen:
                    continue
                if dep == target:
                    return route + [dep]
                seen.add(dep)
                queue.append(route + [dep])
        return None

    def depends_on(self, service: str, other: str) -> bool:
        return service != other and self.path(service, other) is not None

    def related(self, a: str, b: str) -> bool:
        return a == b or self.depends_on(a, b) or self.depends_on(b, a)

    def dependents(self, service: str) -> set[str]:
        nodes = set(self.edges) | {d for deps in self.edges.values() for d in deps}
        return {node for node in nodes if self.depends_on(node, service)}

    def as_dict(self) -> dict[str, list[str]]:
        return {service: sorted(deps) for service, deps in sorted(self.edges.items())}
