"""User settings and the log file, kept in %APPDATA%\\SvR2010SaveEditor (or ~/.config on other systems)."""
import json
import logging
import os
import sys

DEFAULTS = {
    "last_dir": "",
    "check_updates": True,
    "backup_on_overwrite": True,
    "names_folder": "",          # a folder with a moves.csv to use instead of lib/moves.csv
    "geometry": "1240x820",
    "skipped_version": "",
}


def config_dir():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        d = os.path.join(base, "SvR2010SaveEditor")
    else:
        d = os.path.join(os.path.expanduser("~"), ".config", "svr2010-save-editor")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = os.path.dirname(os.path.abspath(sys.argv[0]))
    return d


class Settings(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        self.path = os.path.join(config_dir(), "settings.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self.update({k: v for k, v in data.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(dict(self), f, indent=2)
        except OSError:
            logging.getLogger(__name__).warning("couldn't save settings to %s", self.path)


def log_path():
    return os.path.join(config_dir(), "editor.log")


def setup_logging():
    try:
        p = log_path()
        if os.path.exists(p) and os.path.getsize(p) > 1_000_000:     # keep it small
            os.replace(p, p + ".old")
        logging.basicConfig(filename=p, level=logging.INFO, encoding="utf-8",
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    except OSError:
        logging.basicConfig(level=logging.INFO)
