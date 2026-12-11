# Relatório de avaliação

## Configuração

- Modelo: `meta/muse-ember-1.1:free`
- Hash da configuração: `a41ccce75128`
- Versão do prompt: `v3`
- Início: 2026-12-11T13:49:47.352663+00:00
- Última atualização: 2026-12-11T13:49:47.365237+00:00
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
- Latência medida em 0 de 1 casos
- Latência p50/p95: n/d

## Por falha

| id | status | categoria | arquivo no topo | algum arquivo | linha próxima | evidência | chamadas | tokens ent/saí | latência ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| f021-coupon-code-normalization | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1783/2755 | n/d (replay) |

## Por categoria

| categoria | acerto |
| --- | --- |
| test_assertion | 100.0% |

## Custo estimado

Modelo de referência: `anthropic/claude-sonnet-4.5` (US$ 3.0/M entrada, US$ 15.0/M saída).

- Chamadas: 1
- Tokens de entrada: 1783
- Tokens de saída: 2755
- Custo estimado: US$ 0.0467

## Revisão manual

| id | causa raiz do modelo | causa raiz do gabarito |
| --- | --- | --- |
| f021-coupon-code-normalization | The diff lowercases the coupon code before lookup, so the test's uppercase PROMO10 becomes promo10, find_coupon returns None, the API raises 404 coupon not found, and the test assertion expecting 200 fails. | A API passou a normalizar o código do cupom com `.strip().lower()`, mas as chaves de COUPONS são maiúsculas; PROMO10 vira promo10, não é encontrado e a API devolve 404. |
