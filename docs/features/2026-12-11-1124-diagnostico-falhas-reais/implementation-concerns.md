# Implementation concerns: diagnostico-falhas-reais

Registro de riscos, dúvidas e desvios. Cada item tem status `aberto`, `resolvido` ou `aceito` (risco conhecido, sem ação).
Itens marcados com dependem de resposta do André antes do plano.

## Execução (2026-12-11 11:42)

### C01 — Licença do dataset CI builds repair
- **Tipo:** risco
- **Descrição:** o card da revisão fixa (`JetBrains-Research/lca-ci-builds-repair`, revisão `ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc`) não declara licença própria: o campo de licença dos metadados está vazio. O texto do card diz: "All the data is collected from repositories published under permissive licenses (MIT, Apache-2.0, BSD-3-Clause, and BSD-2-Clause). The datapoints can be removed upon request."
- **Impacto:** sem licença explícita, o uso do dataset conflitaria com a nova regra de dados do CLAUDE.md (dados públicos com licença permissiva, com fonte citada e pedidos de remoção atendidos).
- **Decisão:** uso permitido pela nova regra, com atribuição à fonte (link do dataset e da revisão fixa, no README) e atendimento de pedidos de remoção pelo contato `lca@jetbrains.com`, conforme o card.
- **Status:** resolvido (2026-12-11 — decisão registrada no README, seção "Avaliação em falhas reais")
