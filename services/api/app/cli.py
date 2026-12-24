"""Administration commands: python -m app.cli --help"""

import argparse
import sys

from sqlalchemy import update

from app.db import SessionLocal
from app.models import User
from app.storage import ensure_bucket


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-storage", help="create the storage bucket if it doesn't exist")
    for name in ("grant-platform-admin", "revoke-platform-admin"):
        commands.add_parser(name).add_argument("email")
    args = parser.parse_args(argv)

    if args.command == "init-storage":
        ensure_bucket()
        return 0

    grant = args.command == "grant-platform-admin"
    change = update(User).where(User.email == args.email.lower()).values(is_platform_admin=grant)
    if grant:  # anyone can register an address they don't own, so only trust verified ones
        change = change.where(User.email_verified_at.is_not(None))
    with SessionLocal() as db, db.begin():
        found = db.scalar(change.returning(User.id))
    if found is None:
        print(f"No {'verified ' if grant else ''}user has the email {args.email}.", file=sys.stderr)
        return 1
    print(f"{args.email} is {'now' if grant else 'no longer'} a platform administrator.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
