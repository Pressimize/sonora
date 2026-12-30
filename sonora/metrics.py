"""Prometheus text metrics. Labels are engine, outcome, route and status only, never a client."""

from collections import defaultdict

BUCKETS = (0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)


class Metrics:
    """Only touched from the event loop thread, so it needs no lock."""

    def __init__(self):
        self._counters: dict[tuple[str, tuple], int] = defaultdict(int)
        self._histograms: dict[tuple[str, tuple], list] = {}

    def count(self, name: str, **labels: str) -> None:
        self._counters[name, tuple(sorted(labels.items()))] += 1

    def observe(self, name: str, seconds: float, **labels: str) -> None:
        key = name, tuple(sorted(labels.items()))
        histogram = self._histograms.get(key)
        if histogram is None:
            histogram = self._histograms[key] = [[0] * len(BUCKETS), 0, 0.0]
        buckets, _, _ = histogram
        for index, limit in enumerate(BUCKETS):
            if seconds <= limit:
                buckets[index] += 1
        histogram[1] += 1
        histogram[2] += seconds

    def render(self, gauges: list[tuple[str, dict, float]]) -> str:
        lines = [f"{name}{_labels(labels.items())} {value}" for name, labels, value in gauges]
        lines += [f"{name}{_labels(labels)} {value}" for (name, labels), value in sorted(self._counters.items())]
        for (name, labels), (buckets, count, total) in sorted(self._histograms.items()):
            for limit, value in zip(BUCKETS, buckets):
                lines.append(f"{name}_bucket{_labels((*labels, ('le', str(limit))))} {value}")
            lines.append(f"{name}_bucket{_labels((*labels, ('le', '+Inf')))} {count}")
            lines.append(f"{name}_count{_labels(labels)} {count}")
            lines.append(f"{name}_sum{_labels(labels)} {total:.6f}")
        return "\n".join(lines) + "\n"


def _labels(items) -> str:
    text = ",".join(f'{key}="{value}"' for key, value in items)
    return f"{{{text}}}" if text else ""
