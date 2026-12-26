"""Try the solvers: python -m water_guard 60

This shows pressures only. It gives no verdict, because the safety checker is step 2.
"""

import argparse
import os
import sys

from water_guard.adapters.solvers import load_network, net3_path
from water_guard.build import build_solvers
from water_guard.config import Settings
from water_guard.errors import WaterGuardError
from water_guard.logs import configure_logging, log_step, trace


def main() -> int:
    parser = argparse.ArgumentParser(prog="water_guard", description="Close pipes in Net3.")
    parser.add_argument("pipes", nargs="+", help="names of the pipes to close, for example 60")
    pipes = parser.parse_args().pipes

    settings = Settings.from_env(os.environ)
    configure_logging(settings.log_level, sys.stderr)
    solvers = build_solvers(settings)
    with trace() as trace_id:
        try:
            network = load_network(net3_path())
            for solver in (solvers.epanet, solvers.second):
                with log_step("solve", solver=solver.name, pipes=pipes) as fields:
                    node, lowest = solver.run(network, pipes).lowest_pressure()
                    fields.update(node=node, lowest_m=round(lowest, 2))
                print(f"{solver.name:7} lowest customer pressure: {lowest:8.2f} m at node {node}")
        except WaterGuardError as error:
            print(f"{error} (trace {trace_id})", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
