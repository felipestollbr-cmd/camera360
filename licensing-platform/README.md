# Camera360 - Plataforma de Licenciamento

Painel web multi-tenant pra controlar licenças do Camera360: você (super
admin) cadastra vendedores com marca própria (logo/cor/nome), cada um
controla seus próprios clientes finais, licenças (diária/mensal/anual/
vitalícia) e vendas (manuais ou via Stripe Checkout). O Camera360 desktop
consulta essa plataforma pra validar a licença antes de rodar
(`license_client.py` no projeto `camera_360/`).

## Módulos (um por produto)

São três programas separados - **Giro360**, **FotoCabine** e **PixelBloco** - e
cada licença libera um, dois ou os três (`License.modules` guarda as chaves
separadas por vírgula: `360`, `photobooth`, `mosaic`). Cada programa só abre se
a licença incluir o módulo dele. O super admin define, por vendedor, o que ele
pode licenciar (o vendedor só vende o que comprou do super admin); ao emitir
cada licença, o vendedor marca os produtos, e isso é validado no servidor.
Trocar os produtos de um vendedor só vale pras novas emissões: licenças já
vendidas não mudam. A API (`/api/v1/license/activate` e `/validate`) devolve
`modules` (ids do app: `video360`, `photobooth`, `mosaic`). Licenças antigas
"ambos" foram convertidas para `360,photobooth` (migração 0003).

## Site FestaBooth e venda direta (`storefront/`)

O mesmo projeto Django serve o site público na raiz (`/`), o painel em
`/painel/` e a API de licença em `/api/v1/` (sem mudança para os programas).

- Páginas: início, uma por produto, preços, baixar, revenda, ajuda, termos e
  privacidade (**os dois últimos são rascunhos: revisar com um advogado**).
- Venda direta: criar conta → escolher plano → Mercado Pago → licença criada e
  enviada por e-mail → "Minha conta" (chave, renovar, trocar de computador 1x a
  cada 30 dias).
- Super admin: **Preços do site** (`/gestao/precos/`; sem preço, o plano aparece
  como "Em breve") e **Revendas** (`/gestao/revendedores/`).

### Mercado Pago

No painel de desenvolvedores crie a aplicação, preencha no `.env`
`MERCADOPAGO_ACCESS_TOKEN` e `MERCADOPAGO_WEBHOOK_SECRET`, e cadastre o webhook
de pagamentos em `https://SEU_DOMINIO/pagamentos/mercadopago/webhook`. O pedido
só é liberado depois que o servidor consulta o pagamento na API (valor, moeda e
referência conferidos). Teste primeiro com as credenciais de teste.

Para testar localmente sem Mercado Pago: `DEBUG=true` e
`STORE_ALLOW_FAKE_PAYMENT=true` mostram o botão "Simular pagamento". Com
`DEBUG=false` esse botão não funciona.

### Antes de publicar

`DEBUG=false`, `SECRET_KEY` própria, Postgres, HTTPS, SMTP para os e-mails,
links dos instaladores (`DOWNLOAD_URL_*`), contato, textos legais e um limite de
tentativas de login (no proxy/firewall).

Testes: `venv\Scripts\python manage.py test storefront` e, com o servidor no ar,
`venv\Scripts\python _e2e_test.py` (cria dados de teste no banco local).

## Publicar na Vercel

`vercel.json` publica o projeto como função Python (Django via WSGI); os
estáticos são servidos pelo WhiteNoise, sem collectstatic.

1. Na Vercel: novo projeto com **Root Directory = `licensing-platform`** (pelo
   GitHub ou com `npx vercel` dentro desta pasta).
2. Banco: **Storage → Neon (Postgres)** ligado ao projeto (cria `DATABASE_URL`).
   SQLite não funciona na Vercel (disco temporário).
3. Variáveis do projeto: `SECRET_KEY` (longa e aleatória), `DEBUG=false`,
   `SITE_BASE_URL=https://SEU_DOMINIO`, e as do Mercado Pago, e-mail, contato e
   downloads (ver `.env.example`).
4. Tabelas e primeiro admin, a partir desta máquina: crie `.env.vercel` (fora do
   git) com `DATABASE_URL=...` e rode
   `venv\Scripts\python manage.py migrate` e `createsuperuser` com essa variável.
5. Nos programas, `license_api_url` (config.json) passa a ser o endereço do site.

Limitação: o logo enviado pelo vendedor não fica salvo na Vercel (disco só de
leitura); para isso é preciso um armazenamento externo (ex.: Vercel Blob/S3).

## Rodar localmente (dev, sem Docker)

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python manage.py migrate
venv\Scripts\python manage.py createsuperuser
venv\Scripts\python manage.py runserver 8000
```

Sem `DATABASE_NAME` no ambiente, usa SQLite automaticamente (mais rápido
pra testar). Acesse `http://localhost:8000/` (site) ou `/accounts/login/` (entrar).

## Rodar com Docker (Postgres de verdade)

```
copy .env.example .env
docker compose up --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

## Stripe (pagamento automático)

1. Crie uma conta Stripe (ou use uma de teste) e pegue as chaves em
   dashboard.stripe.com/apikeys - preencha `STRIPE_SECRET_KEY` e
   `STRIPE_PUBLISHABLE_KEY` no `.env`.
2. Configure um webhook apontando pra
   `https://SEU_DOMINIO/api/v1/stripe/webhook` escutando o evento
   `checkout.session.completed`, e copie o "Signing secret" gerado pra
   `STRIPE_WEBHOOK_SECRET`.
3. No painel do vendedor, "Cobrar automaticamente (Stripe)" gera um link
   de pagamento por licença - a licença é ativada sozinha quando o Stripe
   confirmar o pagamento via webhook.

Sem Stripe configurado, o fluxo manual ("Emitir licença" + "Marcar como
paga") continua funcionando normalmente.

## Deploy na AWS (visão geral)

Não tenho como provisionar isso a partir daqui - esse projeto já vem
Dockerizado justamente pra facilitar o deploy em qualquer serviço de
container da AWS. Caminho mais simples:

1. **Banco**: RDS Postgres (instância pequena já basta pro volume inicial).
2. **App**: **AWS App Runner** (mais simples: aponta pra uma imagem no ECR
   e ele cuida do resto) ou **ECS Fargate** (mais controle, precisa de
   task definition + load balancer). Configure as variáveis de ambiente do
   `.env.example` diretamente no serviço (nunca commitar o `.env`).
3. **Estáticos**: já servidos pelo próprio container via WhiteNoise
   (`collectstatic` roda no build da imagem) - não precisa de S3 pra isso.
4. **Mídia** (logos dos vendedores): o container é efêmero, então logos
   enviados se perdem a cada deploy/restart se ficarem só no filesystem do
   container. Pra produção de verdade, trocar `MEDIA_ROOT` por um bucket
   S3 (via `django-storages`) é a próxima melhoria recomendada - não
   incluído neste v1 pra manter o escopo simples.
5. **Domínio/HTTPS**: Route 53 + ACM certificate na frente do App
   Runner/ALB - sem isso, o Camera360 (que fala com a API por HTTPS
   idealmente) e o Stripe webhook (exige HTTPS) não funcionam direito.
6. Depois do deploy, atualize `license_api_url` no `config.json` de cada
   instalação do Camera360 pra apontar pro domínio de produção (por
   padrão aponta pra `http://127.0.0.1:8000`, só serve pra desenvolvimento
   local).

## Estrutura

- `accounts/` - login e o modelo de usuário (`vendor=None` = super admin).
- `licensing/` - modelos (Vendor/Customer/License/Sale), API pro Camera360
  (`/api/v1/license/activate` e `/validate`), painéis web, Stripe.
- `templates/` - HTML dos painéis (branding dinâmico via CSS vars, a
  partir do `Vendor` do usuário logado).
