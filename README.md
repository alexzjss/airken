<p align="center">
  <img src="docs/banner.png" alt="airken: controle o Windows com as mãos. O celular é o olho." width="100%">
</p>

<p align="center">
  <img alt="Windows 10 e 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-5ad4ff?style=flat-square&labelColor=0c151d">
  <img alt="Python 3.11 a 3.14" src="https://img.shields.io/badge/Python-3.11%20a%203.14-5ad4ff?style=flat-square&labelColor=0c151d">
  <a href="https://github.com/alexzjss/airken/actions/workflows/ci.yml"><img alt="Testes" src="https://img.shields.io/github/actions/workflow/status/alexzjss/airken/ci.yml?branch=main&style=flat-square&label=testes&labelColor=0c151d&color=5ad4ff"></a>
  <img alt="Sem nuvem" src="https://img.shields.io/badge/nuvem-nenhuma-5ad4ff?style=flat-square&labelColor=0c151d">
</p>

Controle o Windows com gestos da mão, usando o celular como câmera. O celular só filma: a imagem
vai pela rede local até o PC, que faz todo o reconhecimento. Nada vai para a nuvem.

![Palma aberta liga o controle; pinça clica e arrasta; dois dedos rolam; polegar no médio abre o anel; mão fechada pega a janela](docs/gestos.png)

Feito para dois momentos em que esticar a mão até o mouse atrapalha:

- **Relaxado, longe da mesa:** vídeos, navegação, leitura e música.
- **Ao lado do teclado:** trocar de janela, rolar e pausar com um gesto rápido, sem disparar
  enquanto você digita.

> Versão inicial. Ainda precisa de validação com celulares e PCs reais; veja [Limites](#limites).

## Começar

Você precisa de Windows 10 ou 11 (64 bits) e um Android ou iPhone na mesma rede Wi-Fi.

1. Baixe e abra o
   [instalador](https://github.com/alexzjss/airken/releases/latest/download/airken-instalador.exe). Ele
   não tem assinatura paga, então o Windows pode avisar: *Mais informações → Executar assim mesmo*. Se
   preferir rodar pelo código, veja [Desenvolvimento](#desenvolvimento).
2. O airken abre sozinho. Se o Firewall do Windows perguntar, permita em **redes privadas**.
3. Leia o QR code com a câmera do celular e abra o link. O navegador avisa sobre o certificado,
   porque ele é criado no seu próprio PC. No Safari: *Mostrar detalhes → visitar este site*.
   No Chrome: *Avançado → continuar*.
4. Toque em **Começar**, permita a câmera e apoie o celular de frente para você, em pé ou deitado,
   com a mão inteira visível.
5. Siga o passo a passo no PC. Ele pergunta o que vai levar o cursor: **olhos e braços** ou **a mão**.
   Com os olhos, mostra onde pôr o celular, calibra em um minuto e ensina cada jeito de clicar, levar
   janelas e rolar. Com a mão, confere luz e distância e aprende a sua pinça em cerca de 20 segundos.
   Nada mexe no Windows enquanto você pratica.
6. Ligue o **Controle**.

Com a mão, você também escolhe um conjunto de gestos: **Essencial**, **Sofá**, **Mesa** ou **Completo**.
Dá para pular e refazer quando quiser, em **Ajustes**.

O celular é pareado uma vez só: crie um atalho da página na tela inicial e, nas próximas vezes, basta
tocar nele. O QR code só volta a ser preciso se o endereço do PC na rede mudar (reservar o IP no
roteador evita isso). O navegador pode repetir de tempos em tempos o aviso do certificado.

Em **Ajustes → No dia a dia**, o airken pode iniciar com o Windows e
ligar o controle quando o celular conectar.

**F8 para tudo na hora.** O controle começa desligado, a menos que você peça o contrário nos ajustes,
e se desliga se o celular cair.

**Atualizar.** Quando sai uma versão nova, o painel avisa, mostra o que mudou e instala com um clique. O
arquivo baixado é conferido antes de abrir. Seus gestos e ajustes ficam.

**Ele aprende com você.** Cliques refeitos, petelecos desfeitos e anéis abertos à toa ajustam o controle
aos poucos. Cada mudança aparece em **Ajustes → Precisão**, com um botão para desfazer.

## Gestos

Em **Meus gestos** cada um tem um cartão com a mão animada, a chave para desligar e, nas poses livres, a
ação à sua escolha. Se dois fizerem o mesmo ou usarem poses iguais, o cartão avisa.

![A tela de gestos, com um cartão animado para cada um](docs/meus-gestos.png)

| Gesto | Ação |
|---|---|
| Palma aberta por 0,5 s | Ativa o cursor |
| Mover a mão | Leva o cursor: 20 cm de mão são a tela inteira, e os botões o atraem |
| Peteleco curto | Pula para o próximo botão daquele lado |
| Polegar na lateral do indicador | Cursor fino, com lupa |
| Pinça polegar + indicador | Clica e arrasta; na borda de uma janela, redimensiona |
| Toque de polegar no médio, com os dedos esticados | Botão direito |
| **Segurar polegar e médio** | Abre o [anel](#anel) em volta do cursor |
| Dois dedos esticados e juntos | Rola, com embalo; separe os dedos para voltar a apontar |
| Fechar a mão de uma vez | Agarra e move a janela |
| Levar a janela até uma borda ou canto e soltar | Encaixa onde a prévia mostra; esperar na borda leva ao outro monitor |
| Lançar para cima / baixo | Maximiza / minimiza |
| Lançar para os lados | Encaixa em metade da tela |
| Segurar no canto superior direito por 1 s | Fecha a janela (o app ainda pode pedir para salvar) |
| Palma varrendo para os lados / cima / baixo | Troca de janela / todas as janelas / área de trabalho |
| Palma parada por 1 s | Toca ou pausa |
| Balançar a mão três vezes, em até 8 s | Desfaz a última troca de aba ou janela, a aba fechada ou a janela movida |
| Virar o rosto para fora da tela | Pausa o controle |
| Baixar a mão para fora da imagem | Desativa; o cursor fica onde estava |

**Sim e não.** Polegar para cima ou para baixo, segurado, responde às perguntas do airken, às caixas
OK/Cancelar do Windows e às sugestões do próximo passo. Com uma pergunta do airken na tela, acenar com a
cabeça também vale.

Com as duas mãos (com o celular deitado há mais espaço para elas):

| Gesto | Ação |
|---|---|
| Mãos fechadas juntas, abrindo os braços para cima | Abre todas as janelas no ar |
| Mãos abertas, recolhendo para baixo e fechando | Guarda as janelas; sem elas no ar, mostra a área de trabalho |
| Moldura com indicadores e polegares, parada | Captura aquela parte da tela, pronta para colar |
| Janela no punho e a outra mão se fecha | Divide a tela com a janela de trás; mover as mãos muda a divisão |
| Apontar para os dedos da outra palma aberta | Cinco ações do programa, uma por dedo; a pinça escolhe |
| Dois punhos / duas pinças juntos, afastando | Redimensiona a janela (bem longe, tela cheia; juntos, minimiza) / dá zoom |
| Palma aberta parada, girando | Volume do que estiver tocando |
| Palma aberta parada, inclinando | Rola a página |

### Olhos como cursor

Só os olhos levam o cursor; a mão não move nada e nem precisa estar erguida. Em **Ajustes → Calibrar o
olhar**, um guia ajuda a pôr o celular no lugar e você segue um ponto por um minuto. Depois:

1. **Olhe.** O botão mais provável acende.
2. **Confirme**, do jeito que preferir:
   - junte polegar e indicador, ou feche e abra a mão, em qualquer lugar que a câmera veja;
   - continue olhando: um anel se fecha e clica (só em botões, para ler um link não o abrir);
   - feche os olhos por meio segundo;
   - diga "clica", com os comandos falados ligados.
3. **Na dúvida, olhe de novo.** Se há vizinhos perto demais, a região cresce ou os candidatos viram cartões
   separados. Olhe para o certo e confirme, ou diga o número, ou mostre de um a quatro dedos. Olhar para
   fora dos cartões desiste.

Um giro pequeno da cabeça empurra o ponto quando ele para ao lado. Dois toques seguidos dão um clique duplo,
e polegar com o dedo médio é o botão direito.

| Gesto | Ação |
|---|---|
| Fechar a mão, olhar para um lado da tela, abrir | Leva a janela para aquela metade; no meio, tela cheia |
| Palma aberta parada, inclinando | Rola a página; mais inclinada, mais rápido |
| Varrer com um braço | Próxima janela, aba, foto ou slide, ou a anterior. Repetir continua |
| Varrer com os dois braços para o mesmo lado | Leva a janela para aquela metade da tela |
| Mão fechada que sobe e se abre | Tela cheia na janela para onde você olha |
| Mão aberta que desce e se fecha | Minimiza essa janela |
| Mãos fechadas juntas, abrindo os braços | Todas as janelas no ar |
| Mãos abertas, recolhendo e fechando | Guarda; de novo, área de trabalho |
| Braços cruzados | Pausa e retoma |

Usar o teclado ou o mouse de verdade suspende o olhar na hora. Anel de menus, desenho no ar, poses e
petelecos dependem da mão como cursor e ficam de fora deste modo.

Uma câmera comum lê o olhar com erro de alguns centímetros. O que mais ajuda é o celular logo abaixo do
meio da tela, reto para o rosto, a 40 a 60 cm, com luz na frente. Ao ligar o controle, três pontos em cinco
segundos corrigem o que saiu do lugar. Tudo isso se liga e desliga em **Ajustes → Olhar**.

Em **Ajustes → Mover-se pela tela** também dá para usar um foco que salta de botão em botão ou empurrar o
cursor como num touchpad. Ligando **Rosto leva o foco**, virar o rosto para um lado da tela leva o cursor
para lá.

Alguns mudam conforme o aplicativo em primeiro plano:

| Onde | Gesto | Ação |
|---|---|---|
| Vídeo em tela cheia | Dois dedos para cima / baixo | Volume |
| Vídeo em tela cheia | Dois dedos para os lados | Avança ou volta |
| Navegador | Peteleco de dois dedos para os lados | Página anterior ou seguinte |
| Navegador | Palma aberta varrendo para os lados | Troca de aba |
| Navegador | Palma aberta empurrando / puxando | Avança uma tela / fecha a aba |
| Visualizador de fotos | Palma aberta varrendo para os lados | Passa as fotos |
| Apresentação | Peteleco de dois dedos para os lados | Troca de slide |
| Campo de texto | Palma parada por 1 s | Ditado do Windows (precisa de microfone no PC) |

**Formulários.** Numa página com campos, polegar para cima vai ao próximo e para baixo volta. Chegando ao
botão, o polegar para cima o aperta. Palma parada dita, e o teclado no ar continua aberto entre os campos.

**Mesa em volta da tela.** Vire o rosto para a esquerda, a direita ou o alto e mostre a palma: empurrar
deixa ali a janela em uso, ou o que estiver na sua mão; puxar traz de volta.

### Do seu jeito

- **Ensinar um gesto.** Mostre uma pose três vezes, dê um nome e escolha a ação: uma das prontas, um
  programa, um atalho de teclado ou uma rotina. Se ela parecer com um gesto que já existe, o airken avisa
  e pede outra. Cabem 12.
- **Por programa.** Em **Meus gestos**, escolha o programa no alto à direita e mude o que cada pose faz
  só nele.

![Editor do anel: oito lugares e a lista de ações para arrastar](docs/personalizar.png)

Em **Personalizar** ficam as outras escolhas:

- **Aparência.** Cor de destaque, tamanho dos menus e avisos, quanto o fundo cobre e quanta animação. A
  prévia muda junto.
- **Anel.** Arraste uma ação para uma das oito direções, troque duas de lugar ou deixe uma vazia. O que
  você não mexe continua automático.
- **Macros.** Um gesto faz uma sequência: abrir um programa, esperar, digitar, apertar atalhos. Monte em
  lista ou aperte **Gravar** e faça uma vez. Cliques do mouse não entram, porque os lugares mudam. F8, ou
  chamar a macro de novo, interrompe.

### Conforto

Em **Personalizar → Conforto**. Tudo aqui vem desligado.

- **Teste rápido.** Em 15 segundos o airken mede tremor, alcance e força da pinça e escolhe os ajustes: movimento menor, mais firmeza e toque leve. Um clique desfaz.
- **Uma mão só.** O teste também escolhe a mão que controla. Os mesmos ajustes servem para usar sentado longe.
- **Cabeça como cursor.** Vire o rosto para mover. Clique piscando por meio segundo ou com a mão; a boca aberta é o botão direito. Olhos fechados por mais de um segundo param e retomam. Mexer no mouse tem prioridade.
- **Celular como controle.** Na página do celular, **Usar como mouse e teclado** abre um touchpad com teclas, texto e mídia, mesmo com a câmera parada. **F8** interrompe.
- **Mais de uma pessoa.** O airken segue só quem ligou o controle. Para passar a vez, os dois mostram a palma por um segundo.

A cabeça e as pessoas são lidas só pela posição, dentro do PC: nada de reconhecimento facial, nada gravado. O texto digitado no celular vai direto para o programa em uso e não é guardado. Só celulares pareados pelo QR code conseguem controlar.

### Cola, jogos e uso

- **Cola na tela.** Segure o anel sem escolher e o airken mostra, com mãos animadas, o que dá para fazer naquele programa. Mova a mão para voltar ao anel; solte para fechar. Também sai pela voz ("o que eu posso fazer") ou por uma pose que você escolher.
- **Jogos de treino.** Alvos, Petelecos e Encaixe, um minuto cada, em **Personalizar → Treino e uso**. Alvos também ajusta velocidade, firmeza e toque do cursor, diz por quê e desfaz com um clique.
- **Diário de falhas.** Os gestos que você precisou repetir ou desfazer na semana, com o ajuste ao lado. Também são só quantidades.
- **Seu uso.** Tempo de controle por dia, os gestos mais usados e os que você ainda não experimentou. São só quantidades, guardadas neste PC por 90 dias: nenhum programa, texto ou horário. Dá para desligar e apagar.

### Teclado no ar

Com um campo de texto em foco, está em **Ações → Teclado**; também pode ser a ação de uma pose. Pinça
digita, polegar no médio apaga, mão fechada fecha. O acento entra depois da letra e as palavras comuns
aparecem prontas em cima.

![O teclado no ar, com sugestões de palavras](docs/teclado.png)

Nada do que você digita é guardado. Em campos de senha não há sugestão nem eco, e a gravação de sessão
para enquanto o teclado está aberto.

### Apresentação

Liga sozinha com o PowerPoint ou o LibreOffice apresentando. O cursor vira um ponteiro luminoso:

- peteleco para a esquerda avança o slide, para a direita volta;
- toque de pinça amplia aquele ponto, outro toque desfaz;
- pinça segurada risca o slide, mão fechada apaga;
- segurar polegar e médio abre cronômetro, tela preta e a saída.

### Com o corpo

**Botão giratório.** Segure polegar e médio e gire a mão, como num botão de som: volume. Levar a mão
para o lado troca para brilho, zoom ou tempo do vídeo. O brilho depende de o monitor permitir.

![O mostrador do volume em 61%](docs/giro.png)

**Uma mão segura, a outra age.** A mão de apoio fica parada e muda o que a outra faz:

| Mão de apoio | A outra mão |
|---|---|
| Aberta | A pinça move a janela, de qualquer ponto dela |
| Aberta e depois fechada | Seleciona texto, sem pinçar |
| Dois dedos | Subir e descer dá zoom |

Tanto faz qual você ergueu primeiro: a que fica parada apoia, a que se mexe ou pinça age. Fechar as
duas quase juntas é outro gesto: dois punhos se afastando redimensionam a janela, duas pinças dão zoom.

**Junto do teclado.** Com a mão apoiada na mesa, sem erguer a palma, dois toques do polegar num dedo
valem um atalho: indicador toca ou pausa, médio volta à janela anterior, anelar tira o som. A câmera
precisa enxergar os dedos.

**Olhar escolhe a janela.** Com duas janelas lado a lado, virar o rosto leva o teclado para a de lá.
Vale com as mãos livres e nunca no meio da digitação. O que conta é a cabeça, não os olhos.

As três poses livres vêm assim: três dedos (pegar), indicador e mínimo (desenhar) e só o mínimo (painel rápido). Outros gestos de duas mãos e de braços
vêm desligados.

### Anel

![O anel aberto em volta do cursor, com o programa Música escolhido](docs/anel.png)

Segure polegar e médio, leve a mão uns 3 cm na direção do que quer e solte. Cada coisa fica sempre no
mesmo lugar, então com o tempo a mão vai sem olhar.

| Direção | O que faz |
|---|---|
| Cima, soltando logo | Volta para a janela anterior |
| Cima, esperando | Mostra as janelas abertas |
| Baixo | Ações: copiar, colar, objetos, botões numerados, arranjos de janelas, volume e música |
| Esquerda | Fala um comando (ou abre o ditado do Windows, se a voz estiver desligada) |
| Direita e diagonais | Os programas que você mais usa |

![As janelas abertas em cartões, com a imagem de cada uma](docs/janelas.png)

Soltar no meio deixa o anel aberto para escolher com calma. Fechar a mão ou puxá-la para si cancela.

### Objetos

![A bandeja embaixo da tela, com um texto na mão, um papel, um arquivo e um link](docs/bandeja.png)

**Pegar e jogar.** Selecione um texto, uma imagem ou um arquivo e estique três dedos, sem o mínimo: ele
fica na sua mão. O original nunca é apagado.

| Com algo na mão | O que faz |
|---|---|
| Três dedos de novo | Solta onde está o cursor |
| Peteleco para um lado | Joga na janela ou no monitor daquele lado |
| Peteleco para cima | Manda para o celular |
| Peteleco para baixo | Só guarda na bandeja |

A bandeja guarda as últimas coisas pegas e recebidas: abra pelo anel (Ações → Objetos → Bandeja) e escolha
para colar.

**Trocar com o celular.** Na página do airken, **Texto**, **Arquivo** e **Papel** mandam para o PC, e o que
você jogou para cima aparece em **Do PC**. Arquivos ficam em `Downloads\airken` e nunca se abrem sozinhos.

**Mostrar para a câmera.** Diga "escaneia isso" ou use o anel (Ações → Objetos → Mostrar à câmera) e segure
um papel, uma página ou um QR code diante do celular. Ele chega recortado, reto e sem sombra, pronto para
colar; do QR code vem o texto. Para letra miúda, o botão **Papel** da página usa a foto inteira.

**Desenhar na tela.** Indicador e mínimo esticados. A pinça risca por cima de tudo, polegar no médio desfaz
o último risco, a mão fechada apaga e o mesmo gesto, ou segurar polegar e médio, sai.

### No ar

Telas inteiras, em **Anel → Ações → Objetos** ou pela voz. Fechar a mão sai de qualquer uma.

![A central, com janelas, relógio, música, volume, lembretes, estado do PC e bandeja](docs/central.png)

**Central completa.** Tudo num lugar: abra uma janela, troque a música, arraste a barra do volume.

![Janelas como cartões soltos no espaço](docs/espaco.png)

**Folhear uma pasta.** Os arquivos da pasta aberta no Explorador ou, sem ele, de Downloads, do mais novo ao
mais velho. Varrer passa, puxar abre, e a pinça joga para uma pasta de cada lado ou para a Lixeira. Nada
muda de lugar até você fechar a mão; balançar a mão desfaz o último, e **F8** sai sem mexer em nada.

**Janelas no espaço.** A pinça pega um cartão, e o que você faz com ele acontece com a janela.

| Gesto | O que faz |
|---|---|
| Toque de pinça | Traz a janela para a frente |
| Jogar para um lado | Manda ao monitor de lá; sem outro monitor, encaixa em metade da tela |
| Jogar para cima ou para baixo | Tela cheia ou minimiza |
| Levar devagar até uma borda | Encaixa onde a prévia mostra |
| Soltar sobre outra | Empilha: a pilha anda junta. Duas pinças se afastando a desfazem |
| Duas pinças | Aumentam e giram o cartão. Muito grande vira tela cheia; muito pequeno minimiza |

![Um objeto desmontado no visualizador](docs/visualizador.png)

**Ver em 3D.** Selecione um arquivo STL, OBJ ou uma imagem. Sem nada selecionado, abre um exemplo. A pinça
gira, duas pinças aproximam, dois punhos se afastando desmontam. Cada peça solta do arquivo se separa.

### Assistente

- **Percebe se você saiu.** Dez segundos sem ninguém na câmera pausam a mídia; dois minutos bloqueiam o
  PC, com um aviso 15 s antes. Na volta, você entra com a senha e o que tocava continua. Se a câmera
  estava no escuro ou mal apontada, ele não faz nada.
- **Painel rápido.** Só o mínimo esticado mostra hora, música, bateria, timers e lembretes por alguns
  segundos. Dois toques do polegar no mínimo, com a mão na mesa, fazem o mesmo.
- **Rotinas.** Deixe os programas, as janelas e o volume como quer e guarde com um nome em
  **Recursos → Rotinas**. Depois, um toque ali, no anel (Ações → Arranjos) ou a frase "modo estudo" refaz
  tudo: abre o que falta, encaixa cada janela, minimiza o resto e volta o som e o Não perturbe.
- **Próximo passo.** Quando um download termina ou uma mídia ficou pausada, um cartão no canto oferece
  abrir ou continuar. O airken olha só os nomes e tamanhos na pasta Downloads. Programas nunca são
  abertos assim: ele mostra a pasta.
- **Sequências.** Se você repete as mesmas ações na mesma ordem, ele propõe juntá-las numa macro.
- **Conversas.** Mãos que não param e não comandam nada pausam o controle; a palma parada retoma.
- **Descanso.** Um aviso discreto depois de 50 minutos sentado ou de cinco minutos curvado.

<img src="docs/painel.png" width="340" alt="O painel rápido com hora, timer, lembrete, música e bateria">

### Voz

Opcional, desligada por padrão. Usa o [Flyboard](https://github.com/alexzjss/flyboard) instalado no
mesmo PC e o microfone do PC; a fala é reconhecida ali mesmo.

1. Deixe a pasta `flyboard` ao lado da pasta do airken e rode `scripts\install_windows.ps1` dentro dela.
2. No airken, ligue **Recursos → Voz → Comandos falados**. Não abra o app do Flyboard ao mesmo tempo.
3. Segure polegar e médio, vá para a esquerda, fale e solte.

- **Janelas:** "abre o Spotify", "fecha isso", "joga essa janela pra direita", "outra tela". "Isso" é o
  que está sob o cursor.
- **Botões:** "clica aqui", "mostra os botões" e depois só o número.
- **Som:** "volume em trinta", "pausa a música".
- **Tempo:** "timer de dez minutos", "me lembra às 15h30 de ligar para a Ana", "quanto falta",
  "cancela o timer", "que horas são".
- **Rotinas:** "ensina a rotina estudo", arrume a tela e diga "pronto". Depois, "modo estudo".
- **Objetos:** "pega isso", "solta aqui", "manda pro celular", "mostra a bandeja", "escaneia isso",
  "desenha na tela", "apaga o desenho".
- **No ar:** "abre a central", "janelas no espaço", "ver em 3D".
- **Macros:** "roda" e o nome dela.
- **Silêncio:** "não perturbe", "para de falar", "bloqueia o PC".
- **Texto:** "escreve bom dia" ou "ditar". Para corrigir: "troca terça por quinta" ou "apaga isso".
  "Terminei" encerra.
- **O resto**, como "clica em Próximo" ou "preencha Nome com Ana", vai para o Flyboard. Se ele pedir
  confirmação para enviar ou apagar algo, segure a pinça por meio segundo para aprovar.

### O que o airken lê do Windows

- Qual programa está na frente e se há um campo de texto ou de senha em foco.
- Posição e tipo dos botões. Quando o programa não informa, eles são procurados na imagem da tela,
  que fica na memória só durante a busca.
- Nomes de programas e títulos de janelas, para mostrar no anel e reconhecer na fala.
- Os nomes dos arquivos e as imagens da pasta que você manda folhear, só enquanto ela está na tela.
- O título da música que toca, só para o painel rápido.
- Os lembretes que você cria ficam em `reminders.json`, no PC, e são apagados quando tocam.
- Com os olhos como cursor, `eyes.json` guarda no PC as medidas da calibração: posição da íris, abertura dos
  olhos e ângulo da cabeça, em números. Nenhuma imagem. Uma sessão gravada também leva essas medidas.
- A imagem da tela, só enquanto a segunda olhada a mostra ampliada. Fica na memória e some em seguida.
- Se há alguém diante da câmera, sem guardar imagem nem saber quem é.
- A imagem das janelas abertas, só enquanto a troca de janelas, a central ou o espaço estão na tela.
- Quanto do processador, da memória e do disco está em uso, só com a central aberta.
- As teclas que você aperta, só enquanto grava uma macro, e nunca em campo de senha.
- O que você copia, só quando você pede para pegar ou mandar. A bandeja fica na memória e some ao fechar.

Nada disso sai do PC, a não ser o que você mesmo manda para o seu celular, pela rede local. O airken só
fala com a internet para baixar o modelo que reconhece mãos e para perguntar ao GitHub se há versão nova,
sem mandar nada sobre você; a pergunta se desliga em **Ajustes**. No disco ficam números e nomes de
programas, sem títulos de janela. Texto, só o dos lembretes e o que você puser numa macro:

- os programas mais usados e os arranjos salvos (`menus.json`);
- em que ponto da janela de cada programa você costuma clicar, para a mira preferir esses lugares
  (`places.json`);
- como você pinça, se o cursor passa do ponto e o que você desfaz, para ajustar o controle
  (`habit.json`);
- que programa ficou em cada lado da mesa (`around.json`);
- quais dicas de gesto já foram aprendidas (`hints.json`);
- os gestos que você ensinou, como medidas da mão, e o que cada um faz em cada programa, os lugares do anel e as macros
  (`mine.json`). O texto de uma macro fica sem proteção: não ponha senhas.

Tudo isso se desliga em **Recursos** e **Ajustes**. Para esquecer, feche o airken e apague os arquivos em
`%LOCALAPPDATA%\airken`.

## Gravar uma sessão

Se algo falhar, clique em **Gravar sessão**, use o PC e aperte **F9** quando der errado. O arquivo
fica em `%LOCALAPPDATA%\airken\sessions` e guarda só os pontos da mão, do rosto e do corpo, os
comandos e, em cada clique, a posição e o tipo do elemento atingido (botão, link): nenhuma imagem,
fala, texto ou nome de janela. Para analisar:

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

Sem mão à vista por alguns segundos, o airken descansa: olha umas 12 vezes por segundo e pede ao celular
que mande menos vídeo. Num teste, o uso do processador caiu de 98% para 22% de um núcleo. Ele volta ao
normal na primeira imagem com uma mão.

## Limites

- Fechar o punho devagar pode dar um clique antes de agarrar a janela: feche de uma vez.
- Programas abertos como administrador ignoram os gestos: o Windows bloqueia a entrada vinda de um
  programa comum.
- O ímã depende de o programa informar onde estão os botões; em jogos e alguns apps ele não atua. Os
  petelecos e as etiquetas ainda funcionam ali, pela imagem, com menos precisão: dois botões colados
  podem contar como um.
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
                                  ├─ stage     anel, petelecos, etiquetas, encaixes, desenho, telas inteiras
                                  └─ output    120 Hz: predição, embalo e ímã
                                       └─ desktop  comandos → Win32
```

`voice` abre o Flyboard em um processo separado e `assistant.py` decide quem atende cada pedido.

Os módulos em `src/airken` não importam uns aos outros: conversam pelos tipos de `types.py`, e só
`pipeline.py`, `assistant.py` e `app.py` os conectam. Configuração, certificado, modelo e log ficam em
`%LOCALAPPDATA%\airken`.

## Desenvolvimento

Com o [Python 3.12](https://www.python.org/downloads/) instalado, `instalar.bat` prepara a pasta,
`iniciar.bat` abre e `atualizar.bat` busca a versão mais nova.

```powershell
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check
```

Para publicar uma versão, mude o número em `src/airken/__init__.py` e escreva o que mudou em
`NOVIDADES.md`: o GitHub monta o instalador, confere se ele abre e publica.
