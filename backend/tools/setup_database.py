"""Create your own PostgreSQL database for BolSetu. In the backend folder: python -m tools.setup_database

Install PostgreSQL first and keep the password you choose for it. This makes a database called
bolsetu with its own user, creates the tables, and writes the connection to your .env file, which
git ignores. Running it again is safe.
"""
import getpass
import os
import re
import secrets
import shutil
from pathlib import Path

import psycopg
from psycopg import sql

ENV = Path(__file__).resolve().parents[2] / ".env"
NAME = "bolsetu"


def working(url):
    try:
        psycopg.connect(url, connect_timeout=5).close()
        return True
    except psycopg.Error:
        return False


def main():
    if not ENV.exists():
        shutil.copy(ENV.with_name(".env.example"), ENV)
    text = ENV.read_text(encoding="utf-8")
    existing = re.search(r"^DATABASE_URL=(\S+)", text, re.M)
    if existing and working(existing.group(1)):
        url = existing.group(1)
        print("Your .env already points to a database that works. Nothing was changed there.")
    else:
        host = input("Host [localhost]: ").strip() or "localhost"
        port = input("Port [5432]: ").strip() or "5432"
        password = getpass.getpass("Password you chose for the postgres user (it stays hidden): ")
        try:
            admin = psycopg.connect(host=host, port=port, user="postgres", password=password,
                                    dbname="postgres", autocommit=True, connect_timeout=10)
        except psycopg.OperationalError as exc:
            raise SystemExit(f"Could not connect. Check that PostgreSQL is running and the password "
                             f"is right.\n{exc}")
        own = secrets.token_urlsafe(24)
        with admin:
            found = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (NAME,)).fetchone()
            admin.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                sql.SQL("ALTER" if found else "CREATE"), sql.Identifier(NAME), sql.Literal(own)))
            # One made by hand in pgAdmin belongs to postgres, so hand it to BolSetu's own user.
            made = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (NAME,)).fetchone()
            admin.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}" if made else "CREATE DATABASE {} OWNER {}")
                          .format(sql.Identifier(NAME), sql.Identifier(NAME)))
        url = f"postgresql://{NAME}:{own}@{host}:{port}/{NAME}"
        text = re.sub(r"^DATABASE_URL=.*\n?", "", text, flags=re.M).rstrip("\n")
        ENV.write_text(f"{text}\n\n# Your own database. Keep this line private.\nDATABASE_URL={url}\n",
                       encoding="utf-8")

    os.environ["DATABASE_URL"] = url
    from bolsetu import db  # Imported here so that it uses the new address.
    db.init()
    with psycopg.connect(url) as connection:
        tables = [row[0] for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")]
    print(f"Ready. Database {NAME} has {len(tables)} tables: {', '.join(tables)}.")
    print("Start the app from the main folder with: python backend/app.py")


if __name__ == "__main__":
    main()
