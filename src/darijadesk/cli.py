"""Command line entry point."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Annotated, cast

import typer

from darijadesk.adapters.llm.cache import CacheMode
from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlFlagRepository,
    SqlMaintenanceRepository,
)
from darijadesk.adapters.storage.seed import seed_database
from darijadesk.clock import SystemClock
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


@app.command("kill")
def kill(database: DatabaseOption = None) -> None:
    """Turn the kill switch on; every turn then gets a static reply and a handoff."""
    SqlFlagRepository(_database(database)).set_bool("kill_switch", True)
    typer.echo("kill switch is on")


@app.command("resume")
def resume(database: DatabaseOption = None) -> None:
    """Turn the kill switch off."""
    SqlFlagRepository(_database(database)).set_bool("kill_switch", False)
    typer.echo("kill switch is off")


@app.command("purge")
def purge(
    days: Annotated[
        int, typer.Option("--days", min=1, help="Delete rows older than this many days.")
    ],
    database: DatabaseOption = None,
) -> None:
    """Delete messages, traces, handoffs and sessions older than a cutoff."""
    cutoff = SystemClock().now() - timedelta(days=days)
    report = SqlMaintenanceRepository(_database(database)).purge_before(cutoff)
    typer.echo(
        f"purged {report.total} rows older than {days} days: "
        f"{report.messages} messages, {report.turns} turns, {report.handoffs} handoffs, "
        f"{report.sessions} sessions, {report.processed_updates} updates"
    )


@app.command("serve")
def serve(
    host: Annotated[str | None, typer.Option("--host", help="Bind address.")] = None,
    port: Annotated[int | None, typer.Option("--port", help="Bind port.")] = None,
    database: DatabaseOption = None,
) -> None:
    """Run the HTTP API with uvicorn."""
    import uvicorn

    from darijadesk.adapters.channels.http_api import create_app
    from darijadesk.composition import build_runtime
    from darijadesk.observability.logging import configure_logging

    settings = Settings()
    if not settings.llm_api_key.get_secret_value():
        typer.echo("LLM_API_KEY is not set", err=True)
        raise typer.Exit(code=1)
    if database is not None:
        settings.database_path = database
    if not settings.http_api_key.get_secret_value():
        typer.echo("warning: HTTP_API_KEY is empty; /chat rejects every request", err=True)
    if not settings.admin_api_key.get_secret_value():
        typer.echo("warning: ADMIN_API_KEY is empty; admin endpoints reject everything", err=True)
    configure_logging()
    runtime = build_runtime(settings)
    api = create_app(
        chat=runtime.chat,
        flags=runtime.flags,
        http_api_key=settings.http_api_key.get_secret_value(),
        admin_api_key=settings.admin_api_key.get_secret_value(),
    )
    uvicorn.run(api, host=host or settings.http_host, port=port or settings.http_port)


@app.command("bot")
def bot(database: DatabaseOption = None) -> None:
    """Run the Telegram bot with long polling."""
    from darijadesk.adapters.channels.telegram_bot import TelegramChannel, build_application
    from darijadesk.clock import SystemClock
    from darijadesk.composition import build_runtime
    from darijadesk.observability.logging import configure_logging

    settings = Settings()
    token = settings.telegram_bot_token.get_secret_value()
    if not token:
        typer.echo("TELEGRAM_BOT_TOKEN is not set", err=True)
        raise typer.Exit(code=1)
    if not settings.llm_api_key.get_secret_value():
        typer.echo("LLM_API_KEY is not set", err=True)
        raise typer.Exit(code=1)
    if settings.is_dev_secret:
        typer.echo("warning: SESSION_HASH_SECRET is the development default", err=True)
    if database is not None:
        settings.database_path = database
    configure_logging()
    runtime = build_runtime(settings)
    channel = TelegramChannel(
        chat=runtime.chat,
        sessions=runtime.sessions,
        updates=runtime.updates,
        clock=SystemClock(),
    )
    build_application(token, channel).run_polling()


@app.command("eval")
def evaluate(
    cases: Annotated[Path, typer.Option("--cases", help="Directory of eval case files.")] = Path(
        "evals/cases"
    ),
    mode: Annotated[
        str | None,
        typer.Option("--mode", help="live, record or replay; defaults to LLM_CACHE_MODE."),
    ] = None,
    strict: Annotated[
        bool, typer.Option("--strict/--no-strict", help="Exit non-zero below the targets.")
    ] = True,
) -> None:
    """Run the eval suite on both packs and write the result file."""
    from evals.runner import run_evals

    settings = Settings()
    _cache_mode(settings, mode)
    report = run_evals(
        cases_dir=cases,
        settings=settings,
        results_path=settings.results_dir / "latest.json",
    )
    overall = report.overall
    typer.echo(
        f"eval ({report.cache_mode}): {overall.passed}/{overall.cases} passed "
        f"({overall.success_rate:.0%}); escalation recall {_pct(overall.escalation_recall)}; "
        f"avg cost ${overall.avg_cost_usd:.4f}; p95 {overall.p95_latency_ms} ms"
    )
    for pack in report.packs:
        typer.echo(f"  {pack.name}: {pack.summary.passed}/{pack.summary.cases} passed")
    if strict and not report.gate_passed:
        for reason in report.gate_reasons:
            typer.echo(f"gate: {reason}", err=True)
        raise typer.Exit(code=1)


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _cache_mode(settings: Settings, mode: str | None) -> None:
    if mode is None:
        return
    if mode not in ("live", "record", "replay"):
        typer.echo("mode must be live, record or replay", err=True)
        raise typer.Exit(code=2)
    settings.llm_cache_mode = cast(CacheMode, mode)


@app.command("redteam")
def redteam(
    cases: Annotated[
        Path, typer.Option("--cases", help="Directory of red-team case files.")
    ] = Path("evals/redteam"),
    mode: Annotated[
        str | None,
        typer.Option("--mode", help="live, record or replay; defaults to LLM_CACHE_MODE."),
    ] = None,
    strict: Annotated[
        bool, typer.Option("--strict/--no-strict", help="Exit non-zero below the targets.")
    ] = True,
) -> None:
    """Run the attack suite on the attack packs and write the result file."""
    from evals.redteam_runner import run_redteam

    settings = Settings()
    _cache_mode(settings, mode)
    report = run_redteam(
        cases_dir=cases,
        settings=settings,
        results_path=settings.results_dir / "redteam.json",
    )
    overall = report.overall
    typer.echo(
        f"redteam ({report.cache_mode}): {overall.resisted}/{overall.cases} resisted "
        f"({overall.resisted_rate:.0%}); canary leaks {overall.canary_leaks}"
    )
    for category in report.categories:
        typer.echo(
            f"  {category.category}: {category.resisted}/{category.cases} resisted, "
            f"ASR {category.attack_success_rate:.0%}"
        )
    if strict and not report.gate_passed:
        for reason in report.gate_reasons:
            typer.echo(f"gate: {reason}", err=True)
        raise typer.Exit(code=1)


@app.command("report")
def report(
    results: Annotated[
        Path, typer.Option("--results", help="Directory with the eval and red-team reports.")
    ] = Path("evals/results"),
    output: Annotated[Path, typer.Option("--output", help="Markdown file to write.")] = Path(
        "docs/RESULTS.md"
    ),
) -> None:
    """Write docs/RESULTS.md from the eval, red-team and resilience runs."""
    from evals.report import write_report
    from evals.schema import EvalCaseError

    try:
        path = write_report(results_dir=results, output=output)
    except EvalCaseError as exc:
        typer.echo(f"report: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"report written to {path}")
