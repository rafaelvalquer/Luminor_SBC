# IMPORT.md — Infraestrutura de benchmark importada

Origem: branch `benchmark/capacity-cps10` (HEAD `f1199856783d83824b46d8afa18bb8b3c331aa1c`),
diretório `benchmarks/capacity-cps10/`, sobre a baseline `55daf2c190dffe94be1d90b7129c36ad043c922e`.

Importado para esta branch de pesquisa sem modificações (apenas `generator/`, `scripts/`,
`docs/` e `.gitignore`) para reutilização da metodologia sem tocar na branch histórica.

Execução local validada em 2026-12-22 no container `luminor-sbc-lab:candidate-20261129`
com o volume read-only `luminor-ngfix-assets:/assets` (runtime OpenSIPS 3.6.10 +
RTPengine 12.5.1.31; hashes conferidos contra a documentação da campanha).

Primeira qualificação integrada (Bridge, 10 chamadas, CAPS 10, janela 15 s): **PASS**,
resultado em `results/qualification/local_bridge_q1/result.json`.

Limitação: transcoding não qualificável aqui (apenas uma variante de libbcg729 disponível;
o par reference/optimized RC.2 não está no volume de assets).
