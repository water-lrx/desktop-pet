"""Exercise the source and frozen entry points in fresh interpreters."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_windowed_entry_without_console():
    subprocess.run([sys.executable, "-c", """
import sys, runpy
from unittest.mock import patch
sys.stdout = sys.stderr = None
sys.argv = ['DesktopPet.exe']
with patch('app.desktop.run_desktop') as desktop, patch('uvicorn.run') as web:
    runpy.run_path('tools/windows_entry.py', run_name='__main__')
    desktop.assert_called_once_with(port=0, host='127.0.0.1', debug=False)
    web.assert_not_called()
from app.desktop import DesktopServer
server = DesktopServer()
server.config.load()
assert server.config.loaded
"""], cwd=ROOT, check=True, timeout=30)


def test_source_entry_preserves_console_and_web_mode():
    subprocess.run([sys.executable, "-c", """
import os, sys
from unittest.mock import patch
streams = sys.stdout, sys.stderr
from app.__main__ import main
assert streams == (sys.stdout, sys.stderr)
with patch('app.envfile.load'), patch.dict(os.environ, PET_PORT='43210', PET_HOST='127.0.0.1'), patch('uvicorn.run') as run:
    main([])
    run.assert_called_once_with('app.main:app', host='127.0.0.1', port=43210)
"""], cwd=ROOT, check=True, timeout=30)
