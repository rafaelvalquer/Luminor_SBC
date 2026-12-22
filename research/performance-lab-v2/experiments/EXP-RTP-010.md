# EXP-RTP-010 — eBPF/XDP Fast Path

ID: EXP-RTP-010
Título: eBPF/XDP Fast Path (encaminhamento de fluxos elegíveis antes da pilha tradicional)
Hipótese: Encaminhar fluxos RTP elegíveis antes do caminho tradicional, com validação de
origem/destino, sem contornar políticas de segurança; fluxos não elegíveis permanecem no
caminho convencional; sem loops.
Fundamentação científica: XDP executa no ingress da rede, reduzindo passagem por pilha de
rede; mas exige autorização, validação e fallback consistentes; não deve ser adotado sem
evidência de gargalo.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: protótipo isolado; XDP native/generic; maps (global, per-CPU, devmap,
cpumap); redirect; controles de expiração e contagem por sessão.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: protótipo isolado; validar ausência de encaminhamento não autorizado, política de
segurança, remoção de sessões encerradas, tratamento de mudanças de endereço, fallback
consistente e ausência de loops.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir gargalo de rede; se não houver, classificar como REJECTED/BLOCKED.

## Observação de ambiente

- Hostinger (2026-12-22): nenhum módulo XDP/eBPF carregado (`lsmod`, `/sys/module`);
  suporte do kernel não verificado (pode estar embutido). Interfaces são `virtio_net`.
- Ryzen (WSL2): sem distro Linux; desenvolvimento de XDP exige ambiente Linux com headers
  e ferramentas clang/llvm/libbpf.

## Local do experimento

- Diretório: `rtp-fastpath/xdp`
