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

### C04 — Fase dev: ponto de partida e iteração 1 (prompt v5)
- **Tipo:** registro
- **Ponto de partida (v4, 20 casos dev, só log):**
  - arquivo no topo: 95% (19/20);
  - linha próxima: 65% (13/20);
  - categoria: 100% (19/19);
  - evidência válida: 100%;
  - saída inválida: 0%.
  - Relatório: `reports/real/73afa92d46e1-…/`.
  - A primeira rodada parou duas vezes por HTTP 429 do provedor e foi retomada.
- **Erros de linha (só dev):**
  - 4 dos 7 são casos em que a correção fica longe do ponto que o log aponta (lca-86, lca-98, lca-145, lca-143). Um ajuste de prompt não resolve isso sem olhar o caso.
  - Em lca-22 o log mostra `arquivo:linha`, mas o modelo deixou a linha vazia. O prompt mandava tirar a linha só do marcador `L<n>` do diff, que não existe na condição só log.
- **Mudança (v5):** o prompt passa a pedir a linha a partir de uma referência `arquivo:linha` no log ou do marcador do diff, e a deixar a linha vazia só quando nenhum dos dois mostrar uma. A mudança tem teste sintético próprio.
- **Resultado (v5):** números idênticos ao v4 (95% / 65% / 100%). Em lca-22 o modelo continua sem linha.
  - Relatório: `reports/real/cf4af49bedf1-…/`.
- **Decisão:** encerrar a fase dev após 1 iteração. Pelo plano, ela para quando não há melhora clara. Os erros que restam são estruturais e ficam para a análise de erros.
  - O v5 fica, porque corrige uma instrução errada para a condição só log e não piora o dev.
- **Status:** registrado

### C05 — Congelamento antes da rodada de teste
- **Tipo:** registro
- **Descrição:** o congelamento (prompt v5) fixou a configuração `f917abedf329`, a árvore `src/` `514a039` e o dataset `ebf12da`, com os quatro ajustes pedidos por André, e foi aprovado em 2026-12-11.
- **Status:** registrado

### C06 — Rodada única de teste e provedores
- **Tipo:** registro
- **Descrição:** a rodada de teste foi feita uma única vez, em 2026-12-11 entre 18:18 e 18:24 UTC: 48 de 48 casos, sem retomadas por falha de infraestrutura. O mesmo ID de modelo gratuito foi atendido por dois provedores: Google em 16 respostas e Meta em 32. Repetir a rodada pode dar números diferentes.
- **Status:** registrado

### C07 — Desvio: métricas e cruzamentos pré-registrados fora do relatório gerado
- **Tipo:** desvio
- **Descrição:** chamadas, tokens, latência (p50/p95 e quantos casos medidos) e os cruzamentos motivo do erro × dificuldade e × tipo de correção estavam no plano de análise, mas faltaram no `report.md` gerado. Foram calculados depois da rodada, a partir do `results.json` e de `error_analysis.yaml`, e publicados no README. Os números da rodada não mudaram, só a apresentação.
- **Status:** resolvido (publicado no README)

### C08 — lca-188 e lca-189: caminhos relativos a subdiretório
- **Tipo:** risco
- **Descrição:** nos dois casos o modelo repetiu o arquivo e a linha do log, mas o caminho era relativo a um subdiretório e não casou com o gabarito. Foram contados como erro e não foram repontuados, porque a regra de comparação não pode mudar depois da rodada.
- **Status:** registrado

### C09 — `recorded_at` só nas gravações de teste
- **Tipo:** desvio
- **Descrição:** o plano diz que cada gravação guarda também `recorded_at`. Isso vale apenas para as 48 gravações de teste; as 42 do dev são anteriores ao campo.
- **Status:** registrado

### C10 — Trava do congelamento e reprodução
- **Tipo:** risco
- **Descrição:** depois de qualquer mudança em `src/`, a trava recusa `lca eval --split test` em qualquer modo, inclusive replay. A reprodução da rodada fica garantida por `tests/e2e/test_real_replay.py` (replay das pontuações, relatório publicado idêntico ao regenerado e análise de erros completa). Está planejada uma branch de acompanhamento para isentar o modo replay da trava.
- **Status:** resolvido em `fix/isenta-replay-trava`. Em replay, a árvore `src/` não é conferida; configuração e revisão do dataset continuam travadas.
