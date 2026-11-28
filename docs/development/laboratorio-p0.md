# Laboratório P0

Provisione uma VM Debian 13 Minimal x86-64 com 2 vCPU, 4 GiB de RAM e disco de 40 GB. Use uma rede privada para sinalização e mídia. Separe os geradores de carga da VM para medições de capacidade.

Configure a autenticação SSH por chave e confirme a chave do servidor por um canal confiável antes do inventário. A partir da raiz do projeto no PowerShell:

```powershell
.\lab\preflight.ps1 -Target admin@sbc-lab
```

Substitua `admin@sbc-lab` pelo seu destino. O script consulta o sistema, a arquitetura, CPU, RAM, disco, interfaces, listeners e pacotes presentes. O tamanho e a disponibilidade do disco aparecem na saída para conferência. O comando usa SSH em modo não interativo e preserva o código de saída da verificação remota.

## Topologia e ferramentas

Use uma rede privada isolada, sem NAT. Os arquivos do laboratório usam UAC `192.168.56.10`, SBC `192.168.56.20` e UAS `192.168.56.30`. Se a rede for diferente, ajuste os endereços nos dois arquivos de engine e nos comandos abaixo. Permita UDP 5060 entre os participantes, UDP 20000–20199 com destino ao SBC, UDP 21000 no UAC e UDP 22000 no UAS. Restrinja essas portas aos participantes. Mantenha o controle NG em `127.0.0.1:2223`.

Na VM SBC, instale OpenSIPS 3.6 LTS e o módulo RTPengine de um repositório OpenSIPS autenticado para Debian 13, além de `rtpengine-daemon` e `tcpdump`. Nos endpoints, instale `sip-tester` e `ffmpeg`. Na máquina que analisa a captura, instale `tshark`, `ffmpeg` e `python3`. Registre versões exatas com `dpkg-query -W opensips opensips-rtpengine-module rtpengine-daemon` no SBC e `dpkg-query -W sip-tester ffmpeg` nas pontas. Verifique `sipp -v` e o suporte a streaming na build.

Antes de iniciar, confirme que os serviços padrão dos pacotes não ocupam os listeners deste laboratório. Use a máquina dedicada para a execução em primeiro plano. A partir da raiz do repositório, localize os módulos empacotados e valide a configuração, então inicie as engines em terminais separados:

```bash
# Terminal RTPengine
rtpengine --config-file="$PWD/engines/rtpengine/templates/p0.conf" --foreground --log-stderr

# Terminal OpenSIPS
module_file=$(find /usr/lib -name b2b_logic.so -print -quit)
test -n "$module_file" || exit 1
{
  printf 'mpath="%s/"\n' "${module_file%/*}"
  cat engines/opensips/templates/p0.cfg
} > /tmp/luminor-p0-opensips.cfg
opensips -C -f /tmp/luminor-p0-opensips.cfg &&
  opensips -F -f /tmp/luminor-p0-opensips.cfg
```

Em outro terminal no SBC, inicie a captura antes de discar. O log SIPp de cada ponta complementa a captura.

```bash
sudo tcpdump -ni any -s 0 -w /tmp/luminor-p0.pcap \
  'udp and (port 5060 or port 2223 or portrange 20000-20199)'
```

## Executar uma chamada

No UAS, a partir do diretório `lab/sipp`:

```bash
ffmpeg -y -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
sipp -sf p0-uas.xml -i 192.168.56.30 -p 5060 -mi 192.168.56.30 -mp 22000 \
  -m 1 -l 1 -trace_msg -trace_err -timeout 30s -timeout_error
```

No UAC, também em `lab/sipp`:

```bash
ffmpeg -y -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
sipp 192.168.56.20:5060 -sf p0-uac.xml -i 192.168.56.10 -p 5060 \
  -mi 192.168.56.10 -mp 21000 -m 1 -l 1 -trace_msg -trace_err -timeout 30s -timeout_error
```

Confirme uma chamada bem-sucedida em cada execução SIPp. Encerre a captura e guarde o PCAP, logs e resultados brutos fora do repositório.

## Verificar a captura

```bash
tshark -r luminor-p0.pcap -Y sip -T fields \
  -e ip.src -e ip.dst -e sip.Call-ID -e sip.CSeq.method -e sip.Status-Code

for port in 21000 22000; do
  tshark -r luminor-p0.pcap -d "udp.port==$port,rtp" \
    -Y "ip.src == 192.168.56.20 && udp.dstport == $port && rtp.p_type == 8" \
    -T fields -e rtp.payload |
    python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read().replace(":", "")))' \
    > "received-$port.alaw"
  ffmpeg -y -f alaw -ar 8000 -ac 1 -i "received-$port.alaw" "received-$port.wav"
done
```

Confira que os WAVs contêm aproximadamente quatro segundos de áudio. Verifique o pico espectral no áudio decodificado, 880 Hz no UAC (21000) e 440 Hz no UAS (22000). O PCAP precisa mostrar os endereços e portas anunciados no SDP e confirmar que ambos os destinos receberam mídia do SBC. Verifique o delete no controle NG e a liberação de recursos após BYE.

Critérios de evidência para a primeira chamada:

- SIP com Call-ID distinto por perna, resposta 200 ao INVITE, ACK e encerramento confirmado por BYE.
- SDP nas duas pernas e RTP atravessando o endereço de mídia do SBC.
- Tons conhecidos e diferentes enviados nos dois sentidos e identificados no áudio decodificado das pontas.
- Na variante de transcoding, PCMA em uma perna e G.729 na outra, com confirmação pelos fluxos capturados e liberação dos recursos ao encerrar.

## Testes pendentes na VM Debian 13

- Rodar o preflight remoto, a validação `opensips -C` e conferir os listeners dos dois processos.
- Executar a chamada PCMA, confirmar dois Call-IDs, decodificar os dois tons e verificar a limpeza após BYE.
- Para o teste de ACL, execute o UAC a partir de um IP privado da bancada diferente de `192.168.56.10` e verifique 403. A partir da origem autorizada, use uma cópia do cenário com destino diferente de 7000 e verifique 404. Em ambos os casos confirme na captura que o SBC não enviou INVITE ao UAS.
- Confirmar suporte G.729 com `rtpengine --codecs`, preparar a variante PCMA ↔ G.729 e executar a validação de transcoding. O cenário versionado usa PCMA nas duas pontas.
- Registrar CPU, RAM, versões, parâmetros de carga e resultados brutos após o teste funcional.

Referências: [OpenSIPS B2B Logic](https://docs.opensips.org/manual/3-6/modules/b2b_logic/), [OpenSIPS RTP Relay](https://docs.opensips.org/manual/3-6/modules/rtp_relay/), [RTPengine](https://rtpengine.readthedocs.io/en/latest/rtpengine.html) e [SIPp](https://sipp.readthedocs.io/en/latest/media.html).
