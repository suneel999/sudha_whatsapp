"""
Nightly backup of clinic_bot.db.

Uses SQLite's online backup API, so it is safe while the bot is running.
Keeps the newest BACKUP_KEEP copies (default 30) in BACKUP_DIR.

    python deploy/backup_db.py

Cron (server, 2:30 AM daily):
    30 2 * * * cd /home/ubuntu/sudha_whatsapp && .venv/bin/python deploy/backup_db.py >> backups/backup.log 2>&1

Copy the backups folder off the server too (e.g. rclone/S3/Google Drive);
a backup on the same disk does not survive the disk failing.
"""

import gzip
import os
import shutil
import sqlite3
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, '.env'))

from database import DATABASE_FILE  # noqa: E402

BACKUP_DIR = os.getenv('BACKUP_DIR', os.path.join(ROOT, 'backups'))
BACKUP_KEEP = int(os.getenv('BACKUP_KEEP', '30'))


def main() -> int:
    if not os.path.isfile(DATABASE_FILE):
        print(f"Database not found: {DATABASE_FILE}")
        return 1
    os.makedirs(BACKUP_DIR, exist_ok=True)

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    tmp_path = os.path.join(BACKUP_DIR, f'clinic_bot-{stamp}.db')
    final_path = tmp_path + '.gz'

    src = sqlite3.connect(DATABASE_FILE, timeout=30)
    dst = sqlite3.connect(tmp_path)
    try:
        src.backup(dst)
        ok = dst.execute('PRAGMA integrity_check').fetchone()[0]
        if ok != 'ok':
            print(f"Integrity check failed on backup: {ok}")
            return 1
    finally:
        dst.close()
        src.close()

    with open(tmp_path, 'rb') as f_in, gzip.open(final_path, 'wb') as f_out:
        shutil.copyfileobj(f_in, f_out)
    os.remove(tmp_path)

    backups = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith('clinic_bot-') and f.endswith('.db.gz'))
    for old in backups[:-BACKUP_KEEP]:
        os.remove(os.path.join(BACKUP_DIR, old))

    print(f"{datetime.now().isoformat(timespec='seconds')} backup ok: {final_path} "
          f"({os.path.getsize(final_path) // 1024} KB), keeping {min(len(backups), BACKUP_KEEP)}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
