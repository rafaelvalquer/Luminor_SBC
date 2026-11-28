# Laboratório P0

Provisione uma VM Debian 13 Minimal x86-64 com 2 vCPU, 4 GiB de RAM e disco de 40 GB. Use uma rede privada para sinalização e mídia. Separe os geradores de carga da VM para medições de capacidade.

Configure a autenticação SSH por chave e confirme a chave do servidor por um canal confiável antes do inventário. A partir da raiz do projeto no PowerShell:

```powershell
.\lab\preflight.ps1 -Target admin@sbc-lab
```

Substitua `admin@sbc-lab` pelo seu destino. O script consulta o sistema, a arquitetura, CPU, RAM, disco, interfaces, listeners e pacotes presentes. O tamanho e a disponibilidade do disco aparecem na saída para conferência. O comando usa SSH em modo não interativo e preserva o código de saída da verificação remota.

Para o primeiro teste, reserve três endereços na rede privada: origem SIPp, SBC e destino SIPp. Restrinja origens e destinos no OpenSIPS e mantenha a interface de controle do RTPengine em loopback. Prepare captura nas duas pernas e anote versões e comandos usados. Guarde capturas com dados de laboratório fora do repositório.

Critérios de evidência para a primeira chamada:

- SIP com Call-ID distinto por perna, resposta 200 ao INVITE, ACK e encerramento confirmado por BYE.
- SDP nas duas pernas e RTP atravessando o endereço de mídia do SBC.
- Tons conhecidos e diferentes enviados nos dois sentidos e identificados no áudio decodificado das pontas.
- Na variante de transcoding, PCMA em uma perna e G.729 na outra, com confirmação pelos fluxos capturados e liberação dos recursos ao encerrar.

A configuração das engines e os cenários de chamada ainda estão pendentes. Consulte a matriz para acompanhar cada execução.
