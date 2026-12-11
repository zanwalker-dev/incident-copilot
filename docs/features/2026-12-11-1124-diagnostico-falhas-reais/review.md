# Revisão: diagnóstico em falhas reais

## Como foi revisado

Cada uma das 19 tarefas, mais o ajuste 16b, passou por revisão própria, com conformidade ao brief e qualidade. Achados críticos e importantes entraram num ciclo de correção com re-revisão. No fim houve uma revisão da branch inteira, com o modelo mais capaz, e uma única onda de correção, também re-revisada.

## Achados por tarefa que exigiram correção

- **T4.** O relatório usava a tolerância de linha padrão em vez da configurada. Corrigido.
- **T8.** A montagem do log teve 4 rodadas de correção:
  - linha gigante descartando a cabeça ou a cauda do log;
  - máscara quadrática;
  - vazamento de trechos de segredo no ponto de corte;
  - contagem de `omitted_lines` sobrescrita.

  A solução final omite inteira a linha com mais de 4.000 caracteres, antes da máscara.
- **T9.** `splitlines()` deslocava as linhas do gabarito em diffs com form feed ou separadores Unicode. Corrigido; os dados reais não eram afetados.

## Revisão final da branch

O veredito foi **pronto, com correções**, sem nenhum crítico. O que foi verificado:
- o relatório de teste é regerado byte a byte;
- o README bate célula a célula com os relatórios;
- a rodada é única e posterior ao congelamento;
- nenhum log, corpo de requisição ou dado pessoal está versionado.

Importantes:
1. Métricas pré-registradas (chamadas, tokens, latência e os cruzamentos de motivo) ausentes. Publicadas no README e registradas como desvio no C07.
2. O CI não fixava o relatório publicado. Foram adicionados testes de igualdade do relatório e de cobertura exata da análise de erros.
3. A trava do congelamento recusa o replay pela CLI depois de qualquer mudança em `src/`. Fica como follow-up (C10); a reprodução é garantida pelos testes e2e.
4. `state.yaml` e `history.yaml` estavam desatualizados. Corrigidos.

Os menores foram corrigidos em testes e docs:
- regex de privacidade;
- ausência de corpo nas gravações;
- texto do README sobre lint, remoção e trechos de log;
- comandos `lca`;
- relatório dev regerado.

A re-revisão da onda de correção tratou todos os achados, sem quebra nova. A árvore `src/` continua `514a039`, igual ao congelamento.

## Pendências menores mantidas como follow-up

Todas exigiriam mexer em `src/` depois do congelamento. Ficam para uma branch `fix/*`:
- isentar o modo replay da trava de `src/`;
- `load_real_cases` levantar erro quando um id do split falta no parquet;
- isenção `/home/runner-x` na máscara;
- erros HTTP do `lca fetch` sem traceback;
- `fallback_models` no hash;
- refactors e testes de cobertura listados no ledger.
