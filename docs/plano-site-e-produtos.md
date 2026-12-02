# Plano: site de vendas, licenciamento e evolução dos produtos

Referência analisada em 01/12/2026: <https://dslrbooth.com/pt> (LumaBooth / dslrBooth).
É referência de **estrutura e funcionalidades**; textos, imagens, marca e layout
do nosso site precisam ser originais.

## 1. Como o site de referência é organizado

- **Início:** chamada principal, as três plataformas (Windows, iPad/iPhone/Mac,
  Android), "capture / compartilhe / imprima", experiências (360, glam, espelho,
  tela verde), nuvem, depoimentos e botão de teste grátis.
- **Uma página por plataforma** e **uma por experiência** (360, retratos por IA,
  troca de fundo, livro de visitas em vídeo, espelho, glam, pagamento por QR,
  fotografia itinerante).
- **Apps complementares:** fotoShare Cloud (galeria online), LumaShare (estação de
  compartilhamento), Booth Copilot (controle remoto), HashPrinter.
- **Preços**, **Downloads** (teste grátis com marca d'água, sem cartão), blog,
  notas de versão, central de ajuda, status, privacidade/termos/DPA, vários
  idiomas e painel do cliente (login).

Preços exibidos lá: assinaturas a partir de cerca de US$ 17-18/mês cobradas
anualmente, com 2 dispositivos; nuvem Plus US$ 19,99 e Business US$ 39,99/mês;
LumaShare US$ 7,99/mês; HashPrinter US$ 25/mês.

## 2. Comparação de funcionalidades

| Funcionalidade | Referência | Nós hoje |
|---|---|---|
| Fotos/tirinhas com editor de layout | sim | sim (FotoCabine) |
| 360 com câmera lenta, música, sobreposição | sim | sim (Giro360), sem vídeo animado nem abertura/encerramento |
| Mosaico de blocos de montar | não | **sim (PixelBloco) - diferencial** |
| Revenda white-label com licenças | não aparece | **sim - diferencial** |
| Teste grátis com marca d'água | sim | **não** |
| Impressão direta | sim | **não** |
| Compartilhar por QR | sim (online e offline) | só na mesma rede Wi-Fi |
| E-mail / SMS / WhatsApp, fila offline | sim | não |
| Galeria online por evento | sim | não |
| GIF, boomerang, vídeo, livro de visitas | sim | não |
| Filtros, glam, tela verde, fundo por IA | sim | não |
| Tela inicial personalizável por evento | sim | parcial (marca/cor) |
| Pesquisa e termo de consentimento | sim | não (importante pra LGPD) |
| Pagamento por QR na cabine | sim | não (no Brasil: Pix) |
| Controle remoto, sincronização | sim | não |
| iPad e Android | sim | não |
| 2 dispositivos por assinatura | sim | 1 máquina por licença |

## 3. Site proposto (dentro do projeto Django `licensing-platform/`)

- **Público:** início, Giro360, FotoCabine, PixelBloco, preços, downloads,
  seja revendedor, ajuda, contato, privacidade e termos.
- **Venda direta:** escolher produto e plano → pagar → licença criada
  automaticamente → e-mail com chave e link de download → **Minha conta**
  (licenças, renovar, liberar a máquina para trocar de computador).
  Tecnicamente as vendas diretas pertencem a um vendedor "Loja oficial".
- **Revenda:** formulário de cadastro → aprovação pelo admin → painel do
  revendedor (já existe) com a marca dele.
- **API de licença:** a mesma de hoje, no domínio do site.

### Pontos a resolver

1. Hoje o Stripe cobra tudo **na nossa conta**, inclusive vendas emitidas por
   revendedor. Precisa definir como o revendedor nos paga.
2. Sem hospedagem (domínio, HTTPS, banco Postgres, e-mail, backup) os
   instaladores não ativam fora desta máquina.
3. Instaladores sem assinatura digital geram aviso do Windows.
4. O ffmpeg embutido é um build GPL: cumprir a licença ao distribuir.

## 4. iPad e Android

O app atual (Python/Tkinter) **não roda** em iPad nem Android: é um aplicativo
novo, em outra tecnologia (ex.: Flutter, com partes nativas para câmera e câmera
lenta), reaproveitando a API de licença, os templates e a lógica do mosaico
(reescrita). Exige conta Apple Developer (US$ 99/ano), conta Google Play (taxa
única de US$ 25), um Mac para publicar no iOS e revisão das regras das lojas
sobre venda de assinatura (a Apple pode exigir compra dentro do app, com
comissão). Na própria referência o Android não usa DSLR e tem menos recursos.

## 5. Fases

1. **Vender:** hospedagem + site público + venda direta + teste grátis com marca
   d'água.
2. **Revenda:** cadastro, aprovação e cobrança do revendedor.
3. **Paridade essencial no Windows:** impressão, QR pela internet com galeria do
   evento, WhatsApp/e-mail, tela inicial personalizável.
4. **Android** (começando pela FotoCabine), depois **iPad**.
5. **Extras:** GIF/boomerang, filtros, tela verde, livro de visitas, Pix na cabine.

## 6. Andamento da paridade com a referência (ordem combinada em 02/12/2026)

| # | Recurso | Situação |
|---|---|---|
| 1 | Teste grátis com marca d'água | feito |
| 2 | Impressão direta (tirinha; guia do PixelBloco) | feito |
| 3 | Envio por WhatsApp/e-mail + galeria online do evento | depende do site publicado e de armazenamento de arquivos |
| 4 | GIF e boomerang | a fazer |
| 5 | Livro de visitas em vídeo | a fazer |
| 6 | Filtros (LUT), glam (pele suave) e adereços digitais | a fazer |
| 7 | Tela verde e troca de fundo por IA | a fazer |
| 8 | Cabine espelho (assistente com áudio/vídeo) | a fazer |
| 9 | Pesquisa e termo de consentimento (LGPD) | a fazer |
| 10 | Pix na cabine | a fazer (Mercado Pago) |
| 11 | Estação de compartilhamento e controle remoto | a fazer |
| 12 | Retratos por IA | a fazer (serviço externo de IA, custo por uso) |
| 13 | Apps iPad/iPhone/Mac e Android | projeto à parte |
