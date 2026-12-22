"""Palavras comuns do português, da mais usada para a menos, para completar no teclado no ar.

Lista fixa de propósito: o que a pessoa digita nunca é guardado.
"""

from __future__ import annotations

import unicodedata

_LIST = """
que não de para com uma por mais como mas foi ele das tem seu sua ou quando muito nos já está eu
também só pelo pela até isso ela entre era depois sem mesmo aos seus quem nas me esse eles você
essa num nem suas meu às minha têm numa pelos elas qual nós lhe deles essas esses pelas este dele
tu te vocês vos lhes meus minhas teu tua nosso nossa nossos nossas dela delas esta estes estas
aquele aquela aqueles aquelas isto aquilo estou estamos estão estive esteve fui fomos foram
bom boa bem dia noite tarde hoje amanhã ontem agora aqui ali lá onde porque então ainda sempre
nunca tudo todo toda todos todas nada algo alguém ninguém cada outro outra outros outras vez vezes
fazer faz feito fez fazendo faço ter tenho tinha ser sou são seria será estar ir vai vou vamos indo
vem vir venho dizer diz disse digo dar deu dou dá ver vi viu vejo saber sei sabe sabia poder pode
posso podemos podia querer quero quer queria ficar fica ficou fico falar fala falou falo achar acho
acha passar passa passou deixar deixa deixou começar começa começou levar leva levou chegar chega
chegou pensar penso pensou encontrar encontrei colocar coloca coloquei usar usa uso usando precisar
preciso precisa precisamos gostar gosto gosta gostei conseguir consigo consegue consegui trabalhar
trabalho trabalhando comprar compra comprei pagar paguei pagamento mandar manda mandei enviar envia
enviei enviado receber recebi recebeu responder resposta perguntar pergunta esperar espera aguardo
abrir abre abri fechar fecha fechei escrever escrevi ler leio lendo ouvir assistir jogar buscar
pesquisar procurar ajudar ajuda voltar volta voltei sair saiu entrar entrei entrada parar pare
obrigado obrigada olá oi tchau por favor desculpa desculpe certo certeza claro sim talvez ok beleza
abraço abraços beijo beijos parabéns feliz saudade prezado prezada atenciosamente cordialmente
senhor senhora professor professora doutor amigo amiga amigos pessoal gente pessoa pessoas homem
mulher filho filha pai mãe irmão irmã família casa carro rua cidade país mundo brasil escola
faculdade universidade aula aulas curso prova estudo estudar aluno turma livro livros projeto
empresa reunião cliente clientes equipe chefe contrato proposta relatório documento documentos
arquivo arquivos pasta planilha apresentação texto página site link senha usuário conta email
endereço telefone celular número mensagem foto fotos vídeo vídeos música filme série jogo programa
computador internet rede tela teclado sistema aplicativo código erro problema solução dúvida
questão exemplo parte lugar lado forma jeito tipo coisa coisas caso ponto grupo nome vida morte
tempo hora horas minuto minutos segundo semana semanas mês meses ano anos segunda terça quarta
quinta sexta sábado domingo janeiro fevereiro março abril maio junho julho agosto setembro outubro
novembro dezembro manhã cedo antes durante enquanto logo próximo próxima último última primeiro
primeira novo nova novos novas velho grande pequeno pequena maior menor melhor pior alto baixo
longo curto rápido lento fácil difícil simples importante necessário possível impossível igual
diferente mesmo mesma certo errado bonito bonita legal ótimo ótima excelente incrível triste
cansado pronto pronta cheio vazio aberto fechado disponível livre atual final início fim meio
centro direita esquerda cima baixo dentro fora perto longe junto sobre sob contra através além
apenas quase menos bastante demais tanto quanto dois duas três quatro cinco seis sete oito nove dez
vinte cem mil milhão real reais dinheiro preço valor barato caro desconto mercado comida almoço
jantar café água leite pão carne frango arroz feijão receita médico hospital saúde remédio dor
cabeça mão mãos olho olhos corpo coração viagem voo hotel praia chuva sol calor frio governo
política lei direito justiça segurança notícia notícias jornal história ciência pesquisa energia
desenvolvimento informação informações dados resultado resultados objetivo processo atividade
serviço serviços produto produtos qualidade quantidade mudança mudar muda melhorar melhorando
continuar continua continue terminar termina terminei acabar acabou acontecer acontece aconteceu
lembrar lembra lembrei esquecer esqueci entender entendi entende explicar explica aprender
aprendendo ensinar mostrar mostra criar cria criei montar instalar baixar salvar imprimir
marcar marcado confirmar confirmado combinar combinado cancelar cancelado avisar aviso
""".split()


def fold(word: str) -> str:
    plain = unicodedata.normalize("NFD", word.lower())
    return "".join(c for c in plain if not unicodedata.combining(c))


WORDS = tuple((fold(word), word) for word in dict.fromkeys(_LIST))


def suggest(start: str, count: int = 4) -> tuple[str, ...]:
    """Palavras que começam assim, com ou sem os acentos já digitados."""
    if not start:
        return ()
    head, typed = fold(start), start.lower()
    found = []
    for plain, word in WORDS:
        if plain.startswith(head) and word != typed:
            found.append(word)
            if len(found) == count:
                break
    if start.isupper() and len(start) > 1:
        return tuple(word.upper() for word in found)
    if start[0].isupper():
        return tuple(word[0].upper() + word[1:] for word in found)
    return tuple(found)
