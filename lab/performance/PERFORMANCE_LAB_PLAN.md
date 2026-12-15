# Plano do Performance Lab

A bancada mede o Core sem alterações nas engines. A branch exclusiva é `lab/luminor-performance-benchmark`, em worktree própria. A frente principal mantém suas reservas. A composição unificada tem candidato separado em `615a2f00243ab98ab8f88b25e2d86498b906a692`.

## Ordem de execução

1. P0 inventaria hardware, ocupação, artefatos e proveniência.
2. P1 valida isolamento, limites, recuperação e exportação.
3. P2 calibra SIPp, mídia, portas, captura e caminho de rede.
4. P3 mede Bridge Kernel, Userspace, AUTO e pass-through.
5. P4 compara Standard e Optimized em PCMA e PCMU com G.729.
6. P5 mede CPUs, SMT, afinidade e workers já suportados.
7. P6 mede CAPS com duração controlada. Inclui chamadas curtas, longas, mídia, transcoding, retry, rejeição, CANCEL, BYE e renegociação.
8. P7 mede perfis mistos parametrizáveis.
9. P8 mede observabilidade a carga fixa.
10. P9 confirma limites sustentados e margem.
11. P10 consolida capacidade, gráficos e recomendações.

A sequência depende da qualificação do candidato, do gerador externo e da bancada. A Lightsail é elegível para caracterização funcional e experimental. A referência comercial do plano mestre tem 8 vCPUs e 16 GB.

Perfis mistos de referência são 80/20, 20/80, 50/50, operadora de alto volume, Contact Center e operação completa. Os três primeiros expressam a participação de Bridge e Transcoding na oferta. Os demais fixam distribuições de duração e rotas, incluindo fallback, rejeição ou captura em janelas controladas quando aplicável.
