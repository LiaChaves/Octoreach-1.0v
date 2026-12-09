# vendor/ — a API Voyager guardada junto do OctoReach

Esta pasta guarda uma **cópia do `node_modules` já instalado**
(o pacote `@florydev/linkedin-api-voyager` + as dependências dele,
`axios` etc.), para o OctoReach não depender de rodar `npm install`
a cada build nem de ter a pasta da API aberta.

## Como ela é criada (uma vez, na sua máquina)

```bat
.\vendorize.bat
```

Ele copia `node_modules\` → `vendor\`. O `build_dist.bat` também
faz essa cópia sozinho depois de um `npm install` — então, na
prática, basta rodar o build uma vez com `node_modules` presente.

## Por que vendadar o `lib/` compilado, e não o `src/` em TypeScript?

O que o bridge (`voyager_bridge.cjs`) usa é o pacote **publicado** no
npm — que é o `src/` já compilado (`main: lib/index.js`, conforme o
`package.json` da API e o `AGENTS.md` dela: *"Nunca edite `lib/`
manualmente. Edite `src/` e gere build"*). Vendadar o `src/` obrigaria
o build do OctoReach a compilar TypeScript (`tsc` + `devDependencies`
do repo) — ou seja, continuaria precisando de `npm install`, só que
de mais pacotes. Vendadar o pacote publicado (o `lib/` compilado, que
é exatamente o que o `npm install` baixa) dispensa o build de
TypeScript e o `npm install` nos próximos builds.

A pasta da API inteira (o `.rar` com `src/`, `worker-service`,
testes, lockfiles) continua fora, só como referência — nada disso
roda dentro do `.exe`.

## O que o app procura, nesta ordem

1. `vendor/@florydev/linkedin-api-voyager/` (esta cópia)
2. `node_modules/@florydev/linkedin-api-voyager/` (`npm install`)

Em cada lugar: pasta do projeto, pasta do `.exe`, diretório atual e
`_MEIPASS` (embutido no `.exe`). O `.spec` embute `vendor/` quando
ela existe.

## Atenção ao extrair um zip novo

Extraia **por cima da mesma pasta** (`OctoReach-corrigido`). A
extração não apaga arquivos que não estão no zip, então a `vendor/`
continua lá. Se extrair numa pasta nova e vazia, o primeiro build
roda `npm install` de novo e guarda a cópia em `vendor/` sozinho.

## Licença

O pacote é MIT (`@florydev/linkedin-api-voyager`, ver `LICENSE`
dentro de `vendor/@florydev/linkedin-api-voyager/`). Não edite nada
dentro de `vendor/` — a cópia é usada como veio do npm.
