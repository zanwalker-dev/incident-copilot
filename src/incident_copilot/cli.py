"""Interface de linha de comando do incident-copilot."""

import json
import subprocess
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from incident_copilot import __version__
from incident_copilot.collect import collect_case, plant_secrets
from incident_copilot.config import API_KEY_ENV_VAR, Mode, Settings, api_key, load_settings
from incident_copilot.diagnosis.graph import diagnose
from incident_copilot.evals.cases import load_case, load_cases
from incident_copilot.evals.report import render_report, summarize
from incident_copilot.evals.runner import run_dir, run_eval
from incident_copilot.lca.cases import import_cases
from incident_copilot.lca.dataset import (
    DatasetIntegrityError,
    cache_path,
    default_cache_root,
    fetch,
    load_pin,
    load_rows,
)
from incident_copilot.llm.client import OpenRouterClient, ReplayMiss
from incident_copilot.llm.limits import RateLimiter
from incident_copilot.llm.recordings import RecordingStore

app = typer.Typer(help="Copiloto que diagnostica falhas de CI com modelos gratuitos.")

lca_app = typer.Typer(help="Avaliação em falhas reais do dataset LCA CI builds repair.")
app.add_typer(lca_app, name="lca")

ConfigOption = Annotated[Path, typer.Option("--config", help="Arquivo de configuração TOML.")]
ModeOption = Annotated[
    Mode | None,
    typer.Option("--mode", help="Sobrescreve o modo do LLM: replay, record ou live."),
]


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Mostra a versão e sai.",
        ),
    ] = False,
) -> None:
    """Ponto de entrada dos subcomandos collect, plant-secrets, diagnose e eval."""


def build_backend(settings: Settings, *, state_dir: Path | None = None) -> OpenRouterClient:
    """Monta o cliente do OpenRouter; em replay a chave de API pode faltar."""
    store = RecordingStore(
        settings.llm.recordings_dir, store_request_body=settings.llm.store_request_body
    )
    limiter = RateLimiter(
        (state_dir or settings.llm.state_dir) / "limits.json",
        per_minute=settings.limits.requests_per_minute,
        per_day=settings.limits.requests_per_day,
    )
    return OpenRouterClient(settings.llm, store, limiter, api_key=api_key())


def _backend(settings: Settings) -> OpenRouterClient:
    """Como build_backend, mas sai com código 2 e mensagem clara se faltar a chave."""
    if settings.llm.mode != "replay" and not api_key():
        typer.echo(
            f"error: modo {settings.llm.mode} exige a variável de ambiente {API_KEY_ENV_VAR}; "
            f"defina-a (export {API_KEY_ENV_VAR}=...) ou use --mode replay.",
            err=True,
        )
        raise typer.Exit(2)
    return build_backend(settings)


def _settings(config: Path, mode: Mode | None) -> Settings:
    settings = load_settings(config)
    if mode is not None:
        settings = settings.model_copy(
            update={"llm": settings.llm.model_copy(update={"mode": mode})}
        )
    return settings


def _run_command(cmd: Sequence[str]) -> str:
    return subprocess.run(list(cmd), check=True, capture_output=True, text=True).stdout


@app.command()
def collect(
    branch: Annotated[str, typer.Option(help="Branch da falha no cobaia (fail/<id>).")],
    case_id: Annotated[str, typer.Option(help="Id do caso (nome da pasta).")],
    repo: Annotated[str | None, typer.Option(help="Repositório owner/nome do cobaia.")] = None,
    sandbox_dir: Annotated[Path, typer.Option(help="Clone local do cobaia.")] = Path(
        "../incident-copilot-sandbox"
    ),
    out: Annotated[Path, typer.Option(help="Pasta de saída dos casos.")] = Path(
        "fixtures/failures"
    ),
    force: Annotated[bool, typer.Option("--force", help="Sobrescreve log.txt existente.")] = False,
    config: ConfigOption = Path("incident-copilot.toml"),
) -> None:
    """Coleta log, diff e SHAs de uma falha real do repositório cobaia."""
    try:
        settings = load_settings(config)
        case_dir = collect_case(
            repo=repo or settings.eval.sandbox_repo,
            branch=branch,
            case_id=case_id,
            sandbox_dir=sandbox_dir,
            out_root=out,
            run=_run_command,
            now=datetime.now().astimezone,
            force=force,
        )
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    except FileNotFoundError as exc:
        missing = exc.filename or exc
        typer.echo(
            f"error: arquivo ou programa não encontrado: {missing} "
            "(confira --config, --sandbox-dir e se o gh está instalado).",
            err=True,
        )
        raise typer.Exit(2) from exc
    except json.JSONDecodeError as exc:
        typer.echo(f"error: resposta do gh não é um JSON válido: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"caso gravado em {case_dir}; preencha truth.yaml")


@app.command("plant-secrets")
def plant_secrets_command(
    case_dir: Annotated[Path, typer.Argument(help="Pasta do caso.")],
    kind: Annotated[
        list[str] | None, typer.Option("--kind", help="github, aws ou url (repetível).")
    ] = None,
) -> None:
    """Planta segredos falsos no log do caso (idempotente)."""
    kinds = kind or ["github", "aws", "url"]
    invalid = [k for k in kinds if k not in ("github", "aws", "url")]
    if invalid:
        typer.echo(f"error: unknown kind {invalid}", err=True)
        raise typer.Exit(2)
    planted = plant_secrets(case_dir, [k for k in kinds if k in ("github", "aws", "url")])  # type: ignore[misc]
    typer.echo(f"{len(planted)} segredo(s) plantado(s)")


@app.command("diagnose")
def diagnose_command(
    case_dir: Annotated[Path, typer.Argument(help="Pasta do caso.")],
    mode: ModeOption = None,
    config: ConfigOption = Path("incident-copilot.toml"),
) -> None:
    """Diagnostica um caso e imprime o resultado em JSON (fallback permitido)."""
    settings = _settings(config, mode)
    case = load_case(case_dir)
    try:
        result = diagnose(
            case.log, case.diff, llm=_backend(settings), settings=settings, allow_fallback=True
        )
    except ReplayMiss as exc:
        typer.echo(f"replay sem gravação: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(result.model_dump_json(indent=2))


@app.command("eval")
def eval_command(
    mode: ModeOption = None,
    cases: Annotated[Path, typer.Option(help="Pasta com os casos.")] = Path("fixtures/failures"),
    only: Annotated[
        list[str] | None,
        typer.Option(
            "--only",
            help="Roda só este id (repetível). Cada conjunto de ids usa a sua própria "
            "pasta de relatório.",
        ),
    ] = None,
    reports: Annotated[Path, typer.Option(help="Raiz dos relatórios.")] = Path("reports"),
    config: ConfigOption = Path("incident-copilot.toml"),
) -> None:
    """Roda a avaliação (retomável) e grava report.md com o veredito go/no-go."""
    settings = _settings(config, mode)
    selected = load_cases(cases, only or None)
    try:
        results = run_eval(
            selected, settings=settings, llm=_backend(settings), reports_root=reports
        )
    except ReplayMiss as exc:
        typer.echo(f"replay sem gravação: {exc}", err=True)
        raise typer.Exit(1) from exc
    directory = run_dir(reports, settings, [c.id for c in selected])
    tolerance = settings.diagnosis.line_tolerance
    (directory / "report.md").write_text(
        render_report(results, selected, settings.eval, line_tolerance=tolerance),
        encoding="utf-8",
    )
    summary = summarize(results, selected, settings.eval, line_tolerance=tolerance)
    typer.echo(f"pasta: {directory}")
    typer.echo(f"concluídos: {summary.done}/{summary.total}")
    typer.echo(f"parada: {results.stopped_reason or 'nenhuma'}")
    typer.echo(f"veredito: {summary.verdict}")


@lca_app.command("fetch")
def lca_fetch_command(
    pin: Annotated[Path, typer.Option(help="Arquivo com a revisão fixada.")] = Path(
        "evals/real/dataset.yaml"
    ),
    cache: Annotated[
        Path | None,
        typer.Option(help="Pasta de cache (padrão: INCIDENT_COPILOT_LCA_CACHE ou ~/.cache)."),
    ] = None,
) -> None:
    """Baixa o dataset na revisão fixada, confere o sha256 e imprime o caminho."""
    try:
        path = fetch(load_pin(pin), cache or default_cache_root())
    except DatasetIntegrityError as exc:
        typer.echo(f"integridade do dataset: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(str(path))


@lca_app.command("import")
def lca_import_command(
    pin: Annotated[Path, typer.Option(help="Arquivo com a revisão fixada.")] = Path(
        "evals/real/dataset.yaml"
    ),
    cache: Annotated[
        Path | None,
        typer.Option(help="Pasta de cache (padrão: INCIDENT_COPILOT_LCA_CACHE ou ~/.cache)."),
    ] = None,
    out: Annotated[Path, typer.Option(help="Pasta de saída dos casos reais.")] = Path("evals/real"),
    force: Annotated[
        bool, typer.Option("--force", help="Sobrescreve truth, source e split já existentes.")
    ] = False,
) -> None:
    """Importa os casos do dataset em cache: grava gabarito, rótulo, origem e divisão."""
    parquet = cache_path(load_pin(pin), cache or default_cache_root())
    if not parquet.is_file():
        typer.echo(f"dataset não encontrado em {parquet}; rode `lca fetch` primeiro", err=True)
        raise typer.Exit(2)
    written = import_cases(load_rows(parquet), out, force=force)
    typer.echo(f"{len(written)} casos gravados em {out}")
