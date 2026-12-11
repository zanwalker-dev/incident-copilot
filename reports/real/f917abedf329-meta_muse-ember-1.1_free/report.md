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

