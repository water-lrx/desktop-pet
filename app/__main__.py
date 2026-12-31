import os
import sys

# pythonw and PyInstaller --windowed have no standard handles. Set these
# before imports so logging handlers never capture a missing stream.
for stream in ("stdout", "stderr"):
    if getattr(sys, stream) is None:
        setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))

from app.desktop import build_parser, run_desktop

import uvicorn

from app import envfile


def main(argv=None) -> None:
    args = build_parser().parse_args(argv)
    if args.desktop:
        run_desktop(port=args.port or 0, host=args.host, debug=args.debug)
        return
    envfile.load()
    host = os.getenv("PET_HOST", "127.0.0.1")
    port = int(os.getenv("PET_PORT", "8000"))
    uvicorn.run("app.main:app", host=host, port=port)


if __name__ == "__main__":
    main()
