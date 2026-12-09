# Tutorial do OctoReach — passo a passo

Este tutorial é para quem não entende nada de programação — SDR, executivo comercial, recrutador ou qualquer pessoa que prospecta perfis no LinkedIn. Segue na ordem: cada passo usa o que foi feito no anterior. Se travar em algum ponto, o final do tutorial tem os problemas mais comuns e o que fazer em cada um.

## O que você precisa antes de começar

- Um computador com **Windows**.
- **Google Chrome** instalado (o programa usa o Chrome, não outro navegador).
- **Python 3.13** instalado, com a opção "Add Python to PATH" marcada na instalação (só precisa para o instalador; o `.exe` pronto não precisa de nada disso).
- Uma conta no LinkedIn, com login e senha — a senha é só sua, você digita direto no Chrome, o programa nunca pede ela.

## Passo 1 — Instalar

Gere o instalador rodando `python tools/gerar_instalador.py` na pasta do projeto (ele cria o arquivo `Instalar-OctoReach.bat` ao lado dela) e dê dois cliques nele. Ele faz tudo sozinho:

1. Cria uma pasta chamada `OctoReach` ao lado dele e extrai o programa lá dentro.
2. Cria a pasta do Chrome (`LinkedinUser`), que é o perfil que o programa usa.
3. Instala as dependências e gera o `OctoReach.exe`.
4. Roda uma checagem e mostra o resultado na tela.

A primeira vez demora alguns minutos. No meio, ele pede para apertar uma tecla uma vez — é normal, aperta Enter que ele continua. Quando terminar, o executável está em `OctoReach\dist\OctoReach.exe`. Crie um atalho dele na área de trabalho, se quiser.

Se preferir instalar a partir do código, o passo a passo está no README, na seção de instalação.

## Passo 2 — Fazer login no LinkedIn (antes de tudo)

Esse é o primeiro passo de tudo, sem ele nada funciona:

1. Abra o `OctoReach.exe`.
2. O programa vai abrir o Chrome com um perfil próprio, chamado `LinkedinUser`. É um Chrome só do programa — separado do seu Chrome normal.
3. **Faça login no LinkedIn nesse Chrome** (o que o programa abriu), com o seu e-mail e a sua senha, direto na página do LinkedIn.
4. Pronto. O programa lê os cookies da sessão desse Chrome sozinho e segue trabalhando. Ele espera até 3 minutos você logar.

Algumas coisas importantes:

- **Você não cola cookie nenhum.** Não precisa copiar `li_at` nem `JSESSIONID` de lugar nenhum — o programa lê tudo do Chrome que ele abriu.
- **Não faça login pelo Firefox nem por outro navegador.** Só vale o login feito no Chrome que o programa abriu.
- **A senha é só sua.** O programa nunca pede a sua senha e nunca digita senha em lugar nenhum.
- Se um dia a sessão expirar, é só fazer login de novo nesse mesmo Chrome que o programa abrir. Não precisa reinstalar nada.

## Passo 3 — Puxar as suas conexões (primeira vez)

Antes de capturar gente nova, puxe as suas conexões atuais. Isso serve para o programa saber quem já é seu contato e não mandar convite para quem já conectou.

1. No menu principal, clique em **"Verificar Conexões"**.
2. **Na primeira vez, ele puxa todas as suas conexões.** Pode demorar um pouco, dependendo de quantas você tem — é normal, ele está rolando a sua lista de conexões e salvando todo mundo no banco.
3. Nas próximas vezes, ele só olha as **5 conexões mais recentes** no topo da lista. Se as 5 já estiverem no banco, ele para ali mesmo, sem rolar nada — significa que ninguém novo conectou. Se tiver gente nova, ele captura só as novas.

O total de conexões da página continua aparecendo no aviso, para você conferir. E quem já estava no banco como curtidor ou funcionário e aparece agora entre as conexões vira "Conectado" sozinho.

## Passo 4 — Capturar curtidores de um post

É assim que você traz gente que já demonstrou interesse no seu conteúdo:

1. Copie o link do post do LinkedIn (pode ser um post seu ou de outra pessoa).
2. No menu principal, clique em **"Capturar Curtidores"**.
3. Cole o link do post e confirme.
4. O programa abre o post no Chrome, abre a lista de reações e traz todo mundo que curtiu — na quantidade exata que o LinkedIn mostra. Se o post tem 11 curtidas, ele traz 11, sem pegar gente do feed que aparece atrás da lista.

Cada pessoa capturada entra no banco com o status "Não realizado", que significa: capturada, mas ainda sem convite enviado.

## Passo 5 — Capturar funcionários de uma empresa

1. No menu principal, clique em **"Capturar Funcionários"**.
2. Informe o link da página da empresa no LinkedIn (por exemplo, `https://www.linkedin.com/company/nome-da-empresa/`).
3. O programa traz as pessoas que trabalham lá, com nome, cargo e link do perfil.

Se a página da empresa terminar em `/home/`, não precisa se preocupar: o programa corrige o endereço sozinho.

## Passo 6 — Capturar os perfis (trazer as informações completas)

Depois de capturar curtidores ou funcionários, você tem só nome, cargo e link. Para trazer o resto — sobre, contato, habilidades, formação, certificações e todos os empregos — faça a extração dos perfis:

1. No menu principal, clique em **"Capturar Perfis"**.
2. O programa usa a API Voyager para buscar as informações de cada perfil capturado e salva tudo no banco.
3. Se alguma parte falhar para uma pessoa (por exemplo, o "sobre" não vier), o perfil é salvo mesmo assim — só aquela parte fica faltando, e o programa tenta de novo nas próximas vezes.

Quem estiver com o status "Bloqueado" não é extraído — não gasta tempo à toa com quem você já descartou.

## Passo 7 — Filtrar quem você não quer

A janela de Filtros tem tudo numa tela só. Para abrir, clique em **"Filtros"** no menu principal.

### 7.1. Escolher o que vai para a peneira

No topo, você escolhe o lote que o filtro vai olhar:

- **Todos os perfis** — o banco inteiro.
- **Por data** — só quem foi capturado numa data (digite a data no formato dia-mês-ano).
- **Últimos curtidores** — só o pessoal do último post capturado.
- **Última empresa** — só o pessoal da última empresa capturada.
- **Por categoria** — só uma categoria de cargo (por exemplo, só TI).

A tela mostra quantos perfis entraram na peneira. O filtro só mexe nesse lote — o resto do banco não é tocado.

### 7.2. Empresas a excluir

Digite o nome da empresa e clique em **"Adicionar empresa"**. Quem trabalha ou já trabalhou numa dessas empresas é rejeitado — vale para a empresa atual e para as anteriores.

Dica: escreva só o começo da palavra quando quiser pegar variações. Por exemplo, `consult` pega consulting, consultor e consultoria. E não precisa se preocupar com maiúscula ou minúscula: `Empresa X` e `empresa x` valem o mesmo.

### 7.3. URLs bloqueadas

Aqui vão os links de perfil de quem você não quer de jeito nenhum. Cole o link (por exemplo, `https://www.linkedin.com/in/fulano/`) e clique em **"Adicionar URL"**.

Quem estiver nessa lista é excluído automaticamente quando for capturado de novo — não precisa rodar o filtro outra vez. E pode colar o link do jeito que o navegador mostra, com a barra no final: o programa normaliza o endereço antes de comparar.

### 7.4. Aplicar o filtro

Escolha o que aplicar e clique em **"Aplicar Filtro"**:

- **Todos os filtros** — empresa atual, empresa anterior e URLs, tudo junto.
- **Só Empresa Atual** — só o emprego atual da pessoa.
- **Só Empresa Anterior** — só os empregos anteriores.
- **Só URLs** — só a lista de links bloqueados, sem tocar em empresa.

Quem cair no filtro sai da lista e vai para a **lixeira** (veja o passo 10). Nada é apagado do banco nessa hora. Quem já está com status protegido — Bloqueado, Conectado, Mensagem enviada ou Enviado — nunca é excluído pelo filtro.

## Passo 8 — Conectar com as pessoas

1. No menu principal, clique em **"Conectar Perfis"**.
2. Escolha para quem mandar convite: todos os pendentes, só de uma publicação, só de uma empresa, ou **por categoria** (só TI, só Operacional, e assim por diante).
3. O programa confere na hora, para cada pessoa, se ela está nas suas listas de empresas e de links bloqueados — quem estiver é pulado sem receber convite.
4. Os convites vão sendo enviados e o status de cada um muda para "Enviado". Quando a pessoa aceitar, a próxima verificação de conexões marca como "Conectado" sozinha.

A fila de convites é só de quem está como "Não realizado". Quem já recebeu convite, já conectou ou já recebeu mensagem não entra na fila.

## Passo 9 — Mandar mensagem

Tudo de mensagem acontece no **Inbox**. No menu principal, clique em **"Enviar Mensagens"** — ele abre o Inbox direto.

### 9.1. Ver as conversas

O Inbox mostra a lista das suas conversas do LinkedIn, com o nome da pessoa, a data da última mensagem e se tem mensagem não lida. Ao lado de cada nome, o programa mostra a situação dela no banco: se pode receber mensagem, se está aguardando reforço, se já recebeu, se está bloqueada ou se nem está no banco.

Clicando numa conversa, as mensagens aparecem em **balões**, como no chat do LinkedIn: as suas à direita (roxo) e as da outra pessoa à esquerda (cinza), cada uma com nome e data.

### 9.2. Mandar mensagem para uma pessoa

Com a conversa aberta, na fileira **"Conversa:"**, você tem:

- **Enviar mensagem** — escreve o texto na hora e envia.
- **Enviar 1ª mensagem** — envia o texto padrão da primeira mensagem (o que está configurado em "Editar mensagens").
- **Enviar reforço** — envia o texto de reforço, para quem já recebeu a primeira mensagem há algum tempo.
- **Anexar imagem** — escolhe uma imagem no computador; ela vai junto com a próxima mensagem que você enviar. Dá para mandar só a imagem, sem texto.
- **Editar mensagens** — edita os textos da primeira mensagem e do reforço, e escolhe o intervalo do reforço (7, 15 ou 30 dias).

No texto, você pode usar `{Nome}` — o programa troca pelo primeiro nome da pessoa na hora de enviar.

### 9.3. Mandar a primeira mensagem em massa

Na fileira **"Em massa:"**, clique em **"Todas as 1ªs mensagens"**. O programa manda a primeira mensagem para todo mundo que está conectado, é conexão nova e ainda não recebeu nenhuma mensagem. Quem já conversou com você não recebe de novo por aqui.

### 9.4. Reforço em massa

Clique em **"Reforço em massa"** e escolha o intervalo: **7, 15 ou 30 dias**. O programa manda o texto de reforço para quem recebeu a primeira mensagem há pelo menos esse tempo e ainda não respondeu. Quem já respondeu é marcado como Bloqueado e não recebe.

O intervalo que você escolher fica guardado e vira o padrão da próxima vez.

### 9.5. Mandar mensagem para todos com quem você já conversou

Clique em **"Todos que já conversei"**. O programa manda uma mensagem (texto e/ou imagem) para **todos com status "Mensagem enviada"**, sem filtro de dias — diferente do reforço, que só pega quem está há 7, 15 ou 30 dias. Quem já respondeu é pulado.

O botão **"Todas as mensagens"** faz o envio em massa completo: primeiras mensagens e reforços, cada um para quem está na hora certa.

### 9.6. Mandar mensagem para os curtidores

O caminho é o mesmo, em duas etapas:

1. Capture os curtidores do post (passo 4) e extraia os perfis (passo 6).
2. Conecte com eles (passo 8).
3. Depois que aceitarem, eles aparecem no Inbox como "pode receber mensagem" — aí é só mandar a primeira mensagem, individual ou em massa (passo 9.3).

Não dá para mandar mensagem para quem ainda não é sua conexão — o LinkedIn não deixa. Por isso a ordem é: capturar, conectar, depois mandar mensagem.

## Passo 10 — A lixeira: restaurar antes de excluir

Quando o filtro tira alguém da lista, a pessoa vai para a **lixeira** — não é apagada do banco. Para ver a lixeira, no Observador, marque a caixa **"Mostrar lixeira pelo filtro"**. Aí a lista mostra só quem está na lixeira.

- **Para salvar alguém:** selecione a pessoa (dá para selecionar várias) e clique em **"Restaurar da lixeira"**. Ela volta para a lista normal.
- **Para excluir de vez:** com a lixeira aberta, clique no botão vermelho **"Excluir lixeira"**. Antes de apagar, o programa guarda os links dessas pessoas na lista de URLs bloqueadas — assim, se ela curtir outro post seu, não volta para a lista. E apaga também as mensagens e os empregos ligados a ela.

O botão de excluir só funciona com a caixa da lixeira marcada. Sem ela marcada, ele avisa para marcar primeiro — é uma trava para não apagar a lista normal por engano.

## Passo 11 — O Observador e a exportação

O **Observador** é a tela onde você vê todo o banco. Para abrir, clique em **"Observador"** no menu principal.

- **Buscar** — digite parte do nome, da empresa ou do link.
- **Filtros** — por status, cargo, categoria, origem (curtidor ou empresa) e grupo. Se a janela for pequena, os filtros quebram para a linha de baixo sozinhos.
- **Editar** — duplo clique numa linha (ou o botão "Editar perfil") abre a edição: nome, cargo, empresa, categoria, status, observação e o botão "Ver todas as empresas", que mostra todos os empregos da pessoa. Dá para mudar o status de qualquer perfil por aqui.
- **Novo perfil** — adiciona um perfil por link, sem precisar capturar nada. Serve para testar o envio com alguém específico.
- **Copiar link** — copia o link do LinkedIn da pessoa selecionada.
- **Exportar** — um botão só, que pergunta se você quer **CSV** (abre no Excel) ou **SQL** (uma cópia do banco em texto). Os arquivos vão para a pasta de Downloads.
- **Console SQL** — embaixo da lista, dá para rodar consultas `SELECT` direto no banco, para conferir qualquer coisa. É só leitura: não deixa apagar nem mudar nada por ali.

## O que significa cada status

| Status | O que é |
|---|---|
| Não realizado | Capturado, mas ainda sem convite enviado |
| Enviado | Convite enviado, aguardando aceitar |
| Conectado | A pessoa aceitou o convite |
| Mensagem enviada | Já recebeu a primeira mensagem |
| Bloqueado | Não recebe convite nem mensagem |
| Sem convite pendente | O convite não está mais pendente no LinkedIn |
| Erro na conexão | O convite falhou e precisa ser visto |

## Problemas comuns

**"Não consigo fazer login" / a API não sobe.**
Confira se você fez login no Chrome que o programa abriu — não no seu Chrome normal, nem no Firefox. Se a sessão expirou, faça login de novo nesse Chrome.

**"Verificar Conexões" não acha ninguém novo.**
É o esperado quando ninguém novo conectou: ele olha as 5 mais recentes e para. Se alguém conectou e não apareceu, rode de novo — na primeira vez depois de muito tempo, ele pode precisar rolar a lista.

**O filtro tirou alguém que eu queria.**
Abre o Observador, marca "Mostrar lixeira pelo filtro", seleciona a pessoa e clica em "Restaurar da lixeira". Depois, tira a empresa ou o link que causou isso da lista de Filtros.

**A mensagem não foi enviada.**
Veja a mensagem de erro na tela: se for "não consegui abrir o compositor", o LinkedIn estava lento na hora — tenta de novo. Se for erro de sessão, faça login de novo no Chrome do programa.

**O self-check diz `VOYAGER_FALTA`.**
Falta o Node.js ou o pacote da API. Rode o `build_dist.bat` de novo na pasta do projeto — ele baixa o que falta sozinho. Se não tiver Node.js instalado, instale em https://nodejs.org (versão LTS) e rode o build de novo.

**O programa abriu uma janela pedindo para apertar uma tecla no meio do build.**
É normal — é a pausa do `build_dist.bat`. Aperta Enter que ele continua.

**O limite de 100 ações.**
A barra no topo mostra quantas ações do Chrome você já usou nas últimas 24 horas. Quando chegar em 100, o programa para as ações do Chrome e só volta depois que o período passar. As chamadas da API não entram nessa conta.
