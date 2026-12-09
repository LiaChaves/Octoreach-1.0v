# Changelog — da versão 0.4v para a versão atual

A versão 0.4v era a versão que eu tinha publicado antes, e na época eu mesma avisei: era para quem entendia um pouco de programação, para conseguir operar. A versão atual é outra história — está pronta para quem não entende nada: baixa, dois cliques, usa.

Abaixo, tudo o que mudou, organizado por tema. O detalhe de como usar cada coisa está no [TUTORIAL.md](TUTORIAL.md).

## API Voyager — agora vai junto e funciona de verdade

- A API Voyager passou a ir **embutida no executável** (pasta `vendor/`), então não precisa rodar `npm install` a cada build. O build baixa uma vez e guarda a cópia junto do projeto.
- A leitura dos cookies passou a ser **100% automática**: o programa abre o Chrome, lê os cookies dele sozinho e, se você ainda não logou, espera você fazer login por até 3 minutos e segue sozinho. Não tem mais botão de sessão nem janela para colar cookie.
- **O cookie que a API manda agora é o seu.** A biblioteca da API montava as chamadas com cookies fixos de quem escreveu ela, e o LinkedIn rejeitava tudo. O programa agora substitui esse cookie pelo cookie completo lido do seu Chrome — e, se não tiver o completo, usa só o mínimo necessário.
- O formato das respostas da API foi corrigido: sobre, contato, habilidades, formação e certificações voltam a ser salvos (antes só vinha o cargo). Uma parte falhando não derruba o perfil — ele é salvo mesmo assim, só aquela parte fica faltando.
- Erro passageiro (tempo esgotado, página HTML no lugar de resposta, resposta vazia) agora tem **3 tentativas, com espera crescente**. Erro de login continua falhando rápido, sem tentar de novo à toa.
- O programa agora fala **UTF-8 com o Node**: antes, acento e caractere especial quebravam a extração no Windows. Sumiu o erro que derrubava perfis no meio da extração.
- A ponte com a API foi conferida de ponta a ponta: o que o Python manda é o que o Node recebe — sem campo indo para o lugar errado.
- O Inbox passou a mostrar nome, data e mensagem formatada, em vez de dado cru.

## Conexões — verificação incremental, só pelo Chrome

- **Verificar Conexões ficou incremental.** Na primeira vez, puxa todas as suas conexões. Depois, só olha as 5 mais recentes no topo da lista: se as 5 já estão no banco, para ali, sem rolar nada. Se tiver gente nova, captura só as novas, em trechos curtos.
- A listagem de conexões agora é **só pelo Chrome (Selenium)** — a listagem pela API devolvia erro e o programa caía para o Chrome mesmo assim, então ficou direto no Chrome, que é o que funciona melhor ali.
- Quem já estava no banco como curtidor ou funcionário e aparece entre as conexões **vira "Conectado" sozinho** — antes ficava parado como "Não realizado" e a verificação seguinte rolava a lista inteira atrás dele de novo.
- O levantamento inicial marca todo mundo como "Bloqueado" (são conexões antigas, que não entram no fluxo de mensagens), e as novas entram como "Conectado".

## Performance — filtro e captura mais rápidos

- O filtro passou a gravar em **lote**: em vez de uma gravação por perfil, grava todo mundo de uma vez. Um filtro de 160 pessoas, que antes travava a janela, agora roda sem congelar. A primeira verificação de conexões (mais de mil perfis) também grava em lote.
- As listas longas do LinkedIn passaram a ser percorridas com menos custo: o elemento rolável é achado uma vez e reutilizado, em vez de varrer a página inteira a cada volta.

## Filtros — só empresa e link, mais rápidos e dentro do banco

- **O filtro por nome saiu.** Agora o filtro só olha **empresa e link do LinkedIn**. Nome é frágil — homônimo, apelido, mudança de nome — e o link é o identificador exato da pessoa. O envio de mensagens também não exclui mais ninguém por nome.
- O filtro ganhou **escopo por categoria**: dá para filtrar só em cima da galera de TI, só do Operacional, e assim por diante — não só por lote ou data.
- Nova opção no "Aplicar filtro": **"Só URLs"** — aplica só o filtro de links bloqueados, sem tocar em empresa.
- **Link colado com barra no final agora bloqueia de verdade.** O banco guarda o link sem a barra, e a lista de bloqueados guardava como vinha do navegador, com a barra — aí nunca casava. Agora os dois lados são normalizados antes de comparar.
- **Filtros, textos das mensagens e dias do reforço agora ficam dentro do banco.** Antes ficavam em arquivos soltos fora dele, e ao extrair uma versão nova em outra pasta as configurações se perdiam. Agora vivem na tabela de configuração do banco e viajam com ele. Na primeira abertura, o que já existia nos arquivos é importado sozinho.
- O filtro não liga para maiúscula e minúscula, e a lista padrão agora vem vazia: cada um cadastra as empresas que não quer abordar. Um termo casa com parte do nome — por exemplo, `consult` pega consulting, consultor e consultoria.
- O classificador de cargo melhorou: programador e desenvolvedor agora caem em TI, e o nome da empresa também classifica quando o cargo não decide (tecnologia, software, sistemas, consultoria, dados, digital e outros). Gerente continua sendo Gestão, e analista de infraestrutura continua Operacional.

## Lixeira — restaurar antes de excluir

- Quem sai da lista por causa do filtro agora vai para a **lixeira**, não some do banco. Na lixeira dá para **restaurar** quem você quer salvar — a pessoa volta para a lista normal — **antes de excluir**.
- O botão vermelho virou **"Excluir lixeira"** e só funciona com a lixeira aberta. Antes de apagar, os links vão para a lista de bloqueados, para a pessoa não voltar quando curtir outro post. Apagar remove também as mensagens e os empregos ligados ao perfil.
- A trava continua: sem a lixeira aberta, nem restaurar nem excluir funcionam — para não apagar a lista normal por engano.

## Mensagens e Inbox — balões, massa e imagem

- O Inbox agora mostra as conversas em **balões**, como no chat do LinkedIn: as suas à direita (roxo) e as da outra pessoa à esquerda (cinza), com nome e data.
- O botão "Enviar Mensagens" do menu abre o **Inbox direto** — não tem mais submenu.
- Novos envios em massa: **"Todos que já conversei"** manda mensagem para todo mundo com status "Mensagem enviada", sem filtro de dias (diferente do reforço, que só pega quem está há 7, 15 ou 30 dias). Quem já respondeu é pulado.
- **Anexar imagem**: dá para mandar uma imagem junto com a mensagem — na conversa ou no envio em massa. Dá para mandar só a imagem, sem texto.
- O **reforço agora deixa escolher 7, 15 ou 30 dias**, e a escolha fica guardada como padrão.
- O envio ficou mais resistente: o programa espera o compositor abrir (até 10 segundos) e clica de novo se precisar, em vez de desistir na primeira tentativa.
- A confirmação de envio com imagem passou a avisar quando não dá para confirmar — vale conferir visualmente na primeira vez que usar.
- A detecção de resposta voltou a funcionar: quem respondeu é marcado como Bloqueado e não recebe reforço.

## Interface — janelas que cabem e texto legível

- O Observador agora se organiza quando a janela é menor: filtros e botões quebram para a linha de baixo em vez de sumirem para os lados.
- O Inbox foi refeito em grade: lista de conversas e balões dividem o espaço que sobra, e as duas fileiras de botões quebram para a linha de baixo — tudo cabe na janela mínima.
- A janela de Filtros ficou mais enxuta, com as caixas menores e os textos acompanhando a largura da janela.
- **Sem emoji na tela nem nos logs.** Os símbolos apareciam como quadrado no Windows, então saíram todos — títulos, botões e mensagens só com texto.
- A parte de Alta/Média/Baixa saiu inteira do Observador: sem combo, sem coluna, sem resumo por importância. O resumo agora é só por categoria de cargo.
- O console SQL do Observador cresceu e rola junto com a janela.
- O botão "Captura Completa Leads" saiu — para fazer as duas fases, usa "Capturar Curtidores" e depois "Capturar Perfis".

## Segurança — login sem senha e limite respeitado

- **Nunca mais digita senha.** O login é só no Chrome que o programa abre, e os cookies ficam só na memória — nunca vão para o banco, para arquivo nem para log.
- O limite de **100 ações no Chrome por 24 horas** continua valendo só para o que passa pelo Chrome. A API Voyager não tem esse limite dentro do programa — mas é o próprio LinkedIn que freia se o volume for alto, então o uso continua sendo com calma.
- O programa usa a API interna do LinkedIn (a mesma que o próprio site usa) para puxar dados em massa, em vez de ficar lendo tela.
- O auto-teste do executável (`--self-check`) confere os módulos importantes antes de abrir e avisa se faltar alguma coisa, em vez de falhar só no meio da captura.

## Captura — curtidores e posts

- A captura de curtidores agora traz **exatamente o total do modal**: lê o número no cabeçalho da lista de reações, pega os cartões só de dentro do modal e corta se vier gente a mais do feed que aparece atrás.
- A captura pelo link de post (`feed/update`) mira no post certo pelo código da atividade, em vez de pegar o primeiro post da página — que é o que acontecia quando o link abria o feed com vários posts.
- A captura de funcionários corrige o endereço da empresa sozinha quando termina em `/home/`, e cai para o Chrome quando a API não traz ninguém.
- Depois de um erro no Chrome, o programa abre outro sozinho — antes, só reiniciando o executável voltava a funcionar.

## Build e instalador

- A API Voyager vai **vendada junto do projeto** (pasta `vendor/`): o build usa a cópia que já está lá e só baixa de novo se não achar nenhuma.
- **Instalador de um arquivo só** (`Instalar-OctoReach.bat`): um único arquivo que cria a pasta do programa, cria a pasta do Chrome (`LinkedinUser`), instala as dependências e gera o `.exe`. É só mandar ele para outro computador e dar dois cliques.
- O banco de dados é criado na primeira abertura, dentro da pasta do programa, junto com o `.exe`.
- O executável continua leve, em torno de 40 MB, sem pacotes pesados — e o pacote do projeto não leva mais arquivos que não são do programa.
- Mais de 100 testes automatizados cobrindo as funções principais, para cada mudança ser conferida antes de entregar.
