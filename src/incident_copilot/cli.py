"""Interface de linha de comando do incident-copilot."""

import json
import logging
import os
import signal
import socket
import subprocess
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import psycopg
import typer
from fastapi import FastAPI
from psycopg_pool import ConnectionPool

from incident_copilot import __version__
from incident_copilot.collect import collect_case, plant_secrets
from incident_copilot.config import (
    API_KEY_ENV_VAR,
    CONFIG_ENV_VAR,
    MODE_ENV_VAR,
    Mode,
    Settings,
    api_key,
    load_settings,
)
from incident_copilot.diagnosis.graph import DiagnosisResult, diagnose
from incident_copilot.evals.cases import FailureCase, load_case, load_cases
from incident_copilot.evals.report import render_report, summarize
from incident_copilot.evals.runner import RunResults, run_dir, run_eval
from incident_copilot.lca.cases import import_cases, load_real_cases, repos_shared_with_dev
from incident_copilot.lca.dataset import (
    DatasetIntegrityError,
    cache_path,
    default_cache_root,
    fetch,
    load_pin,
    load_rows,
)
from incident_copilot.lca.freeze import DEFAULT_FROZEN_PATH, NotFrozenError, check_frozen
from incident_copilot.lca.report import render_real_report, summarize_real
from incident_copilot.llm.client import OpenRouterClient, ReplayMiss
from incident_copilot.llm.limits import RateLimiter
from incident_copilot.llm.recordings import RecordingStore
from incident_copilot.online.db import make_pool, migrate, pending_migrations
from incident_copilot.online.github import (
    CollectError,
    GitHubCommentWriter,
    GitHubReader,
)
from incident_copilot.online.queue import PostgresJobQueue
from incident_copilot.online.settings import (
    READ_TOKEN_ENV_VAR,
    WEBHOOK_SECRET_ENV_VAR,
    MissingEnv,
    load_online_env,
)
from incident_copilot.online.store import DiagnosisRecord, DiagnosisRepo, PostgresDiagnosisRepo
from incident_copilot.online.webhook import create_app, recover
from incident_copilot.online.worker import Worker, make_signal_handler, supervise

app = typer.Typer(help="Copiloto que diagnostica falhas de CI com modelos gratuitos.")

lca_app = typer.Typer(help="Avaliação em falhas reais do dataset LCA CI builds repair.")
app.add_typer(lca_app, name="lca")

db_app = typer.Typer(help="Banco de dados do modo online.")
app.add_typer(db_app, name="db")

diagnoses_app = typer.Typer(help="Diagnósticos registrados pelo modo online.")
app.add_typer(diagnoses_app, name="diagnoses")

ConfigOption = Annotated[Path, typer.Option("--config", help="Arquivo de configuração TOML.")]
OnlineConfigOption = Annotated[
    Path,
    typer.Option(
        "--config",
        envvar=CONFIG_ENV_VAR,
        help=f"Arquivo de configuração TOML (ou a variável {CONFIG_ENV_VAR}).",
    ),
]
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
    try:
        settings = load_settings(config)
    except IsADirectoryError as exc:
        # O Docker cria um diretório quando a origem de um bind mount não existe.
        typer.echo(
            f"error: o caminho da configuração é um diretório, não um arquivo: {config}", err=True
        )
        raise typer.Exit(2) from exc
    except FileNotFoundError as exc:
        typer.echo(f"error: arquivo de configuração não encontrado: {config}", err=True)
        raise typer.Exit(2) from exc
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


RealConfigOption = Annotated[Path, typer.Option("--config", help="Arquivo de configuração TOML.")]
PinOption = Annotated[Path, typer.Option(help="Arquivo com a revisão fixada.")]
CacheOption = Annotated[
    Path | None,
    typer.Option(help="Pasta de cache (padrão: INCIDENT_COPILOT_LCA_CACHE ou ~/.cache)."),
]
RealRootOption = Annotated[Path, typer.Option("--root", help="Pasta dos casos reais.")]
RealReportsOption = Annotated[Path, typer.Option("--reports", help="Raiz dos relatórios reais.")]
SplitOption = Annotated[str, typer.Option("--split", help="Divisão: dev ou test.")]


def _real_cases(split: str, pin: Path, cache: Path | None, root: Path) -> list[FailureCase]:
    if split not in ("dev", "test"):
        typer.echo("error: --split deve ser dev ou test", err=True)
        raise typer.Exit(2)
    side: Literal["dev", "test"] = "dev" if split == "dev" else "test"
    parquet = cache_path(load_pin(pin), cache or default_cache_root())
    if not parquet.is_file():
        typer.echo(f"dataset não encontrado em {parquet}; rode `lca fetch` primeiro", err=True)
        raise typer.Exit(2)
    if not (root / "split.yaml").is_file():
        typer.echo(f"casos não importados em {root}; rode `lca import` primeiro", err=True)
        raise typer.Exit(2)
    return load_real_cases(parquet, root, split=side)


@lca_app.command("eval")
def lca_eval_command(
    split: SplitOption,
    mode: ModeOption = None,
    pin: PinOption = Path("evals/real/dataset.yaml"),
    cache: CacheOption = None,
    root: RealRootOption = Path("evals/real"),
    reports: RealReportsOption = Path("reports/real"),
    frozen: Annotated[Path, typer.Option(help="Arquivo do congelamento.")] = DEFAULT_FROZEN_PATH,
    config: RealConfigOption = Path("incident-copilot.real.toml"),
) -> None:
    """Roda a avaliação nas falhas reais; a divisão test exige configuração congelada."""
    settings = _settings(config, mode)
    selected = _real_cases(split, pin, cache, root)
    if split == "test":
        try:
            check_frozen(
                settings,
                [c.id for c in selected],
                frozen,
                pin_path=pin,
                check_src=settings.llm.mode != "replay",
            )
        except NotFrozenError as exc:
            typer.echo(f"error: rodada de teste recusada: {exc}", err=True)
            raise typer.Exit(2) from exc
    try:
        results = run_eval(
            selected, settings=settings, llm=_backend(settings), reports_root=reports
        )
    except ReplayMiss as exc:
        typer.echo(f"replay sem gravação: {exc}", err=True)
        raise typer.Exit(1) from exc
    directory = run_dir(reports, settings, [c.id for c in selected])
    done = sum(1 for r in results.cases.values() if r.status == "done")
    typer.echo(f"pasta: {directory}")
    typer.echo(f"concluídos: {done}/{len(selected)}")
    typer.echo(f"parada: {results.stopped_reason or 'nenhuma'}")


@lca_app.command("report")
def lca_report_command(
    split: SplitOption,
    baseline: Annotated[
        list[str] | None,
        typer.Option("--baseline", help="NOME=CAMINHO de um results.json de referência."),
    ] = None,
    error_analysis: Annotated[
        Path, typer.Option(help="YAML id -> {motivo, justificativa} (opcional).")
    ] = Path("evals/real/error_analysis.yaml"),
    pin: PinOption = Path("evals/real/dataset.yaml"),
    cache: CacheOption = None,
    root: RealRootOption = Path("evals/real"),
    reports: RealReportsOption = Path("reports/real"),
    config: RealConfigOption = Path("incident-copilot.real.toml"),
) -> None:
    """Grava report.md na pasta da rodada, com intervalos de Wilson e fatias."""
    settings = _settings(config, None)
    selected = _real_cases(split, pin, cache, root)
    baselines: dict[str, Path] = {}
    for item in baseline or []:
        name, sep, path = item.partition("=")
        if not sep or not name or not path:
            typer.echo(f"error: --baseline deve ser NOME=CAMINHO, recebido {item!r}", err=True)
            raise typer.Exit(2)
        baselines[name] = Path(path)
    directory = run_dir(reports, settings, [c.id for c in selected])
    results_path = directory / "results.json"
    if not results_path.is_file():
        typer.echo(f"sem resultados em {results_path}; rode `lca eval` primeiro", err=True)
        raise typer.Exit(2)
    results = RunResults.model_validate_json(results_path.read_text(encoding="utf-8"))
    try:
        shared_repos: list[str] = []
        shared_ids: frozenset[str] = frozenset()
        if split == "test":
            shared_repos, shared_ids = repos_shared_with_dev(root)
        summary = summarize_real(
            results,
            selected,
            line_tolerance=settings.diagnosis.line_tolerance,
            sensitivity_exclude=shared_ids,
        )
        text = render_real_report(
            summary,
            baselines=baselines,
            error_analysis=error_analysis,
            sensitivity_repos=shared_repos,
        )
    except (OSError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    (directory / "report.md").write_text(text, encoding="utf-8")
    typer.echo(f"relatório gravado em {directory / 'report.md'}")


@db_app.command("migrate")
def db_migrate_command() -> None:
    """Aplica as migrações pendentes no banco de DATABASE_URL (a URL nunca é impressa)."""
    try:
        database_url = load_online_env(need_comment=False).database_url
    except MissingEnv as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    try:
        with psycopg.connect(database_url, autocommit=True) as conn:
            applied = migrate(conn)
    except psycopg.Error as exc:
        typer.echo(f"error: falha ao migrar o banco ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from exc
    if not applied:
        typer.echo("nada a aplicar")
        return
    for version in applied:
        typer.echo(f"aplicada: {version}")


def _fail(message: str, code: int) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(code)


def _writer(token: str) -> GitHubCommentWriter:
    """Cliente de escrita restrito a comentários em commit (os testes trocam esta fábrica)."""
    return GitHubCommentWriter(token)


def _open_pool(database_url: str) -> ConnectionPool:
    try:
        return make_pool(database_url)
    except psycopg.Error as exc:
        raise _fail(f"falha ao conectar ao banco ({type(exc).__name__})", 1) from exc


def _run_server(application: FastAPI, host: str, port: int) -> None:
    """Sobe o uvicorn (os testes trocam esta função)."""
    import uvicorn

    uvicorn.run(application, host=host, port=port, log_level="info")


def configure_logging() -> None:
    """Configura o logging dos processos de longa duração (serve e worker)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # O httpx registra em INFO a URL completa (a do log do GitHub é pré-assinada, com `sig=`) e o
    # httpcore registra cabeçalhos em DEBUG (`Authorization`): ambos ficam em WARNING.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


@app.command("serve")
def serve_command(
    config: OnlineConfigOption = Path("incident-copilot.toml"),
    host: Annotated[str, typer.Option(help="Endereço de escuta.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(min=1, max=65535, help="Porta de escuta.")] = 8000,
) -> None:
    """Sobe o receptor do webhook, após recuperar as falhas perdidas (só enfileira)."""
    settings = _settings(config, None)
    typer.echo(f"receptor subindo (config: {config})")
    try:
        # Nunca lê o token de comentário: o receptor não escreve no GitHub.
        env = load_online_env(need_comment=False)
        secret = (env.webhook_secret or "").strip()
        if not secret:
            raise MissingEnv(WEBHOOK_SECRET_ENV_VAR)
        if env.read_token is None:
            raise MissingEnv(READ_TOKEN_ENV_VAR)
    except MissingEnv as exc:
        raise _fail(str(exc), 2) from exc
    pool = _open_pool(env.database_url)
    try:
        try:
            with pool.connection() as conn:
                pending = pending_migrations(conn)
        except psycopg.Error as exc:
            raise _fail(f"falha ao consultar as migrações ({type(exc).__name__})", 1) from exc
        if pending:
            raise _fail(
                f"migrações pendentes ({', '.join(pending)}); rode incident-copilot db migrate",
                2,
            )
        configure_logging()
        queue = PostgresJobQueue(pool, settings.queue)
        try:
            with GitHubReader(env.read_token) as reader:
                # O total de jobs criados sai só pelo log de `recover`, sem repetir aqui.
                recover(reader, queue, settings.online, now=datetime.now(UTC))
        except psycopg.Error as exc:
            raise _fail(f"falha na recuperação ({type(exc).__name__})", 1) from exc
        application = create_app(queue=queue, secret=secret, settings=settings.online)
        _run_server(application, host, port)
    finally:
        pool.close()


@app.command("worker")
def worker_command(config: OnlineConfigOption = Path("incident-copilot.toml")) -> None:
    """Consome a fila de falhas e diagnostica em modo live (SIGTERM/SIGINT encerram limpo)."""
    settings = _settings(config, None)
    if settings.llm.mode != "live":
        raise _fail(f"o worker exige mode = live (no TOML ou em {MODE_ENV_VAR}=live)", 2)
    key = api_key()
    if not key:
        raise _fail(f"o worker exige a variável de ambiente {API_KEY_ENV_VAR}", 2)
    publishing = settings.online.publish == "comment"
    try:
        env = load_online_env(need_comment=publishing)
        if env.read_token is None:
            raise MissingEnv(READ_TOKEN_ENV_VAR)
    except MissingEnv as exc:
        raise _fail(str(exc), 2) from exc
    writer = _writer(env.comment_token) if publishing and env.comment_token else None
    try:
        pool = _open_pool(env.database_url)
    except BaseException:
        if writer is not None:
            writer.close()
        raise
    reader: GitHubReader | None = None
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        try:
            with pool.connection() as conn:
                pending = pending_migrations(conn)
        except psycopg.Error as exc:
            raise _fail(f"falha ao consultar as migrações ({type(exc).__name__})", 1) from exc
        if pending:
            raise _fail(
                f"migrações pendentes ({', '.join(pending)}); rode incident-copilot db migrate",
                2,
            )
        limiter = RateLimiter(
            settings.llm.state_dir / "limits.json",
            per_minute=settings.limits.requests_per_minute,
            per_day=settings.limits.requests_per_day,
        )
        reader = GitHubReader(env.read_token)
        comment_author = None
        if publishing:
            # Login da conta dos tokens, lido com o token de leitura (o de escrita só faz o POST).
            try:
                comment_author = reader.authenticated_login()
            except CollectError as exc:
                raise _fail(
                    f"não foi possível obter o login da conta do token de leitura (GET /user):"
                    f" {exc}",
                    2,
                ) from exc
        # Em live sem RecordingStore: nenhum dado online vira gravação em disco.
        client = OpenRouterClient(settings.llm, None, limiter, api_key=key)

        def diagnose_fn(log: str, diff: str) -> DiagnosisResult:
            return diagnose(log, diff, llm=client, settings=settings, allow_fallback=False)

        stop, force = threading.Event(), threading.Event()
        worker = Worker(
            queue=PostgresJobQueue(pool, settings.queue),
            repo_store=PostgresDiagnosisRepo(pool),
            reader=reader,
            writer=writer,
            diagnose_fn=diagnose_fn,
            limiter=limiter,
            settings=settings,
            worker_id=f"{socket.gethostname()}-{os.getpid()}",
            comment_author=comment_author,
            sleep=stop.wait,
        )
        handler = make_signal_handler(stop, force)
        for sig in previous:
            signal.signal(sig, handler)
        configure_logging()
        typer.echo(f"worker no ar (config: {config}, publicação: {settings.online.publish})")
        if supervise(worker, stop, force, grace=settings.queue.shutdown_grace_seconds) != 0:
            raise _fail("worker terminou inesperadamente", 1)
        typer.echo("worker encerrado")
    finally:
        for sig, previous_handler in previous.items():
            if previous_handler is not None:  # None: handler instalado fora do Python
                signal.signal(sig, previous_handler)
        if reader is not None:
            reader.close()
        if writer is not None:
            writer.close()
        pool.close()


BAHIA = ZoneInfo("America/Bahia")
CONDITION_LABELS = {"log_only": "só log", "log_and_diff": "log + diff"}


def _diagnosis_repo() -> DiagnosisRepo:
    """Repositório de diagnósticos no banco de DATABASE_URL (os testes trocam esta fábrica)."""
    try:
        database_url = load_online_env(need_comment=False).database_url
    except MissingEnv as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    try:
        return PostgresDiagnosisRepo(make_pool(database_url))
    except psycopg.Error as exc:
        typer.echo(f"error: falha ao conectar ao banco ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from exc


@contextmanager
def _open_repo() -> Iterator[DiagnosisRepo]:
    """Abre o repositório, fecha o pool no fim e traduz erros do banco em saída 1."""
    repo = _diagnosis_repo()
    try:
        yield repo
    except psycopg.Error as exc:
        typer.echo(f"error: {type(exc).__name__}", err=True)
        raise typer.Exit(1) from exc
    finally:
        close = getattr(repo, "close", None)
        if close is not None:
            close()


def _safe(text: object) -> str:
    """Escapa caracteres não imprimíveis (ESC, \\r, \\n...) de texto vindo do modelo."""
    return "".join(
        ch if ch == " " or ch.isprintable() else ch.encode("unicode_escape").decode()
        for ch in str(text)
    )


def _when(value: datetime | None) -> str:
    return value.astimezone(BAHIA).strftime("%Y-%m-%d %H:%M") if value else "-"


def _percent(record: DiagnosisRecord) -> str:
    return f"{record.diagnosis.confidence:.0%}" if record.diagnosis else "-"


@diagnoses_app.command("list")
def diagnoses_list_command(
    limit: Annotated[int, typer.Option(min=1, help="Quantidade máxima de linhas.")] = 20,
) -> None:
    """Lista os diagnósticos mais recentes."""
    with _open_repo() as repo:
        records = repo.list(limit)
    header = ("id", "data (Bahia)", "repo", "run/tentativa", "condição", "categoria", "conf.",
              "status", "publicado")  # fmt: skip
    rows = [
        (
            str(r.id),
            _when(r.created_at),
            _safe(r.repo),
            f"{r.run_id}/{r.run_attempt}",
            CONDITION_LABELS[r.condition],
            r.diagnosis.category.value if r.diagnosis else "-",
            _percent(r),
            _safe(r.status),
            "sim" if r.published_at else "não",
        )
        for r in records
    ]
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    for row in [header, *rows]:
        typer.echo("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)))


@diagnoses_app.command("show")
def diagnoses_show_command(diagnosis_id: Annotated[int, typer.Argument(help="Id.")]) -> None:
    """Mostra um diagnóstico completo."""
    with _open_repo() as repo:
        record = repo.get(diagnosis_id)
    if record is None:
        typer.echo(f"error: diagnóstico {diagnosis_id} não encontrado", err=True)
        raise typer.Exit(1)
    out = typer.echo
    out(f"id: {record.id}")
    out(f"criado em: {_when(record.created_at)} (America/Bahia)")
    out(f"repo: {_safe(record.repo)}")
    head = _safe(record.head_sha)
    out(f"execução: {record.run_id} tentativa {record.run_attempt} (commit {head})")
    out(f"condição: {CONDITION_LABELS[record.condition]}")
    out(f"status: {_safe(record.status)} (verificado: {'sim' if record.verified else 'não'})")
    out(f"modelo: {_safe(record.model)} (prompt {_safe(record.prompt_version)})")
    if record.reason:
        out(f"motivo: {_safe(record.reason)}")
    if record.diagnosis:
        d = record.diagnosis
        out(f"categoria: {d.category.value}")
        out(f"confiança: {d.confidence:.0%}")
        out(f"precisa de humano: {'sim' if d.needs_human else 'não'}")
        out(f"causa raiz: {_safe(d.root_cause)}")
        for f in d.suspected_files:
            lines = f":{f.line_start}" if f.line_start is not None else ""
            lines += f"-{f.line_end}" if f.line_end is not None else ""
            out(f"arquivo suspeito: {_safe(f.path)}{lines}")
        for e in d.evidence:
            at = f" (linha {e.line})" if e.line is not None else ""
            head_line = f"evidência [{e.source}]{at}:"
            # Só "\n": "\r" e demais controles seguem escapados. O "\n" final não vira linha vazia.
            quote_lines = e.quote.rstrip("\n").split("\n")
            if len(quote_lines) == 1:
                out(f"{head_line} {_safe(quote_lines[0])}")
            else:
                out(head_line)
                for quote_line in quote_lines:
                    out(f"    {_safe(quote_line)}")
    out(f"chamadas: {record.calls}")
    for c in record.call_records:
        tokens = f"{c.prompt_tokens or 0}/{c.completion_tokens or 0}"
        out(f"  - {_safe(c.model)} {_safe(c.status)} {tokens} tokens")
    out(f"tokens de contexto: {record.context_tokens}")
    out(f"tokens de entrada: {record.input_tokens}")
    out(f"tokens de saída: {record.output_tokens}")
    out(f"tempo: {record.latency_ms} ms")
    if record.comment_url:
        out(f"comentário: {_safe(record.comment_url)} (publicado em {_when(record.published_at)})")
    else:
        out("comentário: não publicado")
