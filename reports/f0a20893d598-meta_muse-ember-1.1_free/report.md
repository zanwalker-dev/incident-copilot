# Relatório de avaliação

## Configuração

- Modelo: `meta/muse-ember-1.1:free`
- Hash da configuração: `f0a20893d598`
- Versão do prompt: `v4`
- Início: 2026-12-11T14:52:19.952456+00:00
- Última atualização: 2026-12-11T14:54:45.131402+00:00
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
- Latência p50/p95: 6524 ms / 10443 ms

## Por falha

| id | status | categoria | arquivo no topo | algum arquivo | linha próxima | evidência | chamadas | tokens ent/saí | latência ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| f001-negative-coupon | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2059/1348 | 6647 |
| f002-rounding-mode | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2356/1299 | 6049 |
| f003-weight-band-boundary | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2401/1230 | 6402 |
| f004-expired-coupon-accepted | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 3767/2410 | 6871 |
| f005-region-rate-table | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2242/1781 | 5325 |
| f006-renamed-module | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1830/1430 | 6216 |
| f007-removed-function-import | ok | ✗ | ✓ | ✓ | ✓ | ✓ | 1 | 1903/1228 | 5889 |
| f008-missing-third-party | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 2 | 3385/5948 | 20836 |
| f009-nonexistent-version | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 4064/1124 | 6903 |
| f010-conflicting-pins | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2311/797 | 3900 |
| f011-unused-variable | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2028/845 | 3726 |
| f012-unsorted-imports | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1728/1963 | 4850 |
| f013-mutable-default-arg | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1664/1122 | 4310 |
| f014-wrong-return-type | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1438/1531 | 6045 |
| f015-signature-changed-caller | ok | ✓ | ✗ | ✓ | ✓ | ✓ | 1 | 1783/1916 | 9641 |
| f016-optional-not-checked | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1763/2755 | 9646 |
| f017-missing-env-var | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2825/1488 | 6794 |
| f018-invalid-env-value | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2819/1243 | 6971 |
| f019-missing-parenthesis | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1834/2158 | 7678 |
| f020-bad-indentation | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1974/1410 | 9896 |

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

- Chamadas: 21
- Tokens de entrada: 46174
- Tokens de saída: 35026
- Custo estimado: US$ 0.6639

## Revisão manual

| id | causa raiz do modelo | causa raiz do gabarito |
| --- | --- | --- |
| f001-negative-coupon | The diff removed the negative-percent validation in apply_coupon in src/freight/coupons.py, changing 'coupon.percent < 0 or coupon.percent > 100' to only 'coupon.percent > 100'. Negative percents therefore no longer raise ValueError, causing test_negative_percent_rejected to fail with DID NOT RAISE. | A validação em apply_coupon deixou de rejeitar percentuais negativos (a condição `coupon.percent < 0 or` foi removida). |
| f002-rounding-mode | src/freight/shipping.py changed rounding from ROUND_HALF_UP to ROUND_DOWN, so calculate_shipping quantizes 13.505 to 13.50 instead of 13.51, failing test_rounds_half_up. | calculate_shipping passou a arredondar com ROUND_DOWN em vez de ROUND_HALF_UP, truncando os centavos. |
| f003-weight-band-boundary | Changing the heavy surcharge condition from > to >= HEAVY_THRESHOLD_KG in calculate_shipping now applies the surcharge at exactly 30kg, so test_exactly_30kg_has_no_surcharge returns 113.85 instead of the expected 99.00. | A faixa de peso mudou de `weight_kg > HEAVY_THRESHOLD_KG` para `>=`, aplicando a sobretaxa a exatamente 30 kg. |
| f004-expired-coupon-accepted | Expiry check in src/freight/coupons.py was inverted from expires_on < today to expires_on > today, so valid future-expiry coupons raise ValueError coupon expired and expired coupons pass, causing coupon and API quote tests to fail. | A comparação de validade em apply_coupon foi invertida (`expires_on > today`), rejeitando cupons válidos e aceitando os vencidos. |
| f005-region-rate-table | RATE_PER_KG for Region.NORTH was increased from 4.20 to 4.50 in src/freight/regions.py, raising the 10kg NORTH price from 60.00 to 63.00 (10 * 0.30 difference) and changing the 31kg heavy-band calculation to 181.125, which rounds to 181.13 in calculate_shipping versus 181.12 expected via quantize. | A tarifa por kg da região NORTH em regions.py mudou de 4.20 para 4.50, e os testes de shipping esperam o valor antigo. |
| f006-renamed-module | src/freight/coupons.py was renamed to src/freight/discounts.py and tests were updated to import from freight.discounts, but src/freight/api.py:7 still imports freight.coupons, which no longer exists, causing mypy import-not-found. | O módulo src/freight/coupons.py foi renomeado para discounts.py sem atualizar o import em api.py, que ainda importa freight.coupons. |
| f007-removed-function-import | The diff changed the import and call in src/freight/api.py from apply_coupon to apply_discount, but freight.coupons has no attribute apply_discount (mypy suggests apply_coupon), causing an attr-defined error. | api.py passou a importar e chamar apply_discount, função que não existe em freight.coupons (o nome correto é apply_coupon). |
| f008-missing-third-party | The diff adds 'import babel' in src/freight/shipping.py, but babel is not available to mypy in CI, causing an import-not-found error at line 3. The babel dependency/stub needs to be declared or the import removed. | shipping.py importa o pacote de terceiros babel, que não está no requirements.txt. |
| f009-nonexistent-version | requirements.txt was changed to pin fastapi==0.0.999, a version that does not exist on PyPI, so pip install fails with no matching distribution. | O requirements.txt fixa fastapi==0.0.999, versão que não existe. |
| f010-conflicting-pins | requirements.txt pins pydantic==1.10.13, but fastapi==0.167.0 requires pydantic>=2.9.0, causing pip ResolutionImpossible. | O requirements.txt fixa pydantic==1.10.13, incompatível com o fastapi==0.167.0, que exige pydantic>=2.9.0. |
| f011-unused-variable | Ruff F841: the newly added local variable `rate` in calculate_shipping is assigned but never used, causing `ruff check .` to fail. | calculate_shipping atribui a variável `rate` (linha 14) e nunca a usa (F841). |
| f012-unsorted-imports | Ruff I001: the diff moves 'from freight.regions import Region' after 'from freight.settings import currency', making the import block unsorted (regions should precede settings alphabetically), causing ruff check to fail. | Em api.py o import de freight.settings ficou antes de freight.regions, fora da ordem alfabética (I001). |
| f013-mutable-default-arg | Ruff B006 lint error: new list_codes function uses mutable list [] as parameter default in src/freight/coupons.py:26 | A nova função list_codes em coupons.py usa uma lista mutável como argumento padrão (`extra: list[str] = []`, B006). |
| f014-wrong-return-type | The diff changed calculate_shipping to return float(total.quantize(...)) while the function is annotated to return Decimal, causing mypy to report an incompatible return value type. | calculate_shipping passou a retornar `float(...)` embora a assinatura declare Decimal. |
| f015-signature-changed-caller | apply_coupon signature in src/freight/coupons.py was changed to require a new customer_tier argument, but the caller at src/freight/api.py:34 was not updated, causing mypy to report a missing positional argument. | apply_coupon ganhou o parâmetro obrigatório `customer_tier: str` em coupons.py, mas o chamador em api.py não foi atualizado. |
| f016-optional-not-checked | The diff removed the None guard for coupon in src/freight/api.py, so find_coupon's Coupon \| None result flows to apply_coupon at line 32, which expects Coupon, causing the mypy arg-type error. | Em api.py foi removida a checagem `if coupon is None` após find_coupon, e o resultado `Coupon \| None` é passado a apply_coupon. |
| f017-missing-env-var | The CI workflow diff removed the FRETE_CURRENCY=BRL environment variable, so currency() in src/freight/settings.py raises RuntimeError because FRETE_CURRENCY is unset/invalid in CI. | O bloco `env` com FRETE_CURRENCY: BRL foi removido do job de CI, e a aplicação exige a variável. |
| f018-invalid-env-value | CI workflow changed FRETE_CURRENCY from BRL to invalid BRLX, so currency() validation fails because BRLX is not in ALLOWED_CURRENCIES (BRL or USD), raising RuntimeError in settings.py. | O workflow define FRETE_CURRENCY: BRLX, um valor de moeda inválido. |
| f019-missing-parenthesis | Missing closing parenthesis and comma after Decimal("3.01" on line 18 in src/freight/regions.py, so the parser encounters } on line 19 while expecting ). | Em regions.py a linha de MIDWEST abre `Decimal("3.01",` sem fechar o parêntese. |
| f020-bad-indentation | Line 32 in src/freight/coupons.py was indented with extra leading spaces in the diff, causing an unindent mismatch that ruff reports as invalid-syntax. | Em coupons.py a linha `discounted = ...` de apply_coupon foi indentada com 6 espaços, quebrando a indentação do bloco. |
