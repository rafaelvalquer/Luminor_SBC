# RESEARCH_REFERENCES.md — Referências do estado da arte

Registro de fontes, artigos, versões, links e licenças utilizados na pesquisa.
Nenhuma implementação foi copiada sem verificação de licença, compatibilidade e segurança.
Links verificados ao longo da pesquisa; quando não confirmados, marcados como "a confirmar".

## 1. Documentação oficial do kernel Linux

- Linux kernel documentation: https://docs.kernel.org/ (GPL-2.0)
- io_uring: https://docs.kernel.org/io_uring/index.html
  - Artigo de referência do autor: "Efficient IO with io_uring", Jens Axboe,
    https://kernel.dk/io_uring.pdf
- XDP: https://docs.kernel.org/networking/xdp.html
- AF_XDP: https://docs.kernel.org/networking/af_xdp.html
- eBPF: https://docs.kernel.org/bpf/index.html

## 2. Projetos de dataplane de alto desempenho

- DPDK: https://doc.dpdk.org/guides/ (documentação oficial; licença BSD-3-Clause do projeto)
- VPP (FD.io): https://docs.fd.io/vpp/ (licença Apache-2.0)
- Netmap: https://github.com/luigirizzo/netmap (licença BSD do projeto)
- Seastar: https://seastar.io/ (licença Apache-2.0)

## 3. Engines do SBC

- OpenSIPS 3.6 LTS: https://github.com/OpenSIPS/opensips
  (licença GPL do projeto, conforme declarada no repositório)
- RTPengine (Sipwise): https://github.com/sipwise/rtpengine
  (licença GPL do projeto, conforme declarada no repositório)
- Kamailio (alternativa SIP para comparação arquitetural): https://www.kamailio.org/

## 4. Microarquitetura e otimização

- AMD: https://www.amd.com/en/support/tech-docs (documentação de arquitetura e PPR)
- Intel: https://www.intel.com/content/www/us/en/developer/articles/technical/intel-sdm.html
  (Intel Software Developer's Manual)
- Agner Fog (otimização x86, tabelas de instruções): https://www.agner.org/optimize/
- GCC optimization options: https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html
- LLVM/Clang PGO: https://clang.llvm.org/docs/UsersManual.html

## 5. Perf e observabilidade

- Brendan Gregg (flamegraphs, perf, bpftrace): https://www.brendangregg.com/
- perf tutorial/tools: https://perf.wiki.kernel.org/

## 6. Artigos e conferências (referência de pesquisa)

- ACM Digital Library: https://dl.acm.org/
- IEEE Xplore: https://ieeexplore.ieee.org/
- USENIX (OSDI, SOSP, ATC): https://www.usenix.org/
- SIGCOMM: https://www.sigcomm.org/
- EuroSys: https://www.eurosys.org/

Artigos de referência a confirmar (título/tema), quando a biblioteca estiver disponível:

- "The eXpress data path: fast programmable packet processing in the operating system
  kernel" (CoNEXT, 2018) — XDP.
- Trabalhos sobre AF_XDP e io_uring para redes (USENIX/Netdev).
- Trabalhos sobre escalabilidade multicore de processamento de pacotes (SIGCOMM/NSDI).

## 7. Observações de licença

- Código OpenSIPS e RTPengine: sujeito às licenças oficiais de cada projeto (GPL/LGPL
  conforme declarado nos repositórios).
- Documentação kernel: GPL-2.0.
- DPDK: BSD-3-Clause; VPP e Seastar: Apache-2.0.
- Referências acadêmicas: ver licenças dos artigos citados.

## 8. Oportunidades de pesquisa própria

Conforme a metodologia (Parte III da missão): identificar oportunidades de desenvolver
soluções próprias (por exemplo, algoritmo de batching adaptativo, sharding determinístico,
estruturas de dados cache-aware) sem copiar implementações sem verificação de licença.
