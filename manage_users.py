"""
Manage CRM dashboard users from the server shell.

    python manage_users.py list
    python manage_users.py create <username> [--role staff|admin] [--name "Full Name"]
    python manage_users.py set-password <username>

Passwords are always typed at a hidden prompt, never passed on the command line.
"""

import argparse
import getpass
import sys

from dotenv import load_dotenv

load_dotenv()

from auth_api import _password_problem  # noqa: E402
from database import create_crm_user, get_connection, init_database, set_crm_password  # noqa: E402


def _ask_password() -> str:
    while True:
        pw = getpass.getpass('New password: ')
        problem = _password_problem(pw)
        if problem:
            print(problem)
            continue
        if getpass.getpass('Repeat password: ') != pw:
            print('Passwords do not match.')
            continue
        return pw


def main() -> int:
    parser = argparse.ArgumentParser(description='Manage CRM users')
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list')
    c = sub.add_parser('create')
    c.add_argument('username')
    c.add_argument('--role', choices=['staff', 'admin'], default='staff')
    c.add_argument('--name', default=None)
    s = sub.add_parser('set-password')
    s.add_argument('username')
    args = parser.parse_args()

    init_database()

    if args.cmd == 'list':
        with get_connection() as conn:
            for r in conn.execute('SELECT username, role, full_name FROM crm_users ORDER BY username'):
                print(f"{r['username']:<20} {r['role']:<6} {r['full_name'] or ''}")
        return 0

    if args.cmd == 'create':
        if create_crm_user(args.username, _ask_password(), args.name, args.role):
            print(f"Created {args.username} ({args.role}).")
            return 0
        print('User already exists.')
        return 1

    if args.cmd == 'set-password':
        if set_crm_password(args.username, _ask_password()):
            print(f"Password updated for {args.username}. Their open sessions were logged out.")
            return 0
        print('User not found.')
        return 1
    return 1


if __name__ == '__main__':
    sys.exit(main())
