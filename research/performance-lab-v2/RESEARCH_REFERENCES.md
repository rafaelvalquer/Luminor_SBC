# RESEARCH_REFERENCES.md — Referências do estado da arte

Registro de fontes, artigos, versões, links e licenças utilizados na pesquisa.
Nenhuma implementação foi copiada sem verificação de licença, compatibilidade e segurança.

## 1. Documentação de kernel e sistemas

- Linux kernel documentation (io_uring, network namespaces, XDP, eBPF): https://www.kernel.org/doc/
  Licença: GPL-2.0.
- io_uring: https://www.kernel.org/doc/html/latest/io-uring.html
- XDP documentation: https://www.kernel.org/doc/html/latest/networking/xdp.html
- eBPF: https://www.kernel.org/doc/html/latest/bpf/
- Performance tools (perf, bpftrace, trace-cmd): https://www.brendangregg.com/
  Licença: GPL-2.0 (perf/bpftrace) ou BSD (trace-cmd).

## 2. DPDK, VPP, Netmap, AF_XDP

- DPDK documentation: https://docs.dpdk.org/
- VPP documentation: https://www.vpp-on.dev/
- Netmap: https://netmap.sourceforge.net/
- AF_XDP: https://www.kernel.org/doc/html/latest/networking/af_xdp.html

## 3. AMD e Intel

- AMD: https://www.amd.com/
- Intel: https://www.intel.com/
- AMD Zen 3 optimization guidance (agner fog): https://www.agner.dk/

## 4. Artigos e conferências

- ACM Digital Library: https://dl.acm.org/
- IEEE: https://ieeexplore.ieee.org/
- USENIX (SOSP, OSDI, ATC): https://www.usenix.org/
- SIGCOMM: https://www.sigcomm.org/
- EuroSys: https://www.eurosys.org/

## 5. Código-fonte de engines

- OpenSIPS 3.6 LTS: https://github.com/OpenSIPS/opensips
- RTPengine: https://github.com/asterisk/rtpengine

## 6. Observações de licença

- Código OpenSIPS e RTPengine sujeito às licenças oficiais de cada projeto (GPL/LGPL
  conforme declarado nos repositórios).
- Documentação kernel: GPL-2.0.
- Referências acadêmicas: ver licenças dos artigos citados.

## 7. Oportunidades de pesquisa própria

Conforme metodologia (Parte III): identificar oportunidades de desenvolver soluções
próprias (por exemplo, algoritmo de batching adaptativo, sharding determinístico,
Estruturas de dados cache-aware) sem copiar implementações sem verificação de licença.
