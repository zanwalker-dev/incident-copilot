# Relatório de avaliação

## Configuração

- Modelo: `meta/muse-ember-1.1:free`
- Hash da configuração: `c4ff8232f58b`
- Versão do prompt: `v3`
- Início: 2026-12-11T11:32:46.854102+00:00
- Última atualização: 2026-12-11T11:34:56.157096+00:00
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
- Latência medida em 19 de 20 casos
- Latência p50/p95: 5952 ms / 10235 ms

## Por falha

| id | status | categoria | arquivo no topo | algum arquivo | linha próxima | evidência | chamadas | tokens ent/saí | latência ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| f001-negative-coupon | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2041/1445 | n/d (replay) |
| f002-rounding-mode | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2338/1276 | 5952 |
| f003-weight-band-boundary | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2383/1321 | 5934 |
| f004-expired-coupon-accepted | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 4057/2122 | 8844 |
| f005-region-rate-table | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2532/1997 | 8845 |
| f006-renamed-module | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1509/2554 | 9206 |
| f007-removed-function-import | ok | ✗ | ✓ | ✓ | ✓ | ✓ | 1 | 1890/2015 | 7628 |
| f008-missing-third-party | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1812/2202 | 10163 |
| f009-nonexistent-version | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 4359/812 | 4181 |
| f010-conflicting-pins | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2298/1241 | 5018 |
| f011-unused-variable | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2015/836 | 4052 |
| f012-unsorted-imports | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2023/1476 | 6552 |
| f013-mutable-default-arg | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1959/1201 | 5082 |
| f014-wrong-return-type | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1425/1729 | 5509 |
| f015-signature-changed-caller | ok | ✓ | ✗ | ✓ | ✓ | ✓ | 1 | 1462/1896 | 4289 |
| f016-optional-not-checked | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1442/2196 | 5498 |
| f017-missing-env-var | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2808/2445 | 10883 |
| f018-invalid-env-value | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 2802/1058 | 4777 |
| f019-missing-parenthesis | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1821/2397 | 9164 |
| f020-bad-indentation | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1961/1578 | 7046 |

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
- Tokens de entrada: 44937
- Tokens de saída: 33797
- Custo estimado: US$ 0.6418

## Revisão manual

| id | causa raiz do modelo | causa raiz do gabarito |
| --- | --- | --- |
| f001-negative-coupon | The diff removed the negative-percent validation in apply_coupon, changing 'coupon.percent < 0 or coupon.percent > 100' to only 'coupon.percent > 100', so a negative percent no longer raises ValueError and test_negative_percent_rejected fails with DID NOT RAISE. | A validação em apply_coupon deixou de rejeitar percentuais negativos (a condição `coupon.percent < 0 or` foi removida). |
| f002-rounding-mode | calculate_shipping rounding was changed from ROUND_HALF_UP to ROUND_DOWN, so 13.505 quantizes to 13.50 instead of the expected 13.51, failing test_rounds_half_up. | calculate_shipping passou a arredondar com ROUND_DOWN em vez de ROUND_HALF_UP, truncando os centavos. |
| f003-weight-band-boundary | Changing the heavy threshold check from > to >= in calculate_shipping causes exactly 30kg to incorrectly apply the heavy surcharge, inflating the fee from 99.00 to 113.85 and failing test_exactly_30kg_has_no_surcharge. | A faixa de peso mudou de `weight_kg > HEAVY_THRESHOLD_KG` para `>=`, aplicando a sobretaxa a exatamente 30 kg. |
| f004-expired-coupon-accepted | Inverted coupon expiry check in src/freight/coupons.py: condition changed from expires_on < today to expires_on > today, so valid coupons expiring in the future are rejected as expired and expired coupons are accepted, causing ValueError failures and the 422 API response. | A comparação de validade em apply_coupon foi invertida (`expires_on > today`), rejeitando cupons válidos e aceitando os vencidos. |
| f005-region-rate-table | RATE_PER_KG for Region.NORTH was changed from 4.20 to 4.50 in src/freight/regions.py, raising the 10kg price from 60.00 to 63.00 and causing the literal-price test to fail. The new rate also makes the 31kg heavy-band calculation 181.125, exposing a rounding difference: calculate_shipping rounds half-up to 181.13 while the test quantize uses half-even to 181.12. | A tarifa por kg da região NORTH em regions.py mudou de 4.20 para 4.50, e os testes de shipping esperam o valor antigo. |
| f006-renamed-module | src/freight/coupons.py was renamed to src/freight/discounts.py and tests/test_coupons.py was updated to import from freight.discounts, but src/freight/api.py still imports freight.coupons at line 7, so mypy reports import-not-found. | O módulo src/freight/coupons.py foi renomeado para discounts.py sem atualizar o import em api.py, que ainda importa freight.coupons. |
| f007-removed-function-import | Diff renamed apply_coupon to apply_discount in src/freight/api.py import and call site, but freight.coupons has no apply_discount (only apply_coupon), causing mypy attr-defined error. | api.py passou a importar e chamar apply_discount, função que não existe em freight.coupons (o nome correto é apply_coupon). |
| f008-missing-third-party | New import of babel added at src/freight/shipping.py:3, but babel is not installed/available to mypy with no implementation or stub found, causing mypy import-not-found failure. Add the babel dependency or remove/replace the import. | shipping.py importa o pacote de terceiros babel, que não está no requirements.txt. |
| f009-nonexistent-version | requirements.txt was changed to pin fastapi==0.0.999, a version that does not exist, so pip install fails to find a matching distribution. | O requirements.txt fixa fastapi==0.0.999, versão que não existe. |
| f010-conflicting-pins | requirements.txt pins pydantic==1.10.13, but fastapi==0.167.0 requires pydantic>=2.9.0, causing pip ResolutionImpossible dependency conflict. | O requirements.txt fixa pydantic==1.10.13, incompatível com o fastapi==0.167.0, que exige pydantic>=2.9.0. |
| f011-unused-variable | Ruff F841: the diff adds an unused local variable `rate = RATE_PER_KG[region]` at src/freight/shipping.py:14, which is never used, causing `ruff check .` to fail. | calculate_shipping atribui a variável `rate` (linha 14) e nunca a usa (F841). |
| f012-unsorted-imports | Ruff I001 import sorting failure in src/freight/api.py: the freight.regions import was moved after freight.settings, breaking alphabetical order (regions should come before settings). | Em api.py o import de freight.settings ficou antes de freight.regions, fora da ordem alfabética (I001). |
| f013-mutable-default-arg | Ruff B006 triggered by new function list_codes using mutable list [] as default parameter in src/freight/coupons.py:26 | A nova função list_codes em coupons.py usa uma lista mutável como argumento padrão (`extra: list[str] = []`, B006). |
| f014-wrong-return-type | The diff changed calculate_shipping to return float(total.quantize(...)) while the function is annotated to return Decimal, causing the mypy incompatible return value type error at line 17. | calculate_shipping passou a retornar `float(...)` embora a assinatura declare Decimal. |
| f015-signature-changed-caller | The diff added a required customer_tier parameter to apply_coupon in src/freight/coupons.py, but the call site in src/freight/api.py:34 was not updated, so mypy reports a missing positional argument. | apply_coupon ganhou o parâmetro obrigatório `customer_tier: str` em coupons.py, mas o chamador em api.py não foi atualizado. |
| f016-optional-not-checked | The diff removed the None guard for coupon in src/freight/api.py, so coupon from find_coupon can be Coupon \| None when passed to apply_coupon which expects Coupon, causing the mypy arg-type error at line 32. | Em api.py foi removida a checagem `if coupon is None` após find_coupon, e o resultado `Coupon \| None` é passado a apply_coupon. |
| f017-missing-env-var | The CI workflow diff removed the FRETE_CURRENCY: BRL environment variable, so currency() in src/freight/settings.py raises RuntimeError because FRETE_CURRENCY is unset/invalid during tests. | O bloco `env` com FRETE_CURRENCY: BRL foi removido do job de CI, e a aplicação exige a variável. |
| f018-invalid-env-value | CI workflow changed FRETE_CURRENCY from BRL to BRLX, which is not an allowed currency (BRL or USD), causing currency() in src/freight/settings.py to raise RuntimeError and fail 3 tests. | O workflow define FRETE_CURRENCY: BRLX, um valor de moeda inválido. |
| f019-missing-parenthesis | Missing closing parenthesis in src/freight/regions.py line 18: Decimal("3.01", is not closed, causing ruff invalid-syntax Expected `)` found `}` at line 19. | Em regions.py a linha de MIDWEST abre `Decimal("3.01",` sem fechar o parêntese. |
| f020-bad-indentation | Line 32 in src/freight/coupons.py was re-indented with extra leading spaces in the diff, so it no longer aligns with the surrounding function body. This causes Python/ruff invalid-syntax errors: unindent does not match any outer indentation level and expected dedent at end of file. | Em coupons.py a linha `discounted = ...` de apply_coupon foi indentada com 6 espaços, quebrando a indentação do bloco. |
