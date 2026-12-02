"""
Textos das páginas de produto. Só entra aqui o que o programa REALMENTE faz
hoje - ao criar um recurso novo, acrescente; não anuncie o que não existe.
"""

PRODUCTS = {
    "giro360": {
        "slug": "giro360",
        "name": "Giro360",
        "package": "360",
        "color": "#8b5cf6",
        "color2": "#ec4899",
        "icon": "site/img/giro360.png",
        "tagline": "Cabine giratória 360°",
        "headline": "Vídeos 360° prontos pra festa, em segundos",
        "summary": "O braço gira, o Giro360 grava, aplica câmera lenta e música e entrega um QR code "
                   "pro convidado baixar o vídeo.",
        "features": [
            ("Câmera lenta e acelerada", "Defina trechos mais rápidos e mais lentos ao longo do vídeo."),
            ("Música do evento", "Escolha a trilha de fundo que entra em todos os vídeos."),
            ("Moldura e formato", "Templates de vídeo 9:16, 16:9, 1:1 ou próprio, com logo, textos e imagens."),
            ("GoPro por Wi-Fi", "Grava com a GoPro conectada ao notebook pela rede sem fio."),
            ("Motor do braço", "Controle por porta serial ou use o controlador do seu equipamento."),
            ("QR code na hora", "O convidado baixa o vídeo pelo celular conectado à rede do evento."),
        ],
        "needs": ["Notebook com Windows 10 ou 11", "GoPro (ou câmera compatível) e braço giratório",
                  "Rede Wi-Fi do evento para o QR code", "Internet para validar a licença"],
    },
    "fotocabine": {
        "slug": "fotocabine",
        "name": "FotoCabine",
        "package": "photobooth",
        "color": "#ff7a1a",
        "color2": "#ff1a6c",
        "icon": "site/img/fotocabine.png",
        "tagline": "Cabine de fotos, GIF e boomerang",
        "headline": "Tirinhas, GIFs e boomerangs com a cara do evento",
        "summary": "Contagem na tela, fotos em sequência e a tirinha montada no seu layout, impressa na "
                   "hora e pronta pra baixar por QR code. Também faz GIF animado e boomerang.",
        "features": [
            ("Editor de layout", "Crie a arte da tirinha: quadros de foto, imagens, textos e formas."),
            ("Vários papéis", "4x6, 2x6, 5x7, 6x8 ou tamanho próprio, em 300 dpi."),
            ("Eventos", "Cada evento com o seu template e o seu nome na tela."),
            ("GIF e boomerang", "GIF com fotos em sequência e boomerang que vai e volta, em loop."),
            ("Impressão direta", "Imprime a tirinha sozinha ao final, na impressora e no número de cópias escolhidos."),
            ("Contagem animada", "Contagem grande, aviso de qual foto é e flash na hora do clique."),
            ("Câmeras", "Webcam, GoPro ou DSLR compatível com o gphoto2."),
            ("QR code na hora", "O convidado baixa a tirinha pelo celular conectado à rede do evento."),
        ],
        "needs": ["Notebook ou PC com Windows 10 ou 11", "Webcam, GoPro ou câmera compatível",
                  "Impressora (opcional), configurada no Windows", "Rede Wi-Fi do evento para o QR code",
                  "Internet para validar a licença"],
    },
    "pixelbloco": {
        "slug": "pixelbloco",
        "name": "PixelBloco",
        "package": "mosaic",
        "color": "#14b8a6",
        "color2": "#3b5bea",
        "icon": "site/img/pixelbloco.png",
        "tagline": "Seu retrato em blocos de montar",
        "headline": "A foto do convidado vira um mosaico pra montar",
        "summary": "O PixelBloco fotografa, converte em peças 1x1 usando as cores que você tem em estoque "
                   "e gera o guia de montagem em PDF.",
        "features": [
            ("Quatro tamanhos", "32x32, 48x48, 64x64 ou 96x96 peças."),
            ("Suas cores", "Ligue só as cores que você tem; a conversão usa apenas elas."),
            ("Controle de estoque", "Informe a quantidade por cor; o sistema avisa se faltar e dá baixa."),
            ("Guia de montagem", "PDF com a lista de peças, mapa das seções e cada ponto numerado, "
                                 "com impressão automática."),
            ("Enquadramento", "Guia na tela e aproximação automática quando um rosto é detectado."),
            ("Estilos prontos", "Colorido, retrato em tons de cinza ou sépia."),
        ],
        "needs": ["Notebook ou PC com Windows 10 ou 11", "Webcam, GoPro ou câmera compatível",
                  "Peças 1x1 e placas de base (não acompanham o programa)", "Internet para validar a licença"],
    },
}

ORDER = ["giro360", "fotocabine", "pixelbloco"]


def all_products():
    return [PRODUCTS[slug] for slug in ORDER]
