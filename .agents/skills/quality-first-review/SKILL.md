---
name: quality-first-review
description: Revise arquitetura, manutenção e falhas de mudanças críticas do Luminor SBC, incluindo ownership, concorrência e compatibilidade upstream.
---

# Revisão Quality First

Use os gates em `../../../docs/development/quality-first.md`. No pré-diff, confira invariantes, opções e critérios verificáveis. No pós-diff, trace caminho normal, falhas parciais e teardown. O revisor, sem editar a mudança, entrega arquivo, linha, impacto, evidência e teste seguro. Distinga achados de leitura e resultados observados.

Para C crítico, explicite quem detém cada lock, referência, alocação e reserva, inclusive após callback e transferência de ownership. Escolha instrumentação compatível com a engine e separe a build do pacote de produção. Para patches, use a versão upstream fixada e `upstream-patch-review`. Em SIP, examine INVITE, CANCEL, retransmissão, respostas tardias e encerramento conforme o caminho afetado, com as duas pernas separadas.

Quando houver custo no caminho crítico, confira ambiente, hipótese e baseline com `linux-performance-profiling`. Um achado crítico confirmado bloqueia a homologação até a correção revisada e verificada. Registre lacunas duráveis em `../../../docs/development/technical-debt.md`.
