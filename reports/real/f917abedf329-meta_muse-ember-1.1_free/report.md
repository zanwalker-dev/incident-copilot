# Relatório de falhas reais

## Geral

| conjunto | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| todos | 83.3% (40/48; IC95% 70.4-91.3%) | 83.3% (40/48; IC95% 70.4-91.3%) | 45.8% (22/48; IC95% 32.6-59.7%) | 100.0% (48/48; IC95% 92.6-100.0%) | 0.0% (0/48; IC95% 0.0-7.4%) | 97.8% (45/46; IC95% 88.7-99.6%) |

## Por tipo de correção

| tipo | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| code | 80.6% (29/36; IC95% 65.0-90.2%) | 80.6% (29/36; IC95% 65.0-90.2%) | 47.2% (17/36; IC95% 32.0-63.0%) | 100.0% (36/36; IC95% 90.4-100.0%) | 0.0% (0/36; IC95% 0.0-9.6%) | 97.1% (33/34; IC95% 85.1-99.5%) |
| test_only | 91.7% (11/12; IC95% 64.6-98.5%) | 91.7% (11/12; IC95% 64.6-98.5%) | 41.7% (5/12; IC95% 19.3-68.0%) | 100.0% (12/12; IC95% 75.7-100.0%) | 0.0% (0/12; IC95% 0.0-24.3%) | 100.0% (12/12; IC95% 75.7-100.0%) |

## Por dificuldade

| dificuldade | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 84.0% (21/25; IC95% 65.3-93.6%) | 84.0% (21/25; IC95% 65.3-93.6%) | 44.0% (11/25; IC95% 26.7-62.9%) | 100.0% (25/25; IC95% 86.7-100.0%) | 0.0% (0/25; IC95% 0.0-13.3%) | 100.0% (24/24; IC95% 86.2-100.0%) |
| 1 | 60.0% (3/5; IC95% 23.1-88.2%) | 60.0% (3/5; IC95% 23.1-88.2%) | 60.0% (3/5; IC95% 23.1-88.2%) | 100.0% (5/5; IC95% 56.6-100.0%) | 0.0% (0/5; IC95% 0.0-43.4%) | 100.0% (5/5; IC95% 56.6-100.0%) |
| 2 | 92.9% (13/14; IC95% 68.5-98.7%) | 92.9% (13/14; IC95% 68.5-98.7%) | 42.9% (6/14; IC95% 21.4-67.4%) | 100.0% (14/14; IC95% 78.5-100.0%) | 0.0% (0/14; IC95% 0.0-21.5%) | 92.9% (13/14; IC95% 68.5-98.7%) |
| 3 | 75.0%* (3/4; IC95% 30.1-95.4%) | 75.0%* (3/4; IC95% 30.1-95.4%) | 50.0%* (2/4; IC95% 15.0-85.0%) | 100.0%* (4/4; IC95% 51.0-100.0%) | 0.0%* (0/4; IC95% 0.0-49.0%) | 100.0%* (3/3; IC95% 43.8-100.0%) |

## Lint e não lint

| grupo | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| lint | 84.4% (27/32; IC95% 68.2-93.1%) | 84.4% (27/32; IC95% 68.2-93.1%) | 40.6% (13/32; IC95% 25.5-57.7%) | 100.0% (32/32; IC95% 89.3-100.0%) | 0.0% (0/32; IC95% 0.0-10.7%) | 100.0% (32/32; IC95% 89.3-100.0%) |
| não lint | 81.2% (13/16; IC95% 57.0-93.4%) | 81.2% (13/16; IC95% 57.0-93.4%) | 56.2% (9/16; IC95% 33.2-76.9%) | 100.0% (16/16; IC95% 80.6-100.0%) | 0.0% (0/16; IC95% 0.0-19.4%) | 92.9% (13/14; IC95% 68.5-98.7%) |

\* n pequeno; sem conclusão (n < 5). "-" indica que nenhum caso se aplica.

## Comparação (arquivo no topo)

| conjunto | arquivo no topo |
| --- | --- |
| real | 83.3% (40/48; IC95% 70.4-91.3%) |
| sintético só log | 65.0% (13/20; IC95% 43.3-81.9%) |
| sintético com diff | 95.0% (19/20; IC95% 76.4-99.1%) |

## Exclusões por métrica

- sem rótulo (categoria): 0
- fora da taxonomia (categoria): 2 (lca-108, lca-68)
- sem linhas (linha próxima): 0

## Logs truncados na importação: 1

- lca-68

## Sensibilidade: sem repositórios presentes no dev

| conjunto | arquivo no topo |
| --- | --- |
| sem repositórios do dev | 82.6% (38/46; IC95% 69.3-90.9%) |

Repositórios excluídos: encode/starlette.

Casos excluídos (2): lca-142, lca-144.

## Rastreabilidade

Rodada: de 2026-12-11T18:18:37.536701+00:00 a 2026-12-11T18:24:08.443357+00:00.

Respostas por provedor:

- Google: 16
- Meta: 32

Respostas por modelo:

- meta/muse-ember-1.1:free: 48

## Análise dos erros

Regra: quando mais de um motivo se aplica, vale o primeiro desta ordem: saida_invalida > log_cortado > correcao_fora_do_codigo > causa_fora_do_log > arquivo_do_traceback > outro.

| motivo | casos |
| --- | --- |
| saida_invalida | 0 |
| log_cortado | 4 |
| correcao_fora_do_codigo | 0 |
| causa_fora_do_log | 18 |
| arquivo_do_traceback | 0 |
| outro | 4 |

| caso | motivo | justificativa |
| --- | --- | --- |
| lca-105 | causa_fora_do_log | O modelo apontou httpx/_models.py:1154 (onde o KeyError estoura) e os testes de cookies, mas a correção mudou o padrão de persistent_cookies em httpx/_client.py, que não aparece no log. |
| lca-106 | causa_fora_do_log | Arquivos certos, com as linhas 1 e 26 que o ruff reporta como início do bloco de imports (I001), mas a correção mexeu nas linhas 15, 35 e 37, que o log não mostra. |
| lca-127 | causa_fora_do_log | O doc-builder style só diz que 1 arquivo precisa de reformatação, sem nomeá-lo; o modelo não apontou arquivo, e a correção ficou em src/accelerate/big_modeling.py, ausente do log. |
| lca-128 | causa_fora_do_log | Arquivos certos, com as linhas 15 e 16 que o ruff reporta como início do bloco de imports (I001), mas a correção mexeu nas linhas 39-41 e 31-33, que o log não mostra. |
| lca-129 | causa_fora_do_log | Arquivos certos, com as linhas 1 e 15 que o ruff reporta como início do bloco de imports (I001), mas a correção mexeu nas linhas 62-98 de __init__.py e 33 de modeling.py, que o log não mostra. |
| lca-130 | causa_fora_do_log | Arquivo certo (fsdp_utils.py) com a linha 14 que o ruff reporta como início do bloco de imports (I001), mas a correção foi na linha 20, a 6 linhas, fora da tolerância, e o log não mostra essa linha. |
| lca-142 | causa_fora_do_log | Arquivo certo (starlette/concurrency.py) com a linha 32 que o mypy reporta, mas a correção trocou a anotação na linha 19 e acrescentou from __future__ na linha 1 de _utils.py e exceptions.py, linhas que o log não mostra. |
| lca-155 | log_cortado | O modelo apontou o requirements.txt do rag_handler pelo DEP002, mas a correção incluiu sentence-transformers na lista de exceções de tests/scripts/check_requirements.py, cujo nome só aparece no comando do início do log, que o orçamento de contexto cortou. |
| lca-159 | causa_fora_do_log | Arquivo certo (seaborn/_core/plot.py) com a linha 1815 onde get_layout_engine é usado (F821 e NameError), mas a correção foi no import da linha 43, que o log não mostra. |
| lca-160 | log_cortado | Arquivo certo (tests/test_relational.py) mas sem linha; o traceback original mostra tests/test_relational.py:1077, perto da correção em 1075-1076, porém o orçamento de contexto cortou esse trecho e só sobrou o fim dentro do numpy. |
| lca-180 | causa_fora_do_log | Arquivo certo (errbot/core_plugins/vcheck.py) pelo black --check, mas sem linha; o log só diz would reformat, sem diff nem número de linha, e a correção mexeu nas linhas 50-52. |
| lca-181 | causa_fora_do_log | Arquivo certo (tests/commands_test.py) pelo black --check, mas sem linha; o log só diz would reformat, sem diff nem número de linha, e a correção mexeu nas linhas 115-118. |
| lca-188 | outro | O modelo apontou amazon.py:42 exatamente como o pylint reporta, mas o caminho no log é relativo a tools/accuracy_checker, e o gabarito usa o caminho a partir da raiz do repositório, então o arquivo não casou. |
| lca-189 | outro | O modelo apontou model_evaluator.py:805 exatamente como o pylint reporta, mas o caminho no log é relativo a tools/accuracy_checker, e o gabarito usa o caminho a partir da raiz do repositório, então o arquivo não casou. |
| lca-195 | log_cortado | O ruff do ambiente lint lista src/cowrie/output/oraclecloud.py nas linhas 3 a 58 no início do log, mas o orçamento de contexto só manteve o fim com erros do pyright em outros arquivos, e o modelo não apontou arquivo. |
| lca-21 | causa_fora_do_log | O modelo apontou requirements/requirements.txt pelo DEP002 de type_infer, mas a correção acrescentou import type_infer em mindsdb/__main__.py:37, arquivo que não aparece em nenhum ponto do log. |
| lca-33 | log_cortado | O yapf imprime o diff de sky/resources.py no início do log (linhas 17 em diante), mas o orçamento de contexto omitiu 722 linhas e o modelo só viu o fim do diff sem o nome do arquivo, então não apontou arquivo algum. |
| lca-38 | causa_fora_do_log | Arquivo certo (beetsplug/edit.py) pelo erro do isort, mas sem linha; o isort --check só informa o arquivo, sem trecho nem número de linha, e a correção mexeu nas linhas 26 e 158-266. |
| lca-39 | causa_fora_do_log | Arquivo certo (beetsplug/listenbrainz.py) pelo black --check, mas sem linha; o log só diz would reformat, sem diff nem número de linha, e a correção mexeu na linha 165. |
| lca-40 | causa_fora_do_log | Arquivo certo (test/plugins/test_smartplaylist.py) pelo black --check, mas sem linha; o log só diz would reformat, sem diff nem número de linha, e a correção mexeu nas linhas 244 e 266. |
| lca-41 | causa_fora_do_log | Arquivo certo (beetsplug/listenbrainz.py) pelo isort --check, mas sem linha; o log só diz que os imports estão fora de ordem, sem número de linha, e a correção mexeu nas linhas 6, 13 e 104. |
| lca-43 | causa_fora_do_log | Arquivo certo (beetsplug/listenbrainz.py) pelo black --check, mas sem linha; o log só diz would reformat, sem diff nem número de linha, e a correção mexeu nas linhas 152, 161 e 181. |
| lca-57 | causa_fora_do_log | Arquivo certo (tests/common.py) pelo pyupgrade, mas sem linha; o log só diz Rewriting tests/common.py, sem diff nem número de linha, e a correção mexeu nas linhas 16 e 52-58. |
| lca-60 | causa_fora_do_log | Arquivo certo (tests/repositories/test_get_hacs_json.py) pelo pyupgrade, mas sem linha; o log só lista os arquivos reescritos, sem diff nem número de linha, e a correção mexeu nas linhas iniciais dos testes. |
| lca-68 | outro | Arquivo certo (optuna/samplers/_tpe/sampler.py), mas o modelo usou as linhas 20-23 relativas à docstring do TPESampler que o Sphinx reporta como se fossem linhas do arquivo, enquanto a correção está nas linhas 80 e 104; o corte na importação não removeu esses avisos. |
| lca-69 | outro | Arquivo certo (optuna/study/_multi_objective.py) e o diff do isort no log mostra o trecho das linhas 1 a 13, que cobre as linhas 4 e 10 corrigidas, mas o modelo não informou linha nenhuma. |

