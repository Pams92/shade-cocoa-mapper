"""Command line: ``cocoa-mapper run`` and ``cocoa-mapper demo``."""

import argparse
import logging
from pathlib import Path

from .config import load_config
from .demo import make_demo
from .pipeline import run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="cocoa-mapper", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="run the full workflow (downloads Sentinel-2 data)")
    p.add_argument("--config", type=Path, default=Path("config.yaml"))
    p.add_argument("--years", type=int, nargs="+", help="override the years in the config")
    p.add_argument("--resolution", type=float, help="override the pixel size in metres")
    p.add_argument("--refresh", action="store_true", help="rebuild existing composites")
    p.add_argument("--threads", type=int, default=32, help="files to download at the same time")

    p = sub.add_parser("demo", help="run on made-up data, without downloads")
    p.add_argument("--output", type=Path, default=Path("demo_output"))

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("cocoa_mapper").setLevel(logging.INFO)
    logging.getLogger("rasterio").setLevel(logging.CRITICAL)  # failed reads are retried

    if args.command == "demo":
        cfg = make_demo(args.output)
        summary = run(cfg)
    else:
        cfg = load_config(args.config)
        cfg.years = args.years or cfg.years
        cfg.imagery.resolution = args.resolution or cfg.imagery.resolution
        summary = run(cfg, args.refresh, args.threads)

    print(summary.round(3).T.to_string(header=False))
    print(f"\nOutputs: {cfg.output_dir}")


if __name__ == "__main__":
    main()
