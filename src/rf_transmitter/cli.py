import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rf-transmitter")
    subcommands = parser.add_subparsers(dest="input_kind", required=True)
    for name in ("official", "synthetic"):
        command = subcommands.add_parser(name)
        command.add_argument("input")
        command.add_argument("--transmit", action="store_false", dest="dry_run", default=True)
        command.add_argument("--arm-token")
        command.add_argument("--uri", default="ip:192.168.2.1")
        command.add_argument("--duration-s", type=float, default=1.0)
    return parser
