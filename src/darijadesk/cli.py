"""Command line entry point."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.seed import seed_database
from darijadesk.config import Settings
from darijadesk.domain.errors import PackValidationError
from darijadesk.shop_pack.importer import import_pack

app = typer.Typer(no_args_is_help=True, add_completion=False, help="DarijaDesk operator CLI.")

PackOption = Annotated[Path | None, typer.Option("--pack", help="Shop pack directory.")]
DatabaseOption = Annotated[
    Path | None, typer.Option("--database", help="SQLite file to read or update.")
]


def _database(path: Path | None) -> Database:
    database = Database(path or Settings().database_path)
    database.initialize()
    return database


@app.command("seed")
def seed(pack: PackOption = None, database: DatabaseOption = None) -> None:
    """Load a shop pack plus synthetic customers and orders."""
    settings = Settings()
    summary = seed_database(_database(database), pack or settings.shop_pack_dir)
    typer.echo(
        f"seeded {summary.products} products, {summary.orders} orders, "
        f"{summary.customers} customers, {summary.faq_entries} FAQ entries"
    )


@app.command("import-shop")
def import_shop(
    pack_dir: Annotated[Path, typer.Argument(help="Shop pack directory.")],
    skip_invalid: Annotated[
        bool,
        typer.Option("--skip-invalid", help="Import valid rows and report rejected ones."),
    ] = False,
    report: Annotated[
        Path | None, typer.Option("--report", help="Path of the rejection report.")
    ] = None,
    database: DatabaseOption = None,
) -> None:
    """Validate and import a shop pack into the database."""
    try:
        summary = import_pack(
            _database(database),
            pack_dir,
            skip_invalid=skip_invalid,
            report_path=report,
        )
    except PackValidationError as exc:
        for issue in exc.issues:
            typer.echo(issue, err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"imported {summary.products} products, {summary.faq_entries} FAQ entries, "
        f"{summary.delivery_zones} delivery zones (pack {summary.pack_hash[:12]})"
    )
    if summary.skipped_invalid:
        typer.echo(f"rejected {len(summary.issues)} rows; see the import report", err=True)
