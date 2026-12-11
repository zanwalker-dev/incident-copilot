# Relatório de avaliação

## Configuração

- Modelo: `meta/muse-ember-1.1:free`
- Hash da configuração: `82712df39bb2`
- Versão do prompt: `v5`
- Início: 2026-12-11T18:05:05.225272+00:00
- Última atualização: 2026-12-11T18:09:55.299996+00:00
- Motivo da parada: nenhum

## Resumo

**Veredito: go**

Limiares: categoria >= 70.0% e arquivo no topo >= 60.0%.

- Casos concluídos: 20/20
- Acerto de categoria: 95.0%
- Arquivo no topo: 95.0%
- Algum arquivo: 100.0%
- Linha próxima: 100.0%
- Evidência válida: 100.0%
- Latência medida em 20 de 20 casos
- Latência p50/p95: 6759 ms / 13515 ms

## Por falha

| id | status | categoria | arquivo no topo | algum arquivo | linha próxima | evidência | chamadas | tokens ent/saí | latência ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| f001-negative-coupon | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2090/1881 | 8600 |
| f002-rounding-mode | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2387/1505 | 6136 |
| f003-weight-band-boundary | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2432/1405 | 6477 |
| f004-expired-coupon-accepted | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 4106/2015 | 10325 |
| f005-region-rate-table | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2581/1175 | 6216 |
| f006-renamed-module | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1553/3139 | 8324 |
| f007-removed-function-import | ok | ✗ | ✓ | ✓ | ✓ | ✓ | 1 | 1626/2204 | 10747 |
| f008-missing-third-party | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1856/3568 | 18028 |
| f009-nonexistent-version | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 4403/815 | 5230 |
| f010-conflicting-pins | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2342/1306 | 6434 |
| f011-unused-variable | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1751/1164 | 3460 |
| f012-unsorted-imports | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2067/2556 | 13277 |
| f013-mutable-default-arg | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1695/1533 | 6615 |
| f014-wrong-return-type | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1469/1618 | 5826 |
| f015-signature-changed-caller | ok | ✓ | ✗ | ✓ | ✓ | ✓ | 1 | 1506/2416 | 6565 |
| f016-optional-not-checked | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1486/2331 | 6902 |
| f017-missing-env-var | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2856/1648 | 10244 |
| f018-invalid-env-value | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2850/1218 | 5598 |
| f019-missing-parenthesis | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1865/1978 | 10675 |
| f020-bad-indentation | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2005/1376 | 10406 |

## Por categoria

| categoria | acerto |
| --- | --- |
| test_assertion | 100.0% |
| import_error | 66.7% |
| dependency | 100.0% |
| lint | 100.0% |
| type_error | 100.0% |
| config | 100.0% |
| syntax_error | 100.0% |

## Custo estimado

Modelo de referência: `anthropic/claude-sonnet-4.5` (US$ 3.0/M entrada, US$ 15.0/M saída).

- Chamadas: 20
- Tokens de entrada: 44926
- Tokens de saída: 36851
- Custo estimado: US$ 0.6875

## Revisão manual

| id | causa raiz do modelo | causa raiz do gabarito |
| --- | --- | --- |
| f001-negative-coupon | The diff removed the coupon.percent < 0 check in apply_coupon, leaving only coupon.percent > 100, so a negative percent no longer raises ValueError as test_negative_percent_rejected expects. | A validação em apply_coupon deixou de rejeitar percentuais negativos (a condição `coupon.percent < 0 or` foi removida). |
| f002-rounding-mode | src/freight/shipping.py changed rounding from ROUND_HALF_UP to ROUND_DOWN, so calculate_shipping quantizes 13.505 to 13.50 instead of 13.51, failing test_rounds_half_up. | calculate_shipping passou a arredondar com ROUND_DOWN em vez de ROUND_HALF_UP, truncando os centavos. |
| f003-weight-band-boundary | Changing the heavy surcharge condition from > to >= HEAVY_THRESHOLD_KG in calculate_shipping applies the surcharge at exactly 30kg, so test_exactly_30kg_has_no_surcharge gets 113.85 instead of the expected 99.00. | A faixa de peso mudou de `weight_kg > HEAVY_THRESHOLD_KG` para `>=`, aplicando a sobretaxa a exatamente 30 kg. |
| f004-expired-coupon-accepted | Inverted coupon expiry check in apply_coupon: the diff changes `coupon.expires_on < today` to `coupon.expires_on > today`, so valid coupons expiring in the future incorrectly raise ValueError: coupon expired while actually expired coupons pass. This causes the coupon unit tests and the valid-coupon API quote test (422) to fail. | A comparação de validade em apply_coupon foi invertida (`expires_on > today`), rejeitando cupons válidos e aceitando os vencidos. |
| f005-region-rate-table | RATE_PER_KG for Region.NORTH was increased from Decimal("4.20") to Decimal("4.50") in src/freight/regions.py, raising calculated shipping (e.g. 10kg north from 60.00 to 63.00 and the 31kg heavy-band case from 181.12 to 181.13) so existing test expectations fail. | A tarifa por kg da região NORTH em regions.py mudou de 4.20 para 4.50, e os testes de shipping esperam o valor antigo. |
| f006-renamed-module | src/freight/coupons.py was renamed to src/freight/discounts.py and tests were updated to import from freight.discounts, but src/freight/api.py:7 still imports freight.coupons, which no longer exists, causing mypy's import-not-found error. | O módulo src/freight/coupons.py foi renomeado para discounts.py sem atualizar o import em api.py, que ainda importa freight.coupons. |
| f007-removed-function-import | The diff renamed apply_coupon to apply_discount in src/freight/api.py, but freight.coupons has no apply_discount attribute (mypy suggests apply_coupon), causing an attr-defined error at line 7. | api.py passou a importar e chamar apply_discount, função que não existe em freight.coupons (o nome correto é apply_coupon). |
| f008-missing-third-party | The diff adds a new import and use of babel in src/freight/shipping.py, but babel is not installed/declared and no stub is available, so mypy fails with import-not-found at line 3. | shipping.py importa o pacote de terceiros babel, que não está no requirements.txt. |
| f009-nonexistent-version | requirements.txt was changed to pin fastapi==0.0.999, a version that does not exist on PyPI, so pip install -r requirements.txt fails with no matching distribution. | O requirements.txt fixa fastapi==0.0.999, versão que não existe. |
| f010-conflicting-pins | requirements.txt pins pydantic==1.10.13 (downgraded from 2.14.4) while fastapi==0.167.0 requires pydantic>=2.9.0, causing pip ResolutionImpossible. | O requirements.txt fixa pydantic==1.10.13, incompatível com o fastapi==0.167.0, que exige pydantic>=2.9.0. |
| f011-unused-variable | Ruff F841: the newly added local variable `rate` in calculate_shipping is assigned but never used, causing ruff check to fail. | calculate_shipping atribui a variável `rate` (linha 14) e nunca a usa (F841). |
| f012-unsorted-imports | Ruff I001 import block unsorted in src/freight/api.py: freight.regions import was moved after freight.settings instead of before it, breaking alphabetical import order. | Em api.py o import de freight.settings ficou antes de freight.regions, fora da ordem alfabética (I001). |
| f013-mutable-default-arg | Ruff check fails with B006 because the newly added list_codes function in src/freight/coupons.py uses a mutable list [] as a parameter default, which Ruff prohibits. | A nova função list_codes em coupons.py usa uma lista mutável como argumento padrão (`extra: list[str] = []`, B006). |
| f014-wrong-return-type | The diff changed calculate_shipping to return float(total.quantize(...)) while the function is annotated to return Decimal, causing mypy to report an incompatible return value type at line 17. | calculate_shipping passou a retornar `float(...)` embora a assinatura declare Decimal. |
| f015-signature-changed-caller | apply_coupon in src/freight/coupons.py gained a required customer_tier parameter, but the call site in src/freight/api.py:34 was not updated, so mypy reports a missing positional argument. | apply_coupon ganhou o parâmetro obrigatório `customer_tier: str` em coupons.py, mas o chamador em api.py não foi atualizado. |
| f016-optional-not-checked | The diff removed the coupon is None guard that raised HTTPException, so coupon from find_coupon remains Coupon \| None when passed to apply_coupon at line 32, which expects Coupon, causing the mypy arg-type error. | Em api.py foi removida a checagem `if coupon is None` após find_coupon, e o resultado `Coupon \| None` é passado a apply_coupon. |
| f017-missing-env-var | The CI workflow diff removed the FRETE_CURRENCY=BRL environment variable, so currency() in src/freight/settings.py raises RuntimeError because FRETE_CURRENCY is unset, causing the quote and currency tests to fail. | O bloco `env` com FRETE_CURRENCY: BRL foi removido do job de CI, e a aplicação exige a variável. |
| f018-invalid-env-value | CI workflow changed FRETE_CURRENCY from BRL to BRLX, which is not an allowed currency (BRL or USD), causing currency() in src/freight/settings.py to raise RuntimeError and fail 3 tests. | O workflow define FRETE_CURRENCY: BRLX, um valor de moeda inválido. |
| f019-missing-parenthesis | Missing closing parenthesis after Decimal("3.01" on line 18 in src/freight/regions.py, so the parser encounters } on line 19 while still inside the Decimal call, causing ruff invalid-syntax failure. | Em regions.py a linha de MIDWEST abre `Decimal("3.01",` sem fechar o parêntese. |
| f020-bad-indentation | Line 32 in src/freight/coupons.py was indented with extra spaces in the diff, causing an unindent mismatch and invalid syntax detected by ruff. | Em coupons.py a linha `discounted = ...` de apply_coupon foi indentada com 6 espaços, quebrando a indentação do bloco. |
