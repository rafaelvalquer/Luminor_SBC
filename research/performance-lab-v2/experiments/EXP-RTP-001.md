# EXP-RTP-001 — Kernel forwarding existente

ID: EXP-RTP-001
Título: Kernel forwarding existente (RTPengine)
Hipótese: O encaminhamento RTP via kernel (modos AUTO/KERNEL/USERSPACE do RTPengine) reduz
custos de syscall e cópia em relação ao userspace puro, quando o módulo de kernel está
disponível.
Fundamentação científica: O plan do SBC define três modos (AUTO, KERNEL, USERSPACE) e exige
detecção de módulo de kernel; o encaminhamento por kernel evita passagem por syscalls
userspace, mas depende de compatibilidade com Debian 13 e do kernel.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: módulo de kernel RTPengine, modos AUTO/KERNEL/USERSPACE, fallback userspace
Afinidade: -
Versão do kernel: 6.12.118+deb13-amd64 (Hostinger); documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar userspace vs kernel vs híbrido com as mesmas chamadas (mesmo CAPS, codec,
packetization); medir PPS, ciclos por pacote, syscalls por pacote, latência p99, jitter, perda
RTP e regressões funcionais.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE (deve ser preservada a integridade do payload RTP)
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir disponibilidade do módulo de kernel no Hostinger; se indisponível,
classificar como BLOCKED e manter linha userspace compatível com VPS.

## Observação de ambiente

- Hostinger: binários `rtpengine`/`opensips` não presentes no PATH; diretório de módulos
  do kernel presente (`/lib/modules/6.12.118+deb13-amd64`); disponibilidade do módulo de
  kernel RTPengine não verificada (sem `dpkg`/`modinfo` de kernel-headers).
- Ryzen (WSL2): sem distro Linux; kernel WSL2 `6.6.87.2-microsoft-standard-WSL2`; ambiente
  para teste de kernel forwarding indisponível neste host.

## Local do experimento

- Diretório: `rtp-fastpath/kernel-forwarding`
