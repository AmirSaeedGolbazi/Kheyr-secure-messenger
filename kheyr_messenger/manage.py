#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys
from pathlib import Path


def _load_dotenv_if_present():
    """Load environment variables from .env in kheyr_messenger/ or project root."""
    candidates = [
        Path(__file__).resolve().parent / '.env',
        Path(__file__).resolve().parent.parent / '.env',
    ]
    for env_path in candidates:
        if env_path.is_file():
            for line in env_path.read_text(encoding='utf-8').splitlines():
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, val = line.split('=', 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                os.environ.setdefault(key, val)
            break


def main():
    """Run administrative tasks."""
    _load_dotenv_if_present()
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'kheyr_project.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
