<p align="center"><img src="Octoreach LOGO OFICIAL MARY CABRAL_sem_fundo.png" alt="OctoReach" width="400"></p>
# OctoReach

Um programa para Windows que organiza o seu trabalho no LinkedIn: capturar pessoas, filtrar quem vale a pena, conectar, acompanhar as conexões e mandar mensagem em massa — tudo salvo num banco de dados local, no seu computador.

Ele serve para quem prospecta perfis no LinkedIn: SDRs, executivos comerciais, recrutadores e qualquer pessoa que precisa encontrar, organizar e falar com muita gente por ali.

Eu montei o OctoReach para o meu próprio uso, porque eu precisava de uma forma prática de trabalhar o LinkedIn sem ficar copiando e colando link por link. Ele nasceu como um projeto para quem entendia um pouco de programação. Nesta versão, ele está pronto para quem não entende nada: baixa, dois cliques, usa. O passo a passo completo está no [TUTORIAL.md](TUTORIAL.md).

Repositório: https://github.com/LiaChaves/OctoReach-1.0V

## O que ele faz

- **Captura curtidores de um post** — cola o link do post e ele traz todo mundo que curtiu, na quantidade exata do modal de reações.
- **Captura funcionários de uma empresa** — informa a página da empresa e ele traz as pessoas que trabalham lá.
- **Extrai o perfil completo** — nome, cargo, empresa, sobre, contato, habilidades, formação, certificações e todos os empregos (atuais e anteriores).
- **Verifica as conexões** — na primeira vez puxa todas as suas conexões; depois, só confere as 5 mais recentes para ver se alguém novo conectou, sem rolar a lista inteira de novo.
- **Filtra** — por empresa (atual ou anterior) e por link do LinkedIn. Quem cai no filtro sai da lista e vai para a lixeira, de onde dá para restaurar antes de excluir de vez.
- **Conecta** — envia convites para os perfis pendentes, podendo escolher por categoria (TI, Operacional, Gestão, Comercial e outras), sempre conferindo na hora se a pessoa está nas suas listas de bloqueio.
- **Manda mensagem** — individual, primeira mensagem em massa, reforço em 7, 15 ou 30 dias, mensagem para todos com quem você já conversou, e com imagem anexada.
- **Observador** — vê todos os perfis do banco, edita qualquer um, busca, filtra por origem e grupo, e exporta em CSV ou SQL.
- **Inbox** — vê as conversas do LinkedIn em balões, como no chat, e dispara as mensagens por ali mesmo.
- **Classifica o cargo sozinho** — cada perfil ganha uma categoria (TI, Operacional, Gestão, Comercial, Financeiro, RH, Marketing, Operações, Jurídico, Liderança, Especialista) a partir do cargo e da empresa.

Tudo fica salvo num banco SQLite local (`octoreach.db`), dentro da pasta do programa. Nada vai para servidor nenhum.

## Como funciona

O OctoReach usa dois motores, cada um onde é melhor:

1. **A API Voyager** — o LinkedIn tem uma API interna, a mesma que o próprio site usa para carregar as páginas. É por ela que o programa puxa perfis, conexões e mensagens em massa. Para isso, ele usa o pacote `@florydev/linkedin-api-voyager`, do Flory Vibla (veja o agradecimento lá embaixo). O programa conversa com essa API através de uma ponte em Node (`voyager_bridge.cjs`).
2. **O Chrome, com Selenium** — para o que a API não faz: capturar curtidores (a API não tem essa função) e enviar mensagens. O programa abre o Chrome com um perfil próprio (`LinkedinUser`), e navega nas páginas do LinkedIn por ele.

O programa é um executável Windows (`.exe`) de cerca de 40 MB, gerado com PyInstaller. O código é Python, com interface em CustomTkinter.

## Segurança — como eu uso

Quero ser direta sobre isso, porque é o que mais me perguntam:

- **Sem senha.** O programa nunca pede a sua senha do LinkedIn e nunca digita senha em lugar nenhum. O login é feito por você, no Chrome que o programa abre. Ele só lê os cookies da sessão (`li_at` e `JSESSIONID`) desse Chrome, e os cookies ficam só na memória — não são gravados no banco, em arquivo, nem em log.
- **Dados no seu computador.** Perfis, mensagens e configurações ficam no SQLite local. Nada é enviado para fora.
- **Limite de 100 ações no Chrome por 24 horas.** O programa conta as ações que passam pelo Chrome (Selenium) e trava quando chega em 100 num período de 24 horas. As chamadas da API Voyager não entram nessa conta do programa — mas é o próprio LinkedIn que freia se o volume for muito alto, então continuo usando com calma.
- **Sem raspar tela à toa.** A maior parte dos dados vem pela API interna do LinkedIn, que é o caminho que o próprio site usa, em vez de ficar lendo a tela o tempo todo.

E o que eu posso dizer da minha experiência: eu uso o OctoReach desse jeito no dia a dia e **não tomei banimento**. Mas vou ser honesta: nada aqui é garantia de que o LinkedIn nunca vai pedir uma verificação na sua conta — isso depende de como cada um usa. O que eu fiz foi desenhar o programa para trabalhar do jeito mais tranquilo possível, e é assim que eu uso.

## Instalação

### Opção 1 — instalador de um arquivo só (recomendado)

Gere o instalador com:

```bash
python tools/gerar_instalador.py
```

Ele cria o arquivo `Instalar-OctoReach.bat` ao lado da pasta do projeto. Dê dois cliques nele: ele cria a pasta `OctoReach` ao lado dele, extrai o programa, cria a pasta do Chrome (`LinkedinUser`), instala as dependências e gera o `OctoReach.exe`. A primeira vez demora alguns minutos. No meio, o instalador pede para apertar uma tecla uma vez — é normal, aperta Enter que ele continua.

Pré-requisito: **Python 3.13 instalado** no computador, com a opção "Add Python to PATH" marcada na instalação.

### Opção 2 — a partir do código

Pré-requisitos: Google Chrome instalado, Node.js LTS e Python 3.13.

```bash
python -m venv .venv
.venv\Scripts\activate
py -3.13 -m pip install -r requirements.txt
npm install
```

Depois, para gerar o executável:

```bash
.\build_dist.bat
```

O `.exe` fica em `dist\OctoReach.exe`. Para conferir se está tudo certo antes de abrir:

```bash
dist\OctoReach.exe --self-check
```

Tem que aparecer `SELF_CHECK_OK | VOYAGER_OK`. O resultado também fica em `dist\self_check.txt`.

Para rodar direto do código, sem gerar o `.exe`:

```bash
python Main.py
```

## Primeiros passos (resumido)

1. **Abra o programa e faça login no LinkedIn no Chrome que ele abrir.** É o primeiro passo de tudo — sem login, nada funciona. O programa espera você logar (até 3 minutos) e segue sozinho.
2. **Puxe as suas conexões** (menu "Verificar Conexões"). Na primeira vez ele traz todas; depois, só as 5 mais recentes.
3. **Capture pessoas** — curtidores de um post ou funcionários de uma empresa — e depois **extraia os perfis** para trazer as informações completas.
4. **Filtre** quem você não quer (por empresa ou por link) e **conecte** com o resto.
5. **Mande mensagem** pelo Inbox: primeira mensagem, reforço, ou mensagem para todos com quem você já conversou.

O passo a passo completo, com cada tela explicada, está no [TUTORIAL.md](TUTORIAL.md).

## O que significa cada status

| Status | O que é |
|---|---|
| Não realizado | Capturado, mas ainda sem convite enviado |
| Enviado | Convite enviado, aguardando aceitar |
| Conectado | A pessoa aceitou o convite |
| Mensagem enviada | Já recebeu a primeira mensagem |
| Bloqueado | Não recebe convite nem mensagem (conexão antiga do primeiro levantamento, ou alguém que respondeu e foi marcado) |
| Sem convite pendente | O convite não está mais pendente no LinkedIn |
| Erro na conexão | O convite falhou e precisa ser visto |

## Funções de cada arquivo

O projeto é aberto e cada arquivo tem um papel. Se quiser mudar alguma coisa, é por aqui:

- **`Main.py`** — o programa em si: a janela principal, os menus, o Observador, o Inbox e a janela de Filtros. É onde as telas e os botões vivem.
- **`database.py`** — o banco de dados SQLite: guarda os perfis, os empregos, as mensagens enviadas, as URLs bloqueadas e as configurações. Tem também as visões (por exemplo, quem pode receber mensagem, quem está aguardando reforço) e a exportação em CSV e SQL.
- **`config.py`** — os caminhos, os padrões e as configurações: filtros, textos das mensagens e os dias do reforço, que ficam guardados dentro do banco. Também normaliza os links de perfil (tira barra no final, maiúscula e resto de endereço) para o filtro casar certo.
- **`FilterProfile.py`** — o filtro: escolhe o lote que vai para a peneira (todos, por data, últimos curtidores, última empresa ou por categoria), aplica as listas de empresas e de links bloqueados, classifica o cargo de cada perfil e decide quem sai da lista.
- **`SendMenssage.py`** — o envio de mensagens pelo Chrome: primeira mensagem, reforço, envio para todos com quem você já conversou e anexo de imagem. Cuida também de personalizar o texto com o nome da pessoa e de detectar quando alguém respondeu.
- **`GetLikers.py`** — captura os curtidores de um post: abre o modal de reações, lê o total exato, rola a lista e traz todo mundo, sem pegar gente do feed que aparece atrás do modal.
- **`GetBusiness.py`** — captura os funcionários de uma empresa: usa a API Voyager para listar as pessoas e, se ela não trouxer ninguém, tenta pelo Chrome.
- **`GetProfile.py`** — extrai o perfil completo pela API Voyager: sobre, contato, habilidades, formação, certificações e todos os empregos. Se uma parte falhar, o perfil é salvo mesmo assim, só aquela parte fica faltando.
- **`Connection.py`** — envia os convites: confere na hora se a pessoa está nas listas de bloqueio e manda o convite pela API Voyager, com o Chrome como alternativa.
- **`ConnectionManager.py`** — verifica as conexões: na primeira vez, faz o levantamento completo; depois, olha só as 5 mais recentes e captura só as novas, sem rolar a lista inteira.
- **`FirstLogin.py`** — a sessão: lê os cookies do Chrome que o programa abriu, espera você fazer login quando ainda não logou e monta o cabeçalho completo de cookies para a API.
- **`OpenChrome.py`** — abre o Chrome com o perfil `LinkedinUser`, onde o seu LinkedIn já fica logado. É o arquivo original, sem alteração.
- **`voyager_client.py`** — o cliente Python da API Voyager: sobe a ponte em Node, aplica o limite de chamadas e tenta de novo quando o erro é passageiro (nunca quando é erro de login).
- **`voyager_bridge.cjs`** — a ponte em Node: chama o pacote `@florydev/linkedin-api-voyager` e devolve as respostas em JSON para o Python. É ela que troca o cookie fixo da biblioteca pelo cookie lido do seu Chrome.
- **`shadow_dom_utils.py`** — atravessa os shadow roots das páginas do LinkedIn para achar os cartões de perfil, os botões, as listas roláveis e a caixa de mensagem, que o navegador esconde dentro desses elementos.

Arquivos de build: `OctoReach.spec` (a receita do executável), `build_dist.bat` (gera o `.exe` no Windows), `vendorize.bat` (guarda uma cópia da API junto do projeto para não baixar de novo a cada build), `requirements.txt` (as dependências Python) e `package.json` (a dependência da API Voyager).

## O que mudou nesta versão

Um resumo do que mudou desde a versão 0.4v está no [CHANGELOG.md](CHANGELOG.md). Em poucas palavras: a API Voyager agora vai junto do executável e funciona de verdade com os seus cookies; a verificação de conexões ficou incremental; o filtro ficou mais rápido e só olha empresa e link; a lixeira deixa restaurar antes de excluir; o Inbox ganhou balões, envio em massa e anexo de imagem; e tudo (filtros, textos e reforço) passou a ficar guardado dentro do banco.

## Agradecimento especial

Um agradecimento especial ao **Flory Vibla**, autor da API que o OctoReach usa: [@florydev/linkedin-api-voyager](https://github.com/Floryvibla/linkedin-api-voyager).

Sem essa API, esse executável não existiria do jeito que existe. Eu mesclei o que ele criou com o que eu já tinha, e foi o trabalho dele que fez a diferença: é a API dele que puxa os perfis, as conexões e as mensagens em massa, sem a qual tudo isso seria muito mais difícil. Se você usa o OctoReach, passa lá no repositório dele e deixa uma estrela.

## Testar e contribuir

O projeto é aberto. Testa, usa no seu dia a dia e, se quiser mudar alguma coisa, muda — o código está todo aí, com um arquivo para cada função. Se achar um erro ou tiver uma ideia, abre uma issue ou manda um pull request no repositório.

## Links

- Repositório do OctoReach: https://github.com/LiaChaves/OctoReach-1.0v
- Meu GitHub: https://github.com/LiaChaves
- Meu LinkedIn: https://www.linkedin.com/in/lilian-chaves-da-silva-183790180/
- API Voyager, do Flory Vibla: https://github.com/Floryvibla/linkedin-api-voyager

## Aviso

Use com responsabilidade e respeitando as regras do LinkedIn. O OctoReach é uma ferramenta de organização do seu próprio trabalho — não é uma promessa de resultado, e o LinkedIn pode pedir verificação na conta a qualquer momento, dependendo do uso. Mantenha os seus cookies só para você: nunca compartilhe `li_at` nem `JSESSIONID` com ninguém.
