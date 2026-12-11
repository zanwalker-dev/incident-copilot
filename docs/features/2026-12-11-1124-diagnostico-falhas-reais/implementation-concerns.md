# Implementation concerns: diagnostico-falhas-reais

Registro de riscos, dúvidas e desvios. Cada item tem status `aberto`, `resolvido` ou `aceito` (risco conhecido, sem ação).

## Execução (2026-12-11 11:42)

### C01 — Licença do dataset CI builds repair
- **Tipo:** risco
- **Descrição:** o card da revisão fixa (`JetBrains-Research/lca-ci-builds-repair`, revisão `ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc`) não declara licença própria: o campo de licença dos metadados está vazio. O texto do card diz: "All the data is collected from repositories published under permissive licenses (MIT, Apache-2.0, BSD-3-Clause, and BSD-2-Clause). The datapoints can be removed upon request."
- **Impacto:** sem licença explícita, o uso do dataset conflitaria com a nova regra de dados do CLAUDE.md (dados públicos com licença permissiva, com fonte citada e pedidos de remoção atendidos).
- **Decisão:** uso permitido pela nova regra, com atribuição à fonte (link do dataset e da revisão fixa, no README) e atendimento de pedidos de remoção pelo contato `lca@jetbrains.com`, conforme o card.
- **Status:** resolvido (2026-12-11 — decisão registrada no README, seção "Avaliação em falhas reais")

### C02 — Números do sintético com o prompt v4
- **Tipo:** registro
- **Descrição:** em 2026-12-11, os 20 casos sintéticos e o holdout f021 foram regravados com o prompt v4. A v4 neutraliza delimitadores forjados e passa a aceitar citações de várias linhas. A regravação gastou 21 chamadas.
- **Resultado:** os mesmos números da v3.
  - Categoria: 95%.
  - Arquivo no topo: 95%.
  - Algum arquivo, linha próxima e evidência válida: 100%.
  - Latência p50/p95: 6.524/10.443 ms, medida nos 20 casos.
  - O holdout f021 continua com acerto total.
- Relatórios: `reports/f0a20893d598-meta_muse-ember-1.1_free/` e `reports/5706d35b88bc-meta_muse-ember-1.1_free/`. O relatório v3 continua como histórico.
- **Status:** registrado

### C03 — Rótulos dos casos reais
- **Tipo:** registro
- **Descrição:** em 2026-12-11, todos os 68 casos foram rotulados, sem amostra. O rótulo foi lido do log montado, com o diff da correção como apoio nos casos ambíguos. O André aprovou o gabarito, os rótulos e a divisão antes de qualquer chamada ao modelo.
- **Rótulos:**
  - lint: 43;
  - test_assertion: 11;
  - type_error: 4;
  - import_error: 4;
  - dependency: 3;
  - fora da taxonomia: 3 (lca-68, lca-108 e lca-126);
  - casos com categorias aceitas além da principal: 10.
- **Divisão:** 20 casos em dev e 48 em teste. O único repositório com casos dos dois lados é o `encode/starlette`.
- **Tabela:** `rotulos-revisao.md`.
- **Status:** registrado
