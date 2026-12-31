# Portal de suporte Luminor

O portal gera contrachaves para a sessão de suporte SSH em andamento. A mesma equipe também pode baixar o instalador do aplicativo Windows. A página estática exibe a tela de entrada. A função Netlify exige identidade individual e grupo de suporte antes de entregar contrachaves, emitir links de download ou retornar o estado autenticado.

A assinatura online fica no [gateway de assinatura](../support-signer). O aplicativo Windows assina localmente com uma credencial previamente provisionada. O portal e o aplicativo usam o mesmo formato de desafio e resposta.

## Configuração no Netlify

1. Vincule o repositório ao projeto privado da equipe. Selecione a branch integrada e defina `apps/support-portal` como diretório base. O `netlify.toml` desse diretório define o build, o conteúdo publicado e a função.
2. Registre no provedor de identidade um cliente OIDC confidencial com Authorization Code e PKCE S256. Cadastre apenas `https://SEU_PORTAL/api/support/callback` como URI de retorno do ambiente. Configure o ID token assinado em RS256 com as claims `sub`, `iat`, `exp`, `auth_time` e um array com o grupo de suporte autorizado. A instalação padrão usa login individual sem exigir MFA. Caso a Luminor habilite MFA futuramente, o token também deve apresentar `amr` contendo `mfa`. Renove a autenticação após dez minutos. Desative versões de prévia com acesso à infraestrutura de produção.
3. Configure o gateway de assinatura e a distribuição privada do instalador. Forneça ao gateway a mesma política de identidade do portal e associe cada identidade autorizada ao seu certificado e à sua chave com escopo de assinatura de suporte.
4. Configure as variáveis a seguir no ambiente de produção, com escopo **Functions** quando disponível. Guarde os segredos no Netlify Secrets Controller. O certificado da autoridade de suporte é público.
5. Valide em produção com uma conta do grupo e uma conta sem autorização. Confirme o login individual, a expiração da autenticação, uma sessão SSH de laboratório e o download do instalador Windows assinado. Confirme também que o projeto de armazenamento recusa o acesso sem o link temporário.

| Variável | Valor |
| --- | --- |
| `SUPPORT_ORIGIN` | Origem canônica HTTPS do portal, sem caminho. |
| `SUPPORT_OIDC_ISSUER` | Emissor HTTPS exato do ID token, com discovery OIDC. |
| `SUPPORT_OIDC_CLIENT_ID` | Identificador do cliente confidencial. |
| `SUPPORT_OIDC_CLIENT_SECRET` | Segredo do cliente confidencial. |
| `SUPPORT_OIDC_SCOPE` | Escopos separados por espaços. O padrão é `openid`. Inclua o escopo exigido pelo provedor para a claim de grupo. |
| `SUPPORT_OIDC_GROUP_CLAIM` | Nome da claim assinada que os ID tokens usam para a lista de grupos. O padrão é `groups`. |
| `SUPPORT_OIDC_REQUIRE_MFA` | `0` por padrão. Use `1` somente quando o assinador também exigir MFA. |
| `SUPPORT_OIDC_GROUP` | Valor exato do grupo que pode acessar o portal. |
| `SUPPORT_CA_PEM` | Certificado PEM da mesma CA de suporte instalada no SBC. |
| `SUPPORT_GATEWAY_ORIGIN` | Origem HTTPS exata do gateway, sem caminho. |
| `SUPPORT_GATEWAY_TOKEN` | Credencial exclusiva da integração portal–gateway. |
| `SUPPORT_INSTALLER_ORIGIN` | Origem HTTPS do armazenamento privado que serve o instalador. |

O portal guarda somente o ID token em cookie `Secure`, `HttpOnly` e de vida curta. A sessão é validada a cada operação. Logout encerra a sessão do portal. A sessão corporativa e a revogação de identidades ou grupos são controladas pelo provedor e pelo gateway. O gateway deve revalidar a autorização, aplicar limites de emissão e registrar a identidade individual e o resultado, sem registrar ID tokens, contrachaves ou links de instalação.

## Contrato com o gateway

O portal envia `POST` JSON com `Authorization: Bearer` e a credencial da integração. O corpo inclui `id_token` com o JWT original do usuário. O gateway valida a credencial de serviço e, independentemente, o emissor, a audiência exclusiva, a assinatura, a validade temporal, a autenticação recente, o grupo no token do operador e MFA quando configurado. As respostas de sucesso são HTTP 200 e `Content-Type: application/json`.

- `/v1/response` também recebe `challenge` no formato `LSC1.<fingerprint SHA-256 do host em hex>.<epoch de emissão>.<nonce em base64url>`. O gateway retorna `response` no formato `LSR1.<certificado DER em base64url>.<assinatura P1363 em base64url>`. A assinatura usa ECDSA P-256 com SHA-256 sobre os bytes UTF-8 do desafio completo. O certificado individual é emitido diretamente pela CA de suporte, inclui a finalidade de autenticação de cliente, vale por até sete dias e tem no máximo 690 bytes DER. A resposta completa tem no máximo 1.023 bytes. O desafio vence 90 segundos após a emissão e a contrachave vale apenas na sessão que o emitiu.
- `/v1/installer-ticket` retorna `url` HTTPS para o MSI ou EXE assinado, `sha256` em hexadecimal minúsculo e `expires_at` em segundos Unix. O link tem validade máxima de 120 segundos. O armazenamento deve entregar o artefato com um link autorizado dentro desse prazo e usar o cabeçalho de download Content-Disposition: attachment.
- Respostas de erro recusam a operação. O portal rejeita redirecionamentos da API do gateway, contrachaves incompatíveis e URLs de download fora da origem configurada.

## Operação

1. Abra o SSH para o equipamento com a chave de host verificada.
2. Copie o bloco do desafio da sua sessão e cole no portal. Confirme o equipamento.
3. Clique em **Gerar contrachave** e depois em **Copiar contrachave**. Cole a resposta naquela sessão SSH antes da expiração.
4. Para preparar um notebook para atendimento sem internet, baixe o instalador Windows no portal, confira a assinatura de código e o hash SHA-256 e conclua o provisionamento da credencial pessoal antes de desconectar.

## Verificação local

Use Node.js 22 e OpenSSL 3. Em uma instalação Windows com Git for Windows, o teste usa o OpenSSL nativo da distribuição do Git. Se o executável estiver em outro caminho, configure `SUPPORT_TEST_OPENSSL`.

```text
npm ci --ignore-scripts
npm test
```

A suíte usa credenciais de teste transitórias, um provedor OIDC simulado e uma CA temporária. Cobre PKCE, estado e nonce, sessão HttpOnly, recusa sem grupo e a política configurável de MFA, assinatura e audiência do token, requisição entre origens, compatibilidade da contrachave e autorização do download.

[Netlify Functions](https://docs.netlify.com/build/functions/get-started/) · [Variáveis das funções](https://docs.netlify.com/build/functions/environment-variables/) · [Segredos no Netlify](https://docs.netlify.com/build/environment-variables/secrets-controller/)
