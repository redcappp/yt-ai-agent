import json
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import scrolledtext, ttk

from .content_queue import ContentQueue
from .paths import LOG_DIR, ROOT
from .settings import load_settings
from .status import STATUS_HISTORY_PATH, STATUS_PATH


class AgentStatusPopup:
    def __init__(self) -> None:
        self.settings = load_settings()
        self.queue = ContentQueue(self.settings)
        self.root = tk.Tk()
        self.root.title("YT AI Agent")
        self.root.attributes("-topmost", True)
        self.root.geometry("820x620+40+60")
        self.root.minsize(640, 420)

        self.activity = tk.StringVar(value="Starting...")
        self.detail = tk.StringVar(value="Waiting for agent status")
        self.updated = tk.StringVar(value="")
        self.queue_text = tk.StringVar(value="")
        self.next_upload = tk.StringVar(value="")
        self.summary_text = tk.StringVar(value="")

        self._build()
        self._refresh()

    def run(self) -> None:
        self.root.mainloop()

    def _build(self) -> None:
        style = ttk.Style()
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Body.TLabel", font=("Segoe UI", 10))

        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text=self.settings.channel_name, style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, textvariable=self.activity, font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(14, 0))
        ttk.Label(frame, textvariable=self.detail, style="Body.TLabel", wraplength=370).pack(anchor="w", pady=(6, 0))
        ttk.Label(frame, textvariable=self.queue_text, style="Body.TLabel").pack(anchor="w", pady=(10, 0))
        ttk.Label(frame, textvariable=self.next_upload, style="Body.TLabel").pack(anchor="w", pady=(4, 0))
        ttk.Label(frame, textvariable=self.summary_text, style="Body.TLabel").pack(anchor="w", pady=(4, 0))
        ttk.Label(frame, textvariable=self.updated, foreground="#64748b").pack(anchor="w", pady=(6, 0))

        notebook = ttk.Notebook(frame)
        notebook.pack(fill="both", expand=True, pady=(10, 0))

        self.activity_log = scrolledtext.ScrolledText(notebook, height=10, wrap="word", font=("Consolas", 9))
        self.activity_log.configure(state="disabled")
        notebook.add(self.activity_log, text="Activity")

        self.agent_log = scrolledtext.ScrolledText(notebook, height=16, wrap="none", font=("Consolas", 9))
        self.agent_log.configure(state="disabled")
        notebook.add(self.agent_log, text="Complete Logs")

        buttons = ttk.Frame(frame)
        buttons.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Open Logs", command=self._open_logs).pack(side="left")
        ttk.Button(buttons, text="Open Folder", command=self._open_folder).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="Refresh Now", command=self._refresh).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="Hide", command=self.root.withdraw).pack(side="right")

        self.root.bind("<Control-Shift-Y>", lambda _event: self._show())

    def _refresh(self) -> None:
        status = self._read_status()
        self.activity.set(status.get("activity", "Waiting"))
        self.detail.set(status.get("detail", "No activity yet"))
        self.updated.set(f"Last update: {status.get('updated_at', 'unknown')}")
        self.queue_text.set(
            f"Ready queue: {self.queue.ready_count('short')} Shorts, {self.queue.ready_count('video')} videos"
        )
        self.next_upload.set(self._next_upload_line(status))
        self.summary_text.set(self._summary_line(status))
        self.root.after(3000, self._refresh)
        self._set_text(self.activity_log, self._read_activity_history())
        self._set_text(self.agent_log, self._read_log_file())

    def _read_status(self) -> dict:
        if not STATUS_PATH.exists():
            return {}
        try:
            return json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {"activity": "Reading Status", "detail": "Status file is being updated"}

    def _open_logs(self) -> None:
        log_path = LOG_DIR / "agent.log"
        subprocess.Popen(["notepad.exe", str(log_path if log_path.exists() else LOG_DIR)])

    def _open_folder(self) -> None:
        subprocess.Popen(["explorer.exe", str(ROOT)])

    def _show(self) -> None:
        self.root.deiconify()
        self.root.attributes("-topmost", True)

    def _summary_line(self, status: dict) -> str:
        extra = status.get("extra", {})
        if extra.get("youtube_id"):
            return f"YouTube ID: {extra['youtube_id']}"
        if extra.get("file"):
            return f"File: {Path(str(extra['file'])).name}"
        if extra.get("reason"):
            return f"Reason: {extra['reason']}"
        return "Watching trends, queue health, uploads, and weak video performance."

    def _next_upload_line(self, status: dict) -> str:
        extra = status.get("extra", {})
        next_upload_at = extra.get("next_upload_at")
        reason = extra.get("next_upload_reason", "upload schedule")
        if not next_upload_at:
            return "Next upload: calculating..."
        return f"Next upload: {next_upload_at} ({reason})"

    def _read_activity_history(self) -> str:
        if not STATUS_HISTORY_PATH.exists():
            return "No activity history yet."
        lines = self._read_lines(STATUS_HISTORY_PATH)
        rendered: list[str] = []
        for line in lines:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            rendered.append(
                f"{item.get('updated_at', '')} [{item.get('level', 'info').upper()}] "
                f"{item.get('activity', '')}: {item.get('detail', '')}"
            )
        return "\n".join(rendered) or "No readable activity history yet."

    def _read_log_file(self) -> str:
        log_paths = sorted(LOG_DIR.glob("agent*.log"), key=lambda path: path.stat().st_mtime if path.exists() else 0)
        if not log_paths:
            return "No agent log files yet."
        blocks: list[str] = []
        for log_path in log_paths:
            blocks.append(f"\n===== {log_path.name} =====\n")
            blocks.append("".join(self._read_lines(log_path)))
        return "".join(blocks).lstrip()

    @staticmethod
    def _read_lines(path: Path) -> list[str]:
        try:
            return path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        except OSError as exc:
            return [f"Could not read {path}: {exc}"]

    @staticmethod
    def _set_text(widget: scrolledtext.ScrolledText, text: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", tk.END)
        widget.insert(tk.END, text)
        widget.see(tk.END)
        widget.configure(state="disabled")


def main() -> None:
    AgentStatusPopup().run()


if __name__ == "__main__":
    main()
