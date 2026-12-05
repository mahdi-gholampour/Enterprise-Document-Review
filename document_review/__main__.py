"""Entry points for locally operating the document reviewer."""

import argparse
import sys
from pathlib import Path

from .contracts import ReviewError, json_bytes
from .intake import read_folder
from .store import CLI_ACTOR, Store
from .web import create_app


def main():
    parser = argparse.ArgumentParser(prog="python -m document_review")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init-demo", "serve", "import-packet"):
        command = commands.add_parser(name)
        command.add_argument("--data-dir", type=Path, required=True)
        if name == "serve":
            command.add_argument("--port", type=int, default=8000)
        elif name == "import-packet":
            command.add_argument("--packet-dir", type=Path, required=True)
    args = parser.parse_args()
    store = Store(args.data_dir)
    try:
        if args.command == "init-demo":
            passwords = store.initialize()
            if passwords:
                print("Local accounts created. Store these one-time displayed credentials securely.")
                for actor, password in passwords.items():
                    print(f"{actor}  {password}")
            else:
                print("Existing local accounts and data retained.")
        elif args.command == "serve":
            create_app(store).run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False)
        else:
            sys.stdout.buffer.write(json_bytes(store.import_parts(CLI_ACTOR, read_folder(args.packet_dir))))
    except ReviewError as error:
        parser.exit(1, f"{error.code}: {error.message}\n")
    except OSError:
        parser.exit(1, "local_files: Check the initialized data directory and owner-only permissions.\n")


if __name__ == "__main__":
    main()
