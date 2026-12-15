# Revisão — diagnóstico online

Branch `feature/diagnostico-online`, de `e4d4bb6` (base na `main`) até `a39ad25`.

## Como foi revisado

- **Por tarefa:** cada tarefa do plano (T1 a T14, mais T11b e T15a) passou por uma revisão de conformidade com o design e de qualidade, com rodadas de correção até ficar sem achados críticos ou importantes. As revisões de concorrência (T4) e do worker (T11) usaram o modelo mais capaz.
- **Demonstração real (T15):** a execução no sandbox revelou dois defeitos que os testes não pegavam (C07 e C08 em `implementation-concerns.md`), corrigidos e revisados na T15a antes de publicar.
- **Branch inteira:** uma revisão final no modelo mais capaz, uma única onda de correções e uma re-revisão restrita a essa onda.

## Revisão final da branch

Veredito: pronta para merge com correções. Nenhum crítico, 2 importantes e 8 menores.

| Id | Achado | Destino |
| --- | --- | --- |
| I1 | `incident-copilot.toml` embutido na imagem; um rebuild esquecido mantinha `publish = "comment"` (aconteceu na demonstração) | corrigido: TOML montado só leitura, caminho em `INCIDENT_COPILOT_CONFIG`, saída 2 se faltar |
| I2 | o Docker matava o worker em 10 s, antes do prazo de 30 s para devolver o job | corrigido: `stop_grace_period: 45s` |
| M1 | todo segredo do `.env` ia para todo container | corrigido: `environment` explícito por serviço |
| M2 | marcador forjado por terceiros suprimia o comentário | corrigido: só vale marcador da conta dos tokens (`GET /user` com o token de leitura) |
| M3 | paginação comparava só o host do `Link: next` | corrigido: esquema, host e porta; URL inválida vira `CollectError` |
| M4 | cota esgotada também atrasa jobs que só faltam publicar | pendência (completion.md) |
| M5 | `flock` da cota não atravessa o bind mount no macOS | documentado nos riscos do README |
| M6 | o cliente de escrita não conferia `allowed_repos` | corrigido: publicação recusada fora da lista |
| M7 | lease não renovado | pendência (completion.md); sem efeito com um worker |
| M8 | pool esperava 30 s com o banco fora | corrigido: 10 s |

Também entraram na onda: os detalhes adiados da T15a e a linha duplicada da recuperação.

## Re-revisão da onda

Todos os achados resolvidos, sem quebra nova. Pontos conferidos: nenhuma mensagem de erro ou aviso leva token; `${VAR:-}` não esconde variável obrigatória; o token de escrita só é lido com `publish = "comment"`; a recusa fora de `allowed_repos` não gasta chamada de LLM. Um ajuste de README (alternativa de rodar evals pelo container, que não funciona) foi feito em `a39ad25`.

## Verificação

- Suíte padrão, sem rede: 572 passaram, 5 pulados. `ruff check`, `ruff format --check` e `mypy` limpos.
- Testes de banco (`-m db`) num Postgres 17 local descartável: 41 passaram, incluindo o fluxo de ponta a ponta com GitHub simulado e modelo em replay.
