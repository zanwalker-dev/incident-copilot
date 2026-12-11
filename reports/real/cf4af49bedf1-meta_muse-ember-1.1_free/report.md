# Relatório de falhas reais

## Geral

| conjunto | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| todos | 95.0% (19/20; IC95% 76.4-99.1%) | 95.0% (19/20; IC95% 76.4-99.1%) | 65.0% (13/20; IC95% 43.3-81.9%) | 100.0% (20/20; IC95% 83.9-100.0%) | 0.0% (0/20; IC95% 0.0-16.1%) | 100.0% (19/19; IC95% 83.2-100.0%) |

## Por tipo de correção

| tipo | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| code | 100.0% (14/14; IC95% 78.5-100.0%) | 100.0% (14/14; IC95% 78.5-100.0%) | 57.1% (8/14; IC95% 32.6-78.6%) | 100.0% (14/14; IC95% 78.5-100.0%) | 0.0% (0/14; IC95% 0.0-21.5%) | 100.0% (13/13; IC95% 77.2-100.0%) |
| test_only | 83.3% (5/6; IC95% 43.6-97.0%) | 83.3% (5/6; IC95% 43.6-97.0%) | 83.3% (5/6; IC95% 43.6-97.0%) | 100.0% (6/6; IC95% 61.0-100.0%) | 0.0% (0/6; IC95% 0.0-39.0%) | 100.0% (6/6; IC95% 61.0-100.0%) |

## Por dificuldade

| dificuldade | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 100.0% (11/11; IC95% 74.1-100.0%) | 100.0% (11/11; IC95% 74.1-100.0%) | 81.8% (9/11; IC95% 52.3-94.9%) | 100.0% (11/11; IC95% 74.1-100.0%) | 0.0% (0/11; IC95% 0.0-25.9%) | 100.0% (10/10; IC95% 72.2-100.0%) |
| 1 | 100.0%* (2/2; IC95% 34.2-100.0%) | 100.0%* (2/2; IC95% 34.2-100.0%) | 100.0%* (2/2; IC95% 34.2-100.0%) | 100.0%* (2/2; IC95% 34.2-100.0%) | 0.0%* (0/2; IC95% 0.0-65.8%) | 100.0%* (2/2; IC95% 34.2-100.0%) |
| 2 | 80.0% (4/5; IC95% 37.6-96.4%) | 80.0% (4/5; IC95% 37.6-96.4%) | 20.0% (1/5; IC95% 3.6-62.4%) | 100.0% (5/5; IC95% 56.6-100.0%) | 0.0% (0/5; IC95% 0.0-43.4%) | 100.0% (5/5; IC95% 56.6-100.0%) |
| 3 | 100.0%* (2/2; IC95% 34.2-100.0%) | 100.0%* (2/2; IC95% 34.2-100.0%) | 50.0%* (1/2; IC95% 9.5-90.5%) | 100.0%* (2/2; IC95% 34.2-100.0%) | 0.0%* (0/2; IC95% 0.0-65.8%) | 100.0%* (2/2; IC95% 34.2-100.0%) |

## Lint e não lint

| grupo | arquivo no topo | algum arquivo | linha próxima | evidência válida | saída inválida | categoria |
| --- | --- | --- | --- | --- | --- | --- |
| lint | 100.0% (11/11; IC95% 74.1-100.0%) | 100.0% (11/11; IC95% 74.1-100.0%) | 90.9% (10/11; IC95% 62.3-98.4%) | 100.0% (11/11; IC95% 74.1-100.0%) | 0.0% (0/11; IC95% 0.0-25.9%) | 100.0% (11/11; IC95% 74.1-100.0%) |
| não lint | 88.9% (8/9; IC95% 56.5-98.0%) | 88.9% (8/9; IC95% 56.5-98.0%) | 33.3% (3/9; IC95% 12.1-64.6%) | 100.0% (9/9; IC95% 70.1-100.0%) | 0.0% (0/9; IC95% 0.0-29.9%) | 100.0% (8/8; IC95% 67.6-100.0%) |

\* n pequeno; sem conclusão (n < 5). "-" indica que nenhum caso se aplica.

## Comparação (arquivo no topo)

| conjunto | arquivo no topo |
| --- | --- |
| real | 95.0% (19/20; IC95% 76.4-99.1%) |

## Exclusões por métrica

- sem rótulo (categoria): 0
- fora da taxonomia (categoria): 1 (lca-126)
- sem linhas (linha próxima): 0

## Logs truncados na importação: 0


## Rastreabilidade

Rodada: de 2026-12-11T17:37:02.343123+00:00 a 2026-12-11T17:39:49.677907+00:00.

Respostas por provedor:

- desconhecido: 21

Respostas por modelo:

- meta/muse-ember-1.1:free: 21

