# airken

Controle o Windows com gestos da mão, usando o celular como câmera. O celular só filma: a imagem
vai pela rede local até o PC, que faz todo o reconhecimento. Nada vai para a nuvem.

Feito para dois momentos em que esticar a mão até o mouse atrapalha:

- **Relaxado, longe da mesa:** vídeos, navegação, leitura e música.
- **Ao lado do teclado:** trocar de janela, rolar e pausar com um gesto rápido, sem disparar
  enquanto você digita.

> Versão inicial. Ainda precisa de validação com celulares e PCs reais; veja [Limites](#limites).

## Começar

Você precisa de Windows 10 ou 11 (64 bits), [Python 3.12](https://www.python.org/downloads/) e um
Android ou iPhone na mesma rede Wi-Fi.

1. Rode `instalar.bat` (só na primeira vez; precisa de internet).
2. Rode `iniciar.bat`. Se o Firewall do Windows perguntar, permita o Python em **redes privadas**.
3. Leia o QR code com a câmera do celular e abra o link. O navegador avisa sobre o certificado,
   porque ele é criado no seu próprio PC. No Safari: *Mostrar detalhes → visitar este site*.
   No Chrome: *Avançado → continuar*.
4. Toque em **Começar**, permita a câmera e apoie o celular de frente para você, em pé ou deitado,
   com a mão inteira visível.
5. No PC, clique em **Treinar meus gestos**. Leva cerca de 20 segundos e deixa o clique bem mais
   fácil.
6. Ligue o **Controle**.

O celular é pareado uma vez só: crie um atalho da página na tela inicial e, nas próximas vezes, basta
tocar nele. O QR code só volta a ser preciso se o endereço do PC na rede mudar (reservar o IP no
roteador evita isso). O navegador pode repetir de tempos em tempos o aviso do certificado.

Em **Ajustes → No dia a dia**, o airken pode iniciar com o Windows e
ligar o controle quando o celular conectar.

**F8 para tudo na hora.** O controle começa desligado, a menos que você peça o contrário nos ajustes,
e se desliga se o celular cair. Para atualizar, rode `atualizar.bat`.

## Gestos

| Gesto | Ação |
|---|---|
| Palma aberta por 0,5 s | Ativa o cursor |
| Mão relaxada | Empurra o cursor, como o dedo num touchpad: não há zona nem posição certa |
| Pinça polegar + indicador | Clica e arrasta; na borda de uma janela, redimensiona |
| Polegar no médio, com indicador e médio esticados | Botão direito |
| Dois dedos esticados e juntos | Rola, com embalo; separe os dedos para voltar a apontar |
| Fechar a mão de uma vez | Agarra e move a janela |
| Lançar para cima / baixo | Maximiza / minimiza |
| Lançar para os lados | Encaixa em metade da tela |
| Segurar no canto superior direito por 1 s | Fecha a janela (o app ainda pode pedir para salvar) |
| Palma varrendo para os lados / cima / baixo | Troca de janela / todas as janelas / área de trabalho |
| Palma parada por 1 s | Toca ou pausa |
| Virar o rosto para fora da tela | Pausa o controle |
| Baixar a mão para fora da imagem | Desativa; o cursor fica onde estava |

Alguns mudam conforme o aplicativo em primeiro plano:

| Onde | Gesto | Ação |
|---|---|---|
| Vídeo em tela cheia | Dois dedos para cima / baixo | Volume |
| Vídeo em tela cheia | Dois dedos para os lados | Avança ou volta |
| Navegador | Peteleco de dois dedos para os lados | Página anterior ou seguinte |
| Apresentação | Peteleco de dois dedos para os lados | Troca de slide |
| Campo de texto | Palma parada por 1 s | Ditado do Windows (precisa de microfone no PC) |

Para isso o airken olha só qual programa está na frente e se há um campo de texto em foco. Ele não lê
títulos, textos nem endereços. Gestos de duas mãos e de corpo existem como extras, em **Ajustes**.

## Gravar uma sessão

Se algo falhar, clique em **Gravar sessão**, use o PC e aperte **F9** quando der errado. O arquivo
fica em `%LOCALAPPDATA%\airken\sessions` e guarda só os pontos da mão, do rosto e do corpo, os
comandos e, em cada clique, a posição e o tipo do elemento atingido (botão, link): nenhuma imagem,
texto ou nome de janela. Para analisar:

```powershell
.venv\Scripts\python -m airken.replay caminho\da\sessao.jsonl.gz
```

## Latência

**Testar latência** pisca a tela enquanto o celular a filma e mede o caminho inteiro: tela, câmera,
rede e decodificação. Como tudo é medido no relógio do PC, não há sincronização para errar. Some a
isso o *atraso no PC* mostrado no painel.

Se estiver lento: use Wi-Fi de 5 GHz, aproxime o celular do roteador, melhore a iluminação (pouca
luz faz a câmera reduzir os quadros por segundo) e confira se o processador mostrado é **GPU**.

```powershell
.venv\Scripts\python -m airken.vision.bench
```

## Limites

- Fechar o punho devagar pode dar um clique antes de agarrar a janela: feche de uma vez.
- Programas abertos como administrador ignoram os gestos: o Windows bloqueia a entrada vinda de um
  programa comum.
- O ímã depende de o programa informar onde estão os botões; em jogos e alguns apps ele não atua.
- O iPhone pode entregar menos de 60 quadros por segundo pelo navegador.
- A página precisa ficar aberta no celular, com a tela ligada.

## Como funciona

```text
celular (navegador) ──WebRTC──► capture ─► FrameSlot (só o quadro mais novo)
                                                │
            ui ◄── snapshot ── pipeline ◄───────┘
                                  ├─ vision    MediaPipe: 21 pontos da mão
                                  ├─ gestures  pontos → cursor, clique, rolagem, janela
                                  ├─ big       palma, cabeça, duas mãos, corpo
                                  ├─ context   mesmo gesto, ação conforme o aplicativo
                                  └─ output    120 Hz: predição, embalo e ímã
                                       └─ desktop  comandos → Win32
```

Os módulos em `src/airken` não importam uns aos outros: conversam pelos tipos de `types.py`, e só
`pipeline.py` e `app.py` os conectam. Configuração, certificado, modelo e log ficam em
`%LOCALAPPDATA%\airken`.

## Desenvolvimento

```powershell
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check
```
