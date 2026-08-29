"""Gauntlet runner: build the world, run the scenarios, emit the certification.

Usage (stack + tunnel + subscriptions already up — skill `shopify-real-store`):

    uv run python -m gauntlet.runner --prepare      # phase 0 (idempotent-ish)
    uv run python -m gauntlet.runner                # all scenarios + report
    uv run python -m gauntlet.runner --scenario flash_sale_rush stockout_cliff
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from ._api import GauntletError, MargviaApi, ShopifyAdmin, WebhookForge, load_settings
from .scenarios import SCENARIOS, Ctx
from .world import CATALOG, build_catalog, prepare_world

REPORT_DIR = Path(__file__).parent / "report"

#: The names ``--scenario`` accepts, in registry order. Validated by argparse
#: before settings load or a connection opens, so a typo is a usage error
#: naming the known scenarios — never a run that quietly selects nothing.
SCENARIO_NAMES = [scenario.__name__ for scenario in SCENARIOS]

#: The verdict of a run in which no check executed: no scenario was selected,
#: or the ones that ran asserted nothing. ``all([])`` is ``True``, so without
#: this value an empty run was CERTIFIED and ``gauntlet.evidence`` could freeze
#: a bundle that certified nothing.
NO_CHECKS = "NO_CHECKS"


def log(message: str) -> None:
    print(f"[gauntlet] {message}", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="run phase 0 (build the world)")
    parser.add_argument(
        "--scenario",
        nargs="+",
        choices=SCENARIO_NAMES,
        metavar="NAME",
        default=None,
        help=f"subset of scenarios to run; one or more of: {', '.join(SCENARIO_NAMES)}",
    )
    return parser


def verdict_for(results: list[dict]) -> str:
    """CERTIFIED only when at least one check ran and every check passed."""
    outcomes = [ok for result in results for _, ok, _ in result["checks"]]
    if not outcomes:
        return NO_CHECKS
    return "CERTIFIED" if all(outcomes) else "FINDINGS"


async def resolve_links(admin: ShopifyAdmin) -> dict[str, dict]:
    """sku -> {"variant", "item"} for the RS- catalog (must exist already)."""
    links = await build_catalog(admin, log)  # idempotent: existing SKUs are reused
    missing = [row[0] for row in CATALOG if row[0] not in links]
    if missing:
        raise GauntletError(f"catalog rows missing from the dev store: {missing}")
    return links


async def execute_scenario(scenario, ctx: Ctx, *, attempts: int = 2) -> dict:
    """Run a scenario, retrying crashes once while preserving failed assertions."""
    for attempt in range(1, attempts + 1):
        try:
            return await scenario(ctx)
        except Exception as exc:  # a final scenario crash is itself a finding
            if attempt < attempts:
                log(
                    f"   transient crash ({type(exc).__name__}: {exc}); "
                    f"retrying scenario ({attempt + 1}/{attempts})"
                )
                await asyncio.sleep(3.0)
                continue
            return {
                "name": scenario.__name__,
                "stimulus": "ERROR",
                "checks": [
                    ("scenario completed", False, f"{type(exc).__name__}: {exc}")
                ],
                "observations": {},
            }
    raise AssertionError("unreachable")


async def run(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)  # an unknown --scenario exits 2 here

    settings = load_settings()
    api = MargviaApi(settings)
    admin = ShopifyAdmin(settings)
    forge = WebhookForge(settings)
    started = time.monotonic()
    try:
        scopes = await admin.granted_scopes()
        log(f"granted scopes: {sorted(scopes)}")
        for scope in ("write_orders", "write_inventory"):
            if scope not in scopes:
                log(f"NOTE: {scope} missing -> affected stimuli degrade to SYNTHETIC")

        if args.prepare:
            world = await prepare_world(api, admin, log)
            log(f"world ready: goal {world['goal_id']}")
            return 0

        links = await resolve_links(admin)
        ctx = Ctx(api=api, admin=admin, forge=forge, links=links, scopes=scopes, log=log)

        wanted = set(args.scenario) if args.scenario else None
        results = []
        for scenario in SCENARIOS:
            if wanted and scenario.__name__ not in wanted:
                continue
            log(f"── scenario: {scenario.__name__}")
            t0 = time.monotonic()
            result = await execute_scenario(scenario, ctx)
            result["duration_s"] = round(time.monotonic() - t0, 1)
            results.append(result)
            for label, ok, detail in result["checks"]:
                log(f"   {'PASS' if ok else 'FAIL'}  {label}  ({detail})")

        report = {
            "generated_at": datetime.now(UTC).isoformat(),
            "store": settings.shopify_shop_domain,
            "scopes": sorted(scopes),
            "duration_s": round(time.monotonic() - started, 1),
            "scenarios": results,
            "verdict": verdict_for(results),
        }
        REPORT_DIR.mkdir(exist_ok=True)
        path = REPORT_DIR / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
        path.write_text(json.dumps(report, indent=2, default=str))

        total = sum(len(r["checks"]) for r in results)
        passed = sum(1 for r in results for _, ok, _ in r["checks"] if ok)
        log("── certification ─────────────────────────────")
        for r in results:
            oks = sum(1 for _, ok, _ in r["checks"] if ok)
            log(f"   {r['name']:<28} {r['stimulus']:<10} {oks}/{len(r['checks'])} checks")
        log(f"   verdict: {report['verdict']}  ({passed}/{total} checks)  -> {path}")
        return 0 if report["verdict"] == "CERTIFIED" else 1
    finally:
        await api.aclose()
        await admin.aclose()
        await forge.aclose()


def main() -> None:
    sys.exit(asyncio.run(run(sys.argv[1:])))


if __name__ == "__main__":
    main()
