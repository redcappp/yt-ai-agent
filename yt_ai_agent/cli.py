import argparse
import subprocess
import sys
from pathlib import Path

from .agent import YouTubeAutomationAgent
from .auth import run_oauth_flow
from .channel_setup import setup_channel
from .paths import ROOT, ensure_project_dirs
from .single_instance import SingleInstance
from .status_popup import main as popup_main


def main() -> None:
    parser = argparse.ArgumentParser(prog="yt_ai_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("auth", help="Run one-time YouTube OAuth authorization.")
    sub.add_parser("run", help="Run the automation agent continuously.")
    sub.add_parser("start", help="Start the background agent and status popup as detached processes.")
    sub.add_parser("once", help="Run one automation cycle.")
    sub.add_parser("popup", help="Show the always-on-top agent status popup.")
    sub.add_parser("setup-channel", help="Create local branding assets and apply them when a YouTube channel exists.")

    args = parser.parse_args()
    ensure_project_dirs()

    if args.command == "auth":
        run_oauth_flow()
    elif args.command == "run":
        lock = SingleInstance("agent")
        if not lock.acquire():
            print("YouTube AI agent is already running.")
            return
        YouTubeAutomationAgent().run_forever()
    elif args.command == "start":
        pythonw = sys.executable.replace("python.exe", "pythonw.exe")
        executable = pythonw if pythonw != sys.executable and Path(pythonw).exists() else sys.executable
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        subprocess.Popen([executable, "-m", "yt_ai_agent", "run"], cwd=str(ROOT), creationflags=creationflags)
        subprocess.Popen([executable, "-m", "yt_ai_agent", "popup"], cwd=str(ROOT), creationflags=creationflags)
        print("Started YouTube AI agent and status popup.")
    elif args.command == "once":
        YouTubeAutomationAgent().run_once()
    elif args.command == "popup":
        lock = SingleInstance("popup")
        if not lock.acquire():
            print("YouTube AI status popup is already running.")
            return
        popup_main()
    elif args.command == "setup-channel":
        setup_channel()
