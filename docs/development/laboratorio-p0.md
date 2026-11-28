# Laboratório P0

Provisione uma VM Debian 13 Minimal x86-64 com 2 vCPU, 4 GiB de RAM e disco de 40 GB. Use uma rede privada para sinalização e mídia. Separe os geradores de carga da VM para medições de capacidade.

Configure a autenticação SSH por chave e confirme a chave do servidor por um canal confiável antes do inventário. A partir da raiz do projeto no PowerShell:

```powershell
.\lab\preflight.ps1 -Target admin@sbc-lab
```

Substitua `admin@sbc-lab` pelo seu destino. O script consulta o sistema, a arquitetura, CPU, RAM, disco, interfaces, listeners e pacotes presentes. O tamanho e a disponibilidade do disco aparecem na saída para conferência. O comando usa SSH em modo não interativo e preserva o código de saída da verificação remota.

## Topologia e ferramentas

Use uma rede privada isolada, sem NAT. Os arquivos do laboratório usam UAC `192.168.56.10`, SBC `192.168.56.20` e UAS `192.168.56.30`. Se a rede for diferente, ajuste os endereços nos dois arquivos de engine e nos comandos abaixo. Permita UDP 5060 entre os participantes, UDP 20000–20199 com destino ao SBC, UDP 21000 no UAC e UDP 22000 no UAS. Restrinja essas portas aos participantes. Mantenha o controle NG em `127.0.0.1:2223`.

Para uma topologia diferente, gere os dois arquivos com os mesmos endereços em uma pasta nova:

```bash
python3 lab/render-p0.py --uac 10.10.50.10 --sbc 10.10.50.20 --uas 10.10.50.30 --out /tmp/luminor-p0
```

Use os arquivos gerados no lugar dos modelos de engine nos comandos de inicialização. O arquivo `topology.env` registra os IPs usados. Informe os mesmos IPs nos comandos SIPp e nos verificadores via `--uac`, `--sbc` e `--uas` para a sinalização e via `--sbc` e `--endpoint` para a mídia. As portas e o destino SIP 7000 permanecem os da bancada.

Na VM SBC, configure o [repositório APT oficial do OpenSIPS](https://apt.opensips.org/packages.html?os=trixie) para **Trixie, série 3.6 releases**, com a chave indicada pelo fornecedor. Confirme a origem e a série do candidato antes de instalar:

```bash
sudo apt update
apt-cache policy opensips opensips-rtpengine-module rtpengine-daemon
sudo apt install opensips opensips-rtpengine-module rtpengine-daemon tcpdump
dpkg-query -W opensips opensips-rtpengine-module rtpengine-daemon
```

Nos endpoints Debian 13, instale `sip-tester ffmpeg tcpdump` via APT e registre as versões com `dpkg-query -W sip-tester ffmpeg`. Os cenários usam SIPp 3.7.3, com o placeholder `[rtpstream_audio_port]` para anunciar a porta realmente aberta pelo streaming. Na máquina de análise, instale `tshark ffmpeg python3`.

Use o mesmo checkout nos três hosts. Em instalação nova, clone a branch com `git clone --branch feature/luminor-sbc-v0.1 https://github.com/rafaelvalquer/Luminor_SBC.git` ou copie os arquivos do commit do teste quando ele estiver apenas localmente.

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

Inicie uma captura em cada endpoint antes de rodar o SIPp. No UAC use `sudo tcpdump -ni any -s 0 -w /tmp/p0-uac.pcap 'udp dst port 21000'`. No UAS use `sudo tcpdump -ni any -s 0 -w /tmp/p0-uas.pcap 'udp dst port 22000'`. As capturas nas pontas confirmam chegada dos pacotes, além da saída observada no SBC.

No UAS, a partir do diretório `lab/sipp`:

```bash
ffmpeg -y -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
sipp -sf p0-uas.xml -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
  -min_rtp_port 22000 -max_rtp_port 22001 \
  -m 1 -l 1 -trace_msg -trace_err -timeout 30s -timeout_error
```

No UAC, também em `lab/sipp`:

```bash
ffmpeg -y -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
sipp 192.168.56.20:5060 -sf p0-uac.xml -i 192.168.56.10 -p 5060 \
  -mi 192.168.56.10 -min_rtp_port 21000 -max_rtp_port 21001 \
  -m 1 -l 1 -trace_msg -trace_err -timeout 30s -timeout_error
```

Confirme uma chamada bem-sucedida em cada execução SIPp. Encerre a captura e guarde o PCAP, logs e resultados brutos fora do repositório.

## Verificar a captura

```bash
python3 lab/sipp/check-sip-dialogs.py luminor-p0.pcap

tshark -r luminor-p0.pcap -Y sip -T fields \
  -e ip.src -e ip.dst -e sip.Call-ID -e sip.CSeq.method -e sip.Status-Code

python3 lab/sipp/extract-pcma.py p0-uac.pcap received-21000.wav --endpoint 192.168.56.10 --port 21000 &&
  python3 lab/sipp/extract-pcma.py p0-uas.pcap received-22000.wav --endpoint 192.168.56.30 --port 22000 &&
  python3 lab/sipp/check-pcma-tones.py received-21000.wav received-22000.wav
```

O extrator aceita um fluxo PCMA por captura, reordena pelo timestamp RTP, conta duplicatas e preenche lacunas internas com silêncio. Guarde as contagens junto aos WAVs. O verificador exige de 3,6 a 4,2 segundos em cada WAV e presença dominante do tom esperado em pelo menos 90% das janelas analisadas. Espera-se 880 Hz no UAC (21000) e 440 Hz no UAS (22000). O processo retorna zero quando os dois lados passam. Confira também os endereços e as portas no SDP e o delete no controle NG após BYE.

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

## Coletar o baseline de recursos

Na VM SBC, instale `sysstat` e `python3`. Com as duas engines iniciadas, execute na raiz do repositório:

```bash
python3 lab/collect-p0.py --out /tmp/p0-idle --scenario idle --count 30
python3 lab/collect-p0.py --out /tmp/p0-pcma --scenario pcma-1call --count 30
```

Na segunda coleta, aguarde o aviso de início da amostragem, então dispare a chamada a partir do UAC. O coletor registra versões de pacotes, kernel, CPU, virtualização, listeners, interfaces e os relatórios brutos do `sar` e `pidstat`. Confira se o segundo contém amostras de ambos os processos. Anexe versão do checkout, configuração da bancada, codecs e packetização observados, duração, logs SIPp e PCAPs. O resultado é um baseline funcional. A capacidade exige a campanha de benchmarks com geradores externos.

## Regressão local

Na raiz do projeto, execute `python3 -B lab/sipp/test_capture_tools.py -v`. A suíte usa a biblioteca padrão do Python e dados de referência para exercitar a reconstrução RTP, a validação SIP e a análise dos tons. Use resultados de PCAP da bancada para P0-SIP e P0-RTP.

Referências: [OpenSIPS B2B Logic](https://docs.opensips.org/manual/3-6/modules/b2b_logic/), [OpenSIPS RTP Relay](https://docs.opensips.org/manual/3-6/modules/rtp_relay/), [RTPengine](https://rtpengine.readthedocs.io/en/latest/rtpengine.html) e [SIPp](https://sipp.readthedocs.io/en/latest/media.html).
