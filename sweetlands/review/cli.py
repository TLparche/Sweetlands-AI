import argparse

from sweetlands.paths import PrivateDataMissing, private_dir

from .server import ReviewServer


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sl-review")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--batch", default="g0")
    args = parser.parse_args(argv)
    try:
        with ReviewServer(private_dir(), args.port, args.batch) as server:
            print(server.url, flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, PrivateDataMissing) as exc:
        parser.exit(1, f"{exc}\n")
    return 0
