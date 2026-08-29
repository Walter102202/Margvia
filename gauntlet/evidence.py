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

from ._api import MargviaApi, load_settings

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


def main() -> None:
    bundle = asyncio.run(collect())
    EVIDENCE_DIR.mkdir(exist_ok=True)
    verdict = (bundle.get("certification") or {}).get("verdict", "UNKNOWN")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = EVIDENCE_DIR / f"{stamp}-{verdict.lower()}.json"
    path.write_text(json.dumps(bundle, indent=2, default=str))
    print(f"evidence bundle -> {path}")
    cert = bundle.get("certification") or {}
    for scenario in cert.get("scenarios", []):
        oks = sum(1 for _, ok, _ in scenario["checks"] if ok)
        print(f"  {scenario['name']:<28} {scenario['stimulus']:<11} {oks}/{len(scenario['checks'])}")
    print(f"  verdict: {verdict} · incidents {len(bundle['incidents'])}"
          f" · decisions {len(bundle['decisions'])}")


if __name__ == "__main__":
    main()
