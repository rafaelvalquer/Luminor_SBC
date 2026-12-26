# Fixture offline de reconciliação NG

A fixture modela dois diálogos do mesmo daemon. O registro terminal simula o encerramento das duas pernas SIP de A. A sessão NG de A fica presente no início da fixture. O diálogo B conserva sua sessão e encaminha quadros PCMA sintéticos em ambas as direções pelo backend simulado. A primeira reconciliação remove apenas A. A segunda confirma a ausência de A e mantém o total de um delete.

O manifesto fixa o namespace, PID e instante de início do daemon, set e porta NG, Call-ID real, geração, tags, branch e portas de mídia esperadas. O registro terminal precisa pertencer à revisão da autorização congelada. Inventário e consultas precisam concordar antes e depois da operação. O backend simulado confere a identidade completa na operação mutante. Comandos NG reais não garantem essa comparação atômica. Uma futura prova no fio precisa de um daemon exclusivo que a fixture iniciou, admissão congelada para esses IDs sem possibilidade de reuso e confirmação da geração antes de qualquer delete.

```bash
proof=research/performance-lab-v3/multi-instance
python3 -B "$proof/verify_ng_deferred_cleanup.py"
python3 -B -m unittest discover -s "$proof" -p test_verify_ng_deferred_cleanup.py -v
```

O resultado tem escopo `offline_mock_no_sip_no_udp`. Um PASS comprova os gates do protocolo simulado, incluindo idempotência, ausência confirmada por consulta, rejeição de identidade ambígua ou reciclada e preservação dos quadros simulados da sessão B. A instrumentação de NG real, os dois BYEs SIP e a preservação RTP no fio ficam para um ensaio funcional isolado.
