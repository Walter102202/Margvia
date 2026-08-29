"""Evidence bundle: freeze what the agent actually did into a committable file.

Run AFTER a gauntlet pass, while the stack still holds the run's state:

    uv run python -m gauntlet.evidence

Reads only (GET): incidents, decisions, detector runs, workflow runs, model
calls and goal costs, plus the latest report JSON, and writes one
self-contained bundle under ``gauntlet/evidence/`` — the certification's
narrative proof (what fired, what the model decided, what it cost), suitable
for the Devpost submission and the demo video.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from ._api import GauntletError, MargviaApi, load_settings

REPORT_DIR = Path(__file__).parent / "report"
EVIDENCE_DIR = Path(__file__).parent / "evidence"


async def collect() -> dict:
    api = MargviaApi(load_settings())
    try:
        incidents = await api.incidents()
        decisions = await api.decisions()
        runs = await api.detector_runs(limit=50)
        goal_costs = {}
        current = await api._get("/v1/goals/current")
        active = current.get("goal", current) if isinstance(current, dict) else None
        if active:
            try:
                goal_costs = await api.goal_costs(str(active["goal_id"]))
            except Exception as exc:  # cost roll-up is nice-to-have, never blocking
                goal_costs = {"error": str(exc)}
        reports = sorted(REPORT_DIR.glob("*.json"))
        latest_report = json.loads(reports[-1].read_text()) if reports else None
        return {
            "collected_at": datetime.now(UTC).isoformat(),
            "certification": latest_report,
            "active_goal": active,
            "goal_costs": goal_costs,
            "incidents": incidents,
            "decisions": decisions,
            "recent_detector_runs": runs,
        }
    finally:
        await api.aclose()


def freeze_bundle(bundle: dict, directory: Path = EVIDENCE_DIR) -> Path:
    """Write the bundle under ``directory`` — unless it certifies nothing.

    A report in which no check ran (no scenario selected, or none that
    asserted anything) proves nothing about the store, whatever verdict it
    carries, and a bundle frozen from it would read as certification. Refused
    before anything is written.
    """
    cert = bundle.get("certification") or {}
    scenarios = cert.get("scenarios") or []
    if not any(scenario.get("checks") for scenario in scenarios):
        raise GauntletError(
            "refusing to freeze an evidence bundle that certifies nothing: the latest "
            "report ran no check (run `uv run python -m gauntlet.runner` first)"
        )
    directory.mkdir(exist_ok=True)
    verdict = str(cert.get("verdict", "UNKNOWN"))
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"{stamp}-{verdict.lower()}.json"
    path.write_text(json.dumps(bundle, indent=2, default=str))
    return path


def main() -> None:
    bundle = asyncio.run(collect())
    path = freeze_bundle(bundle)
    print(f"evidence bundle -> {path}")
    cert = bundle.get("certification") or {}
    verdict = cert.get("verdict", "UNKNOWN")
    for scenario in cert.get("scenarios", []):
        oks = sum(1 for _, ok, _ in scenario["checks"] if ok)
        print(f"  {scenario['name']:<28} {scenario['stimulus']:<11} {oks}/{len(scenario['checks'])}")
    print(f"  verdict: {verdict} · incidents {len(bundle['incidents'])}"
          f" · decisions {len(bundle['decisions'])}")


if __name__ == "__main__":
    main()
