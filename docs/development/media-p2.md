# Perfis de mídia da P2

O compilador de trunks aceita perfis de mídia reutilizáveis. Cada rota pode escolher o transporte RTP de cada perna. O OpenSIPS envia a política ao RTPengine quando inicia o diálogo, e o relay mantém essa política durante a sessão.

Use o perfil TLS mútuo do [guia da P1](trunks-p1.md). Acrescente o objeto `media_profiles` ao perfil e selecione o perfil nas rotas:

```json
"media_profiles": {
  "rtp_to_sdes": {"caller": "rtp", "callee": "sdes"},
  "sdes_both": {"caller": "sdes", "callee": "sdes"}
},
"routes": [
  {"inbound": "pbx", "outbound": "operator_a", "number": "7000", "media_profile": "rtp_to_sdes"},
  {"inbound": "pbx", "outbound": "operator_b", "number": "7001", "media_profile": "sdes_both"}
]
```

`rtp` solicita `RTP/AVP` e `sdes` solicita `RTP/SAVP` com SDES. Uma rota que use SDES exige TLS nas duas pernas para proteger a troca de chaves no SDP. Rotas sem `media_profile` conservam a negociação anterior. Os modos controlam a negociação com o RTPengine. A reação a respostas incompatíveis e a ausência de downgrade precisam de validação na bancada.

## Evidências da bancada

1. Compile a configuração e suba as engines no Debian 13. Use endpoints que verifiquem certificados TLS e suportem SDES nas pernas configuradas.
2. Disque 7000 com PCMA e confirme RTP na perna de entrada e SRTP na perna de saída. Disque 7001 e confirme SRTP nas duas pernas.
3. Gere tons diferentes e valide o áudio decodificado em ambos os endpoints. Para a perna SRTP, use áudio recebido pelo cliente ou uma captura decodificada na bancada com chave temporária. Remova chaves do material compartilhado.
4. Repita com um endpoint de saída que só ofereça RTP e confirme se a rota SDES rejeita a negociação incompatível. Confira ainda o encerramento por BYE e a liberação da sessão com a sonda NG.

[OpenSIPS RTP Relay](https://docs.opensips.org/manual/3-6/modules/rtp_relay/) · [Protocolo de controle do RTPengine](https://github.com/sipwise/rtpengine/blob/mr12.5/docs/ng_control_protocol.md)
