# Preflight de instalação no Debian 13

Na VM Debian 13 amd64, execute a partir da raiz do repositório:

```bash
bash installer/preflight.sh --private-ip 10.0.0.5 \
  --public-ip 203.0.113.10 --hostname sbc.example.com
```

Use o IP realmente atribuído à interface do SBC em `--private-ip`. Em uma nuvem com NAT 1:1, informe em `--public-ip` o endereço anunciado. Sem esse argumento, o relatório usa o endereço da interface. O hostname é opcional para o inventário.

O preflight exige Debian 13 amd64, systemd, 2 vCPU, 3800 MiB de RAM utilizável e 10 GiB livres no volume que hospeda `/opt`. Este último é o limiar inicial de espaço livre. O tamanho de disco de referência da VM de laboratório continua sendo 40 GB. O script verifica o endereço local, resolve o espelho Debian, consulta a rota até ele e procura listeners conflitantes para o perfil standalone. A consulta de rota não mede conectividade HTTPS. O script também detecta a presença de configuração em `/etc/luminor/sbc`.

O código de saída é 0 quando as verificações passam, 1 quando o ambiente tem impedimentos e 2 quando os argumentos são inválidos. O preflight apenas faz consultas. Execute-o em VM limpa e preserve a saída para o registro de instalação.
