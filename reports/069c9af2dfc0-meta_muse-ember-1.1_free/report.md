# Relatório de avaliação

## Configuração

- Modelo: `meta/muse-ember-1.1:free`
- Hash da configuração: `069c9af2dfc0`
- Versão do prompt: `v5`
- Início: 2026-12-11T18:15:17.087204+00:00
- Última atualização: 2026-12-11T18:15:24.633081+00:00
- Motivo da parada: nenhum

## Resumo

**Veredito: go**

Limiares: categoria >= 70.0% e arquivo no topo >= 60.0%.

- Casos concluídos: 1/1
- Acerto de categoria: 100.0%
- Arquivo no topo: 100.0%
- Algum arquivo: 100.0%
- Linha próxima: 100.0%
- Evidência válida: 100.0%
- Latência medida em 1 de 1 casos
- Latência p50/p95: 7525 ms / 7525 ms

## Por falha

| id | status | categoria | arquivo no topo | algum arquivo | linha próxima | evidência | chamadas | tokens ent/saí | latência ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| f021-coupon-code-normalization | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2140/1424 | 7525 |

## Por categoria

| categoria | acerto |
| --- | --- |
| test_assertion | 100.0% |

## Custo estimado

Modelo de referência: `anthropic/claude-sonnet-4.5` (US$ 3.0/M entrada, US$ 15.0/M saída).

- Chamadas: 1
- Tokens de entrada: 2140
- Tokens de saída: 1424
- Custo estimado: US$ 0.0278

## Revisão manual

| id | causa raiz do modelo | causa raiz do gabarito |
| --- | --- | --- |
| f021-coupon-code-normalization | The diff lowercases coupon_code via strip().lower() before find_coupon(), so the valid uppercase code PROMO10 sent by the test becomes promo10, the lookup returns None, and the API raises 404 coupon not found instead of returning 200. | A API passou a normalizar o código do cupom com `.strip().lower()`, mas as chaves de COUPONS são maiúsculas; PROMO10 vira promo10, não é encontrado e a API devolve 404. |
