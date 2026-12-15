# Preocupações de implementação: diagnóstico online

### C01 — Permissão mínima do token de comentário (T9)
- **Tipo:** risco e decisão pendente.
- **Teste (2026-12-14):** usei o token de leitura (Actions, Contents e Metadata: read, só no sandbox) e fiz um único POST com corpo vazio em `commits/b10485e/comments`. O corpo vazio impede que algum comentário seja criado.
  - Resposta: **403** "Resource not accessible by personal access token", com `x-accepted-github-permissions: contents=read`.
  - Com o mesmo token, `GET commits/{sha}` e `GET git/trees/{sha}` respondem 200 (`contents=read`) e `GET commits/{sha}/comments` responde 200 (`metadata=read`).
- **Conclusão:** *Contents: read* não basta para criar um comentário em commit, apesar de o cabeçalho e a documentação indicarem "read". Na prática, o mínimo é *Contents: write*. Não testei com um token de escrita.
- **Risco:** um token com *Contents: write*, mesmo restrito ao sandbox, consegue alterar arquivos e criar commits pela API.
- **Alternativa:** publicar o diagnóstico num comentário de issue do sandbox. Isso exige *Issues: write*, que não dá acesso a arquivos. O comentário levaria o link do commit e da execução.
- **Status:** decidido em 2026-12-14. A publicação vai para uma issue fixa do sandbox, com *Issues: write* (design, seção 11). O comentário no commit fica como alternativa descartada.
- **Revisão (2026-12-14):** o André voltou ao comentário no commit, com *Contents: write* e proteções: cliente de escrita com lista permitida, token só com `publish=comment` e validade curta, e ruleset na `main` (design, seção 12). A publicação em issue fica registrada como alternativa de menor privilégio.

### C02 — Janela ABA na posse do job durante o desligamento (T11)
- **Tipo:** risco conhecido.
- **Cenário:** depois do prazo de tolerância, `release` devolve o job e decrementa `attempts`. Se outro worker pegar o mesmo job em seguida, `attempts` volta ao valor que a thread antiga ainda guarda, e um `save` atrasado dessa thread passa pela verificação de posse.
- **Impacto:** com `publish = "comment"`, pode sair um comentário duplicado, raro. O marcador reduz esse risco, mas não o elimina numa corrida. Com a publicação desligada, perde-se um diagnóstico.
- **Por que é aceitável:** a janela é mínima, porque o processo fecha o pool logo depois do `release`.
- **Melhoria futura:** usar na posse um token por claim, como uma sequência ou o `lease_until`.

### C03 — Teto do log dividido entre os jobs que falharam (design, seção 9)
- **Tipo:** risco conhecido.
- **Cenário:** o teto total (`LOG_CAP_BYTES`) é dividido igualmente entre os jobs com falha. Com vários jobs, a parte de cada um diminui.
- **Impacto:** o corte pode tirar justamente o trecho relevante, como nos casos `log_cortado` da avaliação em falhas reais.
- **Por que é aceitável:** na demonstração o sandbox costuma ter um job com falha por execução.
- **Melhoria futura:** um redutor de log melhor, como feature separada e medida contra a linha de base.

### C04 — `allow_fallback=False` no worker (T11)
- **Tipo:** desvio deliberado.
- **O que é:** o worker chama `diagnose(..., allow_fallback=False)`, igual ao `eval`. Só o comando `diagnose` avulso permite o fallback de modelo.
- **Por quê:** a cota diária é única e compartilhada com os evals. Um segundo modelo gastaria cota sem aviso, e o diagnóstico gravado deve ser do modelo configurado.

### C05 — Chamadas parciais quando a cota diária acaba no meio do diagnóstico (T11)
- **Tipo:** comportamento conhecido (resolvido na T11).
- **O que acontece:** se `DailyLimitReached` vier no meio do grafo, as chamadas já feitas se perdem. Os `call_records` parciais vão para o `last_error` do job, e o job é liberado para o início do próximo dia UTC, sem contar tentativa.
- **Custo aceito:** só ocorre na borda da cota diária, com modelos gratuitos.

### C06 — Um worker por padrão
- **Tipo:** decisão de configuração.
- **Motivo:** o `docker-compose.yml` sobe um worker, porque a cota diária é única. Mais workers dividiriam a mesma cota e aumentariam as chamadas parciais da C05.

### C07 — URL assinada do log do job nos logs do processo (achado da demonstração, T15)
- **Tipo:** achado de segurança, corrigido na T15a.
- **O que aconteceu:** na demonstração real, com `serve` e `worker` em `logging` INFO, o logger do `httpx` registrou a URL completa do download do log do job. É o redirect pré-assinado do armazenamento do GitHub, com `sig=` na query, e dá acesso ao log por cerca de 10 minutos.
- **Impacto:** quem lê os logs do container dentro dessa janela consegue baixar o log do job. Os tokens não vazaram: a requisição assinada não leva credencial, e os cabeçalhos não aparecem em INFO.
- **Correção:** uma única configuração de logging para `serve` e `worker`, com os loggers `httpx` e `httpcore` em WARNING (o `httpcore` registra cabeçalhos em DEBUG). Há um teste garantindo que nenhum registro contém `sig=` ao seguir o redirect.
- **Auditoria dos demais loggers:** os erros do cliente do GitHub descartam a mensagem original do `httpx` (só o tipo, `from None`). O cliente do OpenRouter não põe cabeçalhos nas mensagens. O `uvicorn.access` registra só caminho e IP. Os loggers do próprio pacote registram ids de job, repositório e tipo de erro, sem URL nem cabeçalho.

### C08 — `\n` literal nas evidências de várias linhas em `diagnoses show` (achado da demonstração, T15)
- **Tipo:** defeito de exibição, corrigido na T15a.
- **O que aconteceu:** o `_safe` da CLI escapa todo caractere não imprimível por segurança do terminal, inclusive a quebra de linha. Por isso uma citação do diff com várias linhas aparecia numa linha só, com `\n` literal.
- **Correção:** cada linha da citação sai numa linha própria, indentada, e continua passando pelo `_safe` (ESC e `\r` seguem escapados). O comentário já usava bloco cercado com as linhas reais, e um teste do texto renderizado passou a fixar isso.
