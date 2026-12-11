#!/usr/bin/env python3
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def save_keys(path, keys):
    text = path.read_text(encoding='utf-8') if path.exists() else ''
    for name, value in keys.items():
        if not value:
            continue
        line = name + '=' + json.dumps(value, ensure_ascii=False)
        pattern = r'^[ \t]*(?:export[ \t]+)?' + re.escape(name) + r'[ \t]*=.*$'
        if re.search(pattern, text, re.MULTILINE):
            text = re.sub(pattern, lambda _: line, text, flags=re.MULTILINE)
        else:
            text = text.rstrip('\n') + '\n' + line + '\n'
    fd, temp_path = tempfile.mkstemp(prefix='.env-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            out.write(text)
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def main():
    env = ROOT / '.venv'
    python = env / 'bin' / 'python'
    if not python.exists():
        print('Creating virtual environment...', flush=True)
        venv.create(env, with_pip=True)
    print('Installing Python dependencies...', flush=True)
    subprocess.run([str(python), '-m', 'pip', 'install', '-r', str(ROOT / 'requirements.txt')], check=True)
    print('\nKeys are optional and enable AI matching of product-result text. Press Enter to keep an existing key or leave it unset.')
    keys = {name: getpass.getpass(label + ': ').strip() for name, label in [
        ('GEMINI_API_KEY', 'Gemini API key'), ('GROQ_API_KEY', 'Groq API key')]}
    save_keys(ROOT / '.env', keys)
    for executable in (('adb',) if sys.platform == 'darwin' else ('adb', 'tesseract')):
        location = shutil.which(executable)
        print(f'{executable}: {location or "not found; install it using the instructions in README.md"}')
    print(f'Keys are stored in {ROOT / ".env"}. Start the app with:')
    print(f'{python} {ROOT / "ui.py"}')


if __name__ == '__main__':
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit('\nSetup stopped.')
    except subprocess.CalledProcessError:
        sys.exit('Dependency installation failed. Check the output above and try again.')
