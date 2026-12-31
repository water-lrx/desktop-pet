"""Windowed executable entry point. Keep python -m app in web mode."""
import sys
from multiprocessing import freeze_support

if __name__ == "__main__":
    freeze_support()
    from app.__main__ import main

    main(["--desktop", *sys.argv[1:]])
