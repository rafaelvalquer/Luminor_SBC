# mathematical-models/

Modelos matemáticos de processamento (Parte IV, seção 16).

Modelos previstos:

- `CPU_total = CPU_fixa + CPU_SIP + CPU_RTP + CPU_codec + CPU_kernel + CPU_outros`
- `CPU_RTP ≈ PPS × ciclos_por_pacote`
- `CPU_SIP ≈ CAPS × ciclos_por_estabelecimento`
- `CPU_codec ≈ frames_por_segundo × ciclos_por_frame`
- Lei de Amdahl para estimar o benefício máximo de cada otimização.
- Modelos de fila para latência próxima da saturação.

Documento consolidado dos modelos: `MODEL.md`.
