"""Compile named scenario arrival profiles into deterministic business times.

Only orders, sessions and checkouts that name an ``arrival_profile`` are
re-timed. Fixed operational anchors retain their authored offsets. Each profile
uses a conditional non-homogeneous Poisson process, so the event count and
authored order stay fixed while the arrivals span a realistic shop day.

Rules:

- relative order inside each named profile is preserved;
- fixed anchors are never sampled or shifted;
- profile windows are authored as times of day (``start_offset_s`` /
  ``end_offset_s`` seconds since midnight, e.g. 28,800–93,600 for 08:00–02:00),
  but every compiled ``at_offset_s`` counts from the day's OPENING, because the
  scenario engine anchors each run day at ``OPEN_HOUR`` (08:00): an arrival past
  midnight therefore stays below 86,400 and inside its authored ``day`` on
  every surface. Author fixed anchors since opening too (12:00 is 14,400);
- the final timeline is stably sorted by absolute virtual offset.

Run ``uv run python scenarios/intraday.py`` to compile every committed
scenario in place. ``--check`` reports drift without writing.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from margvia_domain.business_clock import OPEN_HOUR
from margvia_forecasting import conditional_poisson_arrival_offsets

DAY_SECONDS = 86_400
CLOSE_HOUR = 26  # 02:00 the next day
OPENING_OFFSET_S = OPEN_HOUR * 3600  # profile times of day minus this = offset since opening
PROFILE_VERSION = "v1"


def profile_seed(scenario_id: str, profile_id: str) -> int:
    """Stable 64-bit business-identity seed for one named arrival profile."""
    identity = f"{scenario_id}:{profile_id}:{PROFILE_VERSION}".encode()
    return int.from_bytes(hashlib.sha256(identity).digest()[:8], "big")


def compile_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """Return a deep-copied definition with named arrival profiles compiled."""
    compiled = copy.deepcopy(definition)
    scenario_id = str(compiled.get("scenario_id") or "")
    profiles = compiled.get("arrival_profiles") or {}
    timeline = compiled.get("timeline") or []
    grouped: dict[str, list[int]] = {}
    for index, entry in enumerate(timeline):
        profile_id = entry.get("arrival_profile")
        if profile_id:
            grouped.setdefault(str(profile_id), []).append(index)

    for profile_id, indices in grouped.items():
        profile = profiles.get(profile_id)
        if not isinstance(profile, dict):
            raise ValueError(f"{scenario_id}: unknown arrival profile {profile_id!r}")
        profile_day = int(profile.get("day", 0))
        for index in indices:
            entry = timeline[index]
            if int(entry.get("day", 0)) != profile_day:
                raise ValueError(
                    f"{scenario_id}: arrival profile {profile_id!r} day does not match entry"
                )
        start_offset_s = int(profile["start_offset_s"])
        if start_offset_s < OPENING_OFFSET_S:
            raise ValueError(
                f"{scenario_id}: arrival profile {profile_id!r} starts before opening"
            )
        offsets = conditional_poisson_arrival_offsets(
            len(indices),
            start_offset_s=start_offset_s,
            end_offset_s=int(profile["end_offset_s"]),
            hourly_rates=profile["hourly_rates"],
            seed=profile_seed(scenario_id, profile_id),
        )
        for index, offset in zip(indices, offsets, strict=True):
            timeline[index]["at_offset_s"] = offset - OPENING_OFFSET_S

    indexed = list(enumerate(timeline))
    indexed.sort(
        key=lambda item: (
            int(item[1].get("day", 0)) * DAY_SECONDS
            + float(item[1].get("at_offset_s", 0)),
            item[0],
        )
    )
    compiled["timeline"] = [entry for _, entry in indexed]
    return compiled


def restamp_file(path: Path) -> bool:
    """Compile one scenario in place; return whether the file changed."""
    original = path.read_text(encoding="utf-8")
    definition = json.loads(original)
    rendered = json.dumps(compile_definition(definition), indent=2, ensure_ascii=False) + "\n"
    if rendered == original:
        return False
    path.write_text(rendered, encoding="utf-8")
    return True


def scenario_files(base: Path) -> list[Path]:
    return sorted(path for path in base.glob("*/scenario.json"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="report drift, change nothing")
    parser.add_argument("--dir", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args(argv)
    drifted = []
    for path in scenario_files(args.dir):
        definition = json.loads(path.read_text(encoding="utf-8"))
        if compile_definition(definition) != definition:
            drifted.append(path)
            if not args.check:
                restamp_file(path)
    for path in drifted:
        print(("drift: " if args.check else "restamped: ") + str(path.relative_to(args.dir)))
    if not drifted:
        print("every scenario is already compiled")
    return 1 if (args.check and drifted) else 0


if __name__ == "__main__":
    sys.exit(main())
