"""Check a closure without a language model: python -m water_guard 60 --limit 20 psi"""

import argparse
import os
import sys

from water_guard.adapters.solvers import load_network, net3_path
from water_guard.build import build_study
from water_guard.config import Settings
from water_guard.domain.units import to_metres
from water_guard.errors import WaterGuardError
from water_guard.logs import configure_logging, trace


def main() -> int:
    parser = argparse.ArgumentParser(prog="water_guard", description="Check pipe closures in Net3.")
    parser.add_argument("pipes", nargs="+", help="names of the pipes to close, for example 60")
    parser.add_argument("--limit", nargs=2, default=("20", "psi"), metavar=("VALUE", "UNIT"),
                        help="lowest permitted customer pressure (default: 20 psi)")
    arguments = parser.parse_args()

    settings = Settings.from_env(os.environ)
    configure_logging(settings.log_level, sys.stderr)
    with trace() as trace_id:
        try:
            limit_m = to_metres(float(arguments.limit[0]), arguments.limit[1])
            assessment = build_study(settings).check(
                load_network(net3_path()), arguments.pipes, limit_m
            )
        except (WaterGuardError, ValueError) as error:
            print(f"{error} (trace {trace_id})", file=sys.stderr)
            return 1

    pipes = ", ".join(assessment.closed_pipes)
    print(f"{assessment.verdict}: close {pipes} in {assessment.network}")
    print(f"  limit: {limit_m:.2f} m")
    for solver, (node, pressure) in assessment.lowest_m.items():
        print(f"  {solver}: lowest customer pressure {pressure:.2f} m at node {node}")
    for finding in assessment.findings:
        value = "" if finding.value is None else f" {finding.value:.2f} at {finding.place},"
        print(f"  - {finding.rule} ({finding.solver}):{value} {finding.count} {finding.detail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
