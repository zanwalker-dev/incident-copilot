# Conclusão: diagnóstico em falhas reais

## Resultado

Rodada única nos 48 casos de teste, só com o log, prompt `v5` e modelo `meta/muse-ember-1.1:free`. Intervalo de Wilson de 95%.

| métrica | valor |
| --- | --- |
| arquivo no topo | 83,3% (40/48; IC 70,4–91,3%) |
| linha próxima (±5) | 45,8% (22/48; IC 32,6–59,7%) |
| categoria (rotulados) | 97,8% (45/46) |
| saída inválida | 0/48 |
| evidência válida | 48/48 |
| sensibilidade sem `encode/starlette` | 82,6% (38/46) |

- **Comparação de arquivo no topo:**
  - sintético só log: 65% (13/20);
  - sintético com diff: 95% (19/20);
  - holdout f021: 1/1, que não é uma taxa.
- **Erros (26):**
  - causa fora do log: 18;
  - log cortado: 4;
  - outro: 4.

  O modelo acha o arquivo; a linha fica limitada pelo que o log mostra.
- **Custo:** 48 chamadas, 136.421 tokens de entrada e 72.557 de saída. Latência p50 de 6,4 s e p95 de 11,6 s.

## Cota usada

Chamadas ao modelo, todas `:free`:
- regravação v4: 21;
- dev: 2 rodadas, cerca de 42 gravações;
- linhas de base sintéticas: 41;
- teste: 48.

## Métodos e garantias

- O gabarito vem do diff da correção. Rótulos e divisão foram aprovados antes de qualquer chamada (`c484d43`).
- O plano de análise e o congelamento foram commitados antes da rodada (`b9454b3`). O congelamento cobre:
  - prompt;
  - configuração;
  - árvore `src/`;
  - revisão do dataset.
- A análise de erros usa motivos de uma lista fechada, com precedência e justificativa por caso.
- O CI baixa o dataset com cache e refaz em replay as rodadas de dev e de teste. Ele também confere que o relatório publicado é regerado idêntico.

## Pontos para o André

- **Trechos de log versionados.** Gravações e relatórios contêm trechos curtos de log citados como evidência. Nunca o log inteiro nem o corpo da requisição.
- **Provedores.** O mesmo ID de modelo foi atendido por dois provedores, Meta (32) e Google (16).
- **lca-188 e lca-189.** O caminho era relativo a um subdiretório. Foram contados como erro, porque a regra de comparação não foi mudada depois da rodada.

## Pendências

Branch `fix/*` depois do merge: veja a última seção de `review.md` e o C10.
