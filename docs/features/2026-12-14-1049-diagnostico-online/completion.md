# Conclusão — diagnóstico online

## O que foi entregue

Etapa 1 online da spec: um receptor de webhook do GitHub (`workflow_run`, assinatura HMAC, lista de repositórios permitidos) que só enfileira; recuperação de falhas perdidas na subida; fila no Postgres com posse, tentativas, espera e `dead`; um worker que coleta o log do job e o diff do commit, roda o grafo de diagnóstico existente com um modelo `:free` e salva o diagnóstico com chamadas, tokens e tempo; publicação opcional de um único comentário por falha no commit, por um cliente de escrita restrito a uma rota; comandos `serve`, `worker`, `db migrate` e `diagnoses list/show`; docker-compose e passo a passo no README.

## Demonstração real (2026-12-15)

Sandbox `zanwalker-dev/incident-copilot-sandbox`, branch `fail/online-demo` com um `import os` não usado (Ruff F401). Webhook via smee.

| | Tentativa 1 (`publish = "off"`) | Tentativa 2 (`publish = "comment"`) |
| --- | --- | --- |
| Diagnóstico | id 1 | id 2 |
| Categoria e confiança | `lint`, 98% | `lint`, 98% |
| Arquivo suspeito | `src/freight/regions.py:1` | `src/freight/regions.py:1` |
| Evidências | conferidas (log e diff) | conferidas (log e diff) |
| Chamadas ao modelo | 1 | 1 |
| Tokens (entrada/saída) | 2215 / 1933 | 1907 / 2194 |
| Tempo do diagnóstico | 11,7 s | 11,0 s |
| Do push ao diagnóstico salvo | cerca de 30 s depois do fim do CI | cerca de 30 s depois do fim do CI |
| Comentário | não publicado | [commitcomment-215365558](https://github.com/zanwalker-dev/incident-copilot-sandbox/commit/9a451352df90233868363d2e2bfcfe74d138265e#commitcomment-215365558) |

Os eventos intermediários do `workflow_run` foram ignorados com 204, e só o de conclusão com falha foi enfileirado (202). O token de escrita usado na demonstração foi revogado pelo André depois dela.

Achados da demonstração, corrigidos antes de publicar: a URL assinada do log do job aparecia no log do processo (C07) e as evidências de várias linhas apareciam com `\n` literal no `diagnoses show` (C08).

## Métricas da branch

- 52 commits, 67 arquivos, cerca de 8,7 mil linhas acrescentadas.
- Suíte padrão: 572 testes; testes de banco: 41. CI verde no último push verificado.
- Custo de LLM do desenvolvimento: chamadas gratuitas apenas (1 para a gravação do teste de ponta a ponta, 2 na demonstração).

## Pendências

- **M4:** com a cota diária esgotada, um job que só falta publicar também espera a virada do dia UTC.
- **M7:** o lease não é renovado; com mais de um worker, um diagnóstico longo pode ser retomado por outro e gastar chamada de novo.
- **Repo removido da lista:** o worker não confere `allowed_repos` antes de diagnosticar; um job de um repositório retirado da lista ainda gasta uma chamada antes de a publicação ser recusada.
- **C02:** janela rara no desligamento depois do prazo do SIGTERM (comentário duplicado ou diagnóstico perdido).
- **C03:** o teto do log é dividido entre os jobs com falha; com muitos jobs, o trecho relevante pode ser cortado.
- **M5:** com o worker no ar, não rodar evals no host (a trava da cota não atravessa o bind mount no macOS).
- Requisito operacional: os tokens de leitura e de escrita precisam ser da mesma conta, para o marcador ser reconhecido.

## Próximos passos sugeridos

Correção com PR (etapa seguinte da spec), mantendo o token de escrita fora de qualquer ferramenta do agente, como registrado no design (seção 12).
