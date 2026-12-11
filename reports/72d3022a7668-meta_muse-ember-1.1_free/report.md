# Relatório de avaliação

## Configuração

- Modelo: `meta/muse-ember-1.1:free`
- Hash da configuração: `72d3022a7668`
- Versão do prompt: `v5`
- Início: 2026-12-11T18:12:56.386524+00:00
- Última atualização: 2026-12-11T18:15:15.467639+00:00
- Motivo da parada: nenhum

## Resumo

**Veredito: go**

Limiares: categoria >= 70.0% e arquivo no topo >= 60.0%.

- Casos concluídos: 20/20
- Acerto de categoria: 95.0%
- Arquivo no topo: 65.0%
- Algum arquivo: 65.0%
- Linha próxima: 55.0%
- Evidência válida: 100.0%
- Latência medida em 20 de 20 casos
- Latência p50/p95: 6591 ms / 9312 ms

## Por falha

| id | status | categoria | arquivo no topo | algum arquivo | linha próxima | evidência | chamadas | tokens ent/saí | latência ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| f001-negative-coupon | ok | ✓ | ✗ | ✗ | ✗ | ✓ | 1 | 1862/1847 | 7503 |
| f002-rounding-mode | ok | ✓ | ✗ | ✗ | ✗ | ✓ | 1 | 1804/1858 | 6336 |
| f003-weight-band-boundary | ok | ✓ | ✗ | ✗ | ✗ | ✓ | 1 | 2203/1867 | 21519 |
| f004-expired-coupon-accepted | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 3541/1909 | 8575 |
| f005-region-rate-table | ok | ✓ | ✗ | ✗ | ✗ | ✓ | 1 | 2072/1959 | 6847 |
| f006-renamed-module | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1624/1823 | 7730 |
| f007-removed-function-import | ok | ✗ | ✓ | ✓ | ✓ | ✓ | 1 | 1275/1145 | 3792 |
| f008-missing-third-party | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1609/1866 | 7875 |
| f009-nonexistent-version | ok | ✓ | ✓ | ✓ | ✗ | ✓ | 1 | 4264/657 | 3992 |
| f010-conflicting-pins | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1879/1235 | 3878 |
| f011-unused-variable | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1820/1233 | 4848 |
| f012-unsorted-imports | ok | ✓ | ✓ | ✓ | ✗ | ✓ | 1 | 1866/1906 | 7496 |
| f013-mutable-default-arg | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1767/772 | 3858 |
| f014-wrong-return-type | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1577/1284 | 4907 |
| f015-signature-changed-caller | ok | ✓ | ✗ | ✗ | ✗ | ✓ | 1 | 1578/1308 | 4609 |
| f016-optional-not-checked | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1275/1101 | 4687 |
| f017-missing-env-var | ok | ✓ | ✗ | ✗ | ✗ | ✓ | 1 | 2683/1901 | 8669 |
| f018-invalid-env-value | ok | ✓ | ✗ | ✗ | ✗ | ✓ | 1 | 2364/1240 | 4678 |
| f019-missing-parenthesis | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1652/2012 | 7486 |
| f020-bad-indentation | ok | ✓ | ✓ | ✓ | ✓ | ✓ | 1 | 1778/2146 | 8219 |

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
- Tokens de entrada: 40493
- Tokens de saída: 31069
- Custo estimado: US$ 0.5875

## Revisão manual

| id | causa raiz do modelo | causa raiz do gabarito |
| --- | --- | --- |
| f001-negative-coupon | test_negative_percent_rejected expects ValueError for a negative percent coupon, but the code under test did not raise ValueError, indicating missing validation for negative percent values. | A validação em apply_coupon deixou de rejeitar percentuais negativos (a condição `coupon.percent < 0 or` foi removida). |
| f002-rounding-mode | calculate_shipping uses half-even rounding instead of ROUND_HALF_UP: 12.00 + 3.01 * 0.5 = 13.505 rounds to 13.50 instead of expected 13.51, causing test_rounds_half_up to fail. | calculate_shipping passou a arredondar com ROUND_DOWN em vez de ROUND_HALF_UP, truncando os centavos. |
| f003-weight-band-boundary | calculate_shipping applies a surcharge at exactly 30 kg: it returns Decimal('113.85') instead of the expected Decimal('99.00') (113.85 = 99.00 * 1.15), indicating an inclusive boundary check instead of only surcharging above 30 kg. | A faixa de peso mudou de `weight_kg > HEAVY_THRESHOLD_KG` para `>=`, aplicando a sobretaxa a exatamente 30 kg. |
| f004-expired-coupon-accepted | Inverted coupon expiry check in apply_coupon: 'if coupon.expires_on > today: raise ValueError("coupon expired")' rejects valid coupons expiring in the future (2026-12-31 vs today 2026-01-15) and allows expired coupons, causing ValueError failures and 422 for valid coupon quotes. | A comparação de validade em apply_coupon foi invertida (`expires_on > today`), rejeitando cupons válidos e aceitando os vencidos. |
| f005-region-rate-table | calculate_shipping for Region.NORTH returns values above test expectations: 63.00 instead of 60.00 for 10kg and 181.13 instead of 181.12 for the 31kg heavy-band case, indicating the NORTH base fee/rate and/or rounding in the shipping calculation diverges from the expected pricing. | A tarifa por kg da região NORTH em regions.py mudou de 4.20 para 4.50, e os testes de shipping esperam o valor antigo. |
| f006-renamed-module | mypy cannot find the module freight.coupons imported in src/freight/api.py:7, reporting import-not-found because the implementation or stub is missing. | O módulo src/freight/coupons.py foi renomeado para discounts.py sem atualizar o import em api.py, que ainda importa freight.coupons. |
| f007-removed-function-import | mypy reports src/freight/api.py:7 references freight.coupons.apply_discount, which does not exist; mypy suggests apply_coupon may be the intended attribute. | api.py passou a importar e chamar apply_discount, função que não existe em freight.coupons (o nome correto é apply_coupon). |
| f008-missing-third-party | mypy fails with import-not-found because it cannot find the implementation or library stub for module 'babel' imported at src/freight/shipping.py:3; the babel package/stub is missing in the CI environment. | shipping.py importa o pacote de terceiros babel, que não está no requirements.txt. |
| f009-nonexistent-version | requirements.txt pins fastapi==0.0.999, a version that does not exist on PyPI, so pip install fails with no matching distribution. | O requirements.txt fixa fastapi==0.0.999, versão que não existe. |
| f010-conflicting-pins | requirements.txt pins pydantic==1.10.13, but fastapi==0.167.0 requires pydantic>=2.9.0, causing pip dependency resolution to fail. | O requirements.txt fixa pydantic==1.10.13, incompatível com o fastapi==0.167.0, que exige pydantic>=2.9.0. |
| f011-unused-variable | Ruff check failed with F841: local variable `rate` is assigned but never used in src/freight/shipping.py at line 14. | calculate_shipping atribui a variável `rate` (linha 14) e nunca a usa (F841). |
| f012-unsorted-imports | Ruff I001 import sorting failure in src/freight/api.py: the freight.regions import is placed after freight.settings instead of alphabetically before it, so ruff check exits with code 1. | Em api.py o import de freight.settings ficou antes de freight.regions, fora da ordem alfabética (I001). |
| f013-mutable-default-arg | Ruff B006 flags mutable list default [] for parameter extra in list_codes in src/freight/coupons.py, causing ruff check to exit 1. | A nova função list_codes em coupons.py usa uma lista mutável como argumento padrão (`extra: list[str] = []`, B006). |
| f014-wrong-return-type | mypy reports an incompatible return value type in src/freight/shipping.py:17: the function returns float but Decimal is expected. | calculate_shipping passou a retornar `float(...)` embora a assinatura declare Decimal. |
| f015-signature-changed-caller | mypy reports a missing positional argument "customer_tier" in the call to "apply_coupon" at src/freight/api.py:34, causing the type check to fail. | apply_coupon ganhou o parâmetro obrigatório `customer_tier: str` em coupons.py, mas o chamador em api.py não foi atualizado. |
| f016-optional-not-checked | mypy reports Argument 2 to apply_coupon has incompatible type Coupon \| None but expected Coupon at src/freight/api.py:32 | Em api.py foi removida a checagem `if coupon is None` após find_coupon, e o resultado `Coupon \| None` é passado a apply_coupon. |
| f017-missing-env-var | FRETE_CURRENCY environment variable is not set to BRL or USD in the CI environment, so currency() in src/freight/settings.py raises RuntimeError and fails the quote and currency tests. | O bloco `env` com FRETE_CURRENCY: BRL foi removido do job de CI, e a aplicação exige a variável. |
| f018-invalid-env-value | FRETE_CURRENCY environment variable is not set to BRL or USD in CI, so currency() in src/freight/settings.py raises RuntimeError, failing quote endpoint and currency tests. | O workflow define FRETE_CURRENCY: BRLX, um valor de moeda inválido. |
| f019-missing-parenthesis | Missing closing parenthesis after Decimal("3.01" on line 18 in src/freight/regions.py, so the parser expects ')' but finds '}' on line 19. | Em regions.py a linha de MIDWEST abre `Decimal("3.01",` sem fechar o parêntese. |
| f020-bad-indentation | Indentation error in src/freight/coupons.py at line 32: the 'discounted = ...' line is indented inconsistently, causing an unindent mismatch and invalid-syntax errors in ruff. | Em coupons.py a linha `discounted = ...` de apply_coupon foi indentada com 6 espaços, quebrando a indentação do bloco. |
