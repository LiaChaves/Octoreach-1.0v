// Bridge Node <-> Python para @florydev/linkedin-api-voyager (versao CJS).
// Mesmo protocolo do voyager_bridge.mjs: 1 JSON por linha no stdin,
// 1 JSON por linha no stdout. Por que .cjs e nao .mjs?
// O pacote publicado e CommonJS (main: lib/index.js, sem "type": "module"),
// e o .exe onefile extrai o bridge para uma pasta temporaria, longe do
// node_modules. Em ESM o Node ignora NODE_PATH; em CJS ele respeita.
// O Python (voyager_client.py) aponta NODE_PATH para <pasta do exe>/node_modules
// e <pasta do projeto>/node_modules, entao o bridge acha o pacote nos dois
// modos: rodando de codigo-fonte e rodando como .exe.
// Regras: rodar so no backend/Node, Client() uma vez, nunca logar li_at /
// JSESSIONID, nunca gravar em disco.
//
// O require() era no topo do arquivo, entao sem o pacote instalado
// (sem `npm install`) o processo
// Node MORRIA na hora com MODULE_NOT_FOUND e o Python so via
// "Bridge Voyager encerrado", sem o motivo. Agora o require e
// PREGUICOSO, dentro do init: sem pacote, o bridge responde
// {ok:false, error:"Pacote ... nao instalado. Rode npm install..."} e
// continua vivo — o erro chega legivel na tela de Status.
//
// A lib, em src/core/config.ts, monta o header `cookie` com os
// cookies CONGELADOS DO AUTOR (bcookie, li_sugr, AMCV, aam_uuid,
// _guid, lms_ads, lms_analytics, lidc, AnalyticsSyncHistory...)
// e so interpola li_at e JSESSIONID dos cookies fornecidos — o
// proprio AGENTS.md da lib admite: "config.ts hoje tem
// headers/cookies hardcoded alem dos cookies fornecidos". Resultado:
// a requisicao chega ao LinkedIn com o li_at dela, mas com o
// bcookie/lidc de outro navegador, de meses atras — o LinkedIn ve
// uma sessao que nao fecha e devolve 302 ("LinkedIn authentication
// required"), MESMO com o LinkedIn logado no Chrome. Nao e a sessao
// dela expirando: e o cookie estrangeiro envenenando cada chamada.
// Por isso o init, depois do Client(), SUBSTITUI o header `cookie`
// da instancia: usa o cookie COMPLETO lido do Chrome dela (passado
// pelo Python) ou, sem ele, o cookie MINIMO (so li_at + JSESSIONID,
// que era a linha original comentada no config.ts). O cookie
// hardcoded da lib NUNCA e enviado.
"use strict";
const readline = require("node:readline");

let lib = null;
function loadLib() {
  if (lib) return lib;
  try {
    lib = require("@florydev/linkedin-api-voyager");
  } catch (e) {
    throw new Error(
      "Pacote @florydev/linkedin-api-voyager nao instalado. " +
      "Refaca o build com o build_dist.bat (ele usa a pasta vendor/ " +
      "ou roda 'npm install' se nao houver nenhuma copia). " +
      "Detalhe: " + String(e && e.message ? e.message : e)
    );
  }
  return lib;
}

const OPS = new Map([
  ["getMe", () => loadLib().getMe()],
  ["getUserMiniProfile", (a) => loadLib().getUserMiniProfile(a.vanity)],
  ["getProfissionalExperiences", (a) => loadLib().getProfissionalExperiences(a.vanity)],
  // Enriquecimento (skills/references/profiles.md): todas recebem o
  // mesmo identifier (publicIdentifier — o que vem depois de /in/).
  ["getProfileSectionAbout", (a) => loadLib().getProfileSectionAbout(a.vanity)],
  ["getContactInfo", (a) => loadLib().getContactInfo(a.vanity)],
  ["getLinkedinSkills", (a) => loadLib().getLinkedinSkills(a.vanity)],
  ["getLinkedinEducation", (a) => loadLib().getLinkedinEducation(a.vanity)],
  ["getLinkedinCertifications", (a) => loadLib().getLinkedinCertifications(a.vanity)],
  ["getCompany", (a) => loadLib().getCompany(a.slug)],
  ["getCompanyEntityId", (a) => loadLib().getCompanyEntityId(a.slug)],
  ["searchCompanyPeople", (a) => loadLib().searchCompanyPeople({
    companyId: a.companyId, query: a.query ?? "", pastCompany: false,
    includePrivateProfiles: a.includePrivateProfiles ?? false,
    offset: a.offset ?? 0, limit: a.limit ?? 25,
  })],
  ["getMyConnections", (a) => loadLib().getMyConnections({ start: a.start ?? 0, count: a.count ?? 50 })],
  ["sentInvitation", (a) => loadLib().sentInvitation({ start: a.start ?? 0, count: a.count ?? 50 })],
  ["receivedInvitation", (a) => loadLib().receivedInvitation({ start: a.start ?? 0, count: a.count ?? 50 })],
  ["sendConnectionRequest", (a) => loadLib().sendConnectionRequest({ vanityName: a.vanityName, message: a.message })],
  ["getMessagingInboxConversations", (a) => loadLib().getMessagingInboxConversations({ identifier: a.identifier })],
  ["getMessages", (a) => loadLib().getMessages(a.urn)],
]);

function normalizeJsessionid(v) {
  return String(v ?? "").trim().replace(/^"+|"+$/g, "").replace(/^ajax:/, "");
}

// Cookie MINIMO: so li_at + JSESSIONID, como a linha
// original comentada no config.ts da lib. Usado quando o Python nao
// passou o cookie completo do Chrome — ainda assim, nunca o cookie
// hardcoded da lib (ver o comentario no topo do arquivo).
function minimalCookie(li_at, jsessionid) {
  return `li_at=${li_at}; JSESSIONID="ajax:${normalizeJsessionid(jsessionid)}"`;
}

// Troca o header `cookie` da instancia axios que o Client() criou.
// O axios guarda o header do create() em defaults.headers (plano) e
// o merge de requisicao tambem olha defaults.headers.common — por
// isso escreve nos dois, para valer em qualquer versao do axios.
function substituirCookieDaInstancia(inst, cookie) {
  if (!inst || !inst.defaults || !inst.defaults.headers) return false;
  inst.defaults.headers.cookie = cookie;
  try {
    inst.defaults.headers.common = inst.defaults.headers.common || {};
    inst.defaults.headers.common.cookie = cookie;
  } catch (e) { /* sem common: o plano ja basta */ }
  return true;
}

const rl = readline.createInterface({ input: process.stdin, terminal: false });
let initialized = false;

rl.on("line", async (line) => {
  let msg;
  try { msg = JSON.parse(line); } catch { return; }
  const id = msg.id ?? 0;
  const send = (ok, result, error) =>
    process.stdout.write(JSON.stringify({ id, ok, result: result ?? null, error: error ?? null }) + "\n");
  try {
    if (msg.op === "init") {
      const { Client } = loadLib();
      // O Python (_call) manda {"id","op","args":{li_at,JSESSIONID,
      // cookie}} — os argumentos vao ANINHADOS em msg.args. Mas este
      // init lia msg.li_at / msg.JSESSIONID / msg.cookie NO TOPO:
      // sempre undefined. O Client() subia com li_at=undefined e
      // JSESSIONID vazio, o cookie virava o minimo
      // "li_at=undefined; JSESSIONID=ajax:" — e o LinkedIn devolvia
      // 302 em TUDO, desde a primeira versao. O log dizia "cookie
      // minimo" mesmo com 25 cookies capturados porque o completo
      // nunca chegava aqui. Agora le de msg.args (com fallback para
      // o topo, por compat) e FALHA RAPIDO se vier sem cookies, em
      // vez de subir uma sessao fantasma que so 302 depois.
      const a = msg.args ?? msg;
      if (!a.li_at || !a.JSESSIONID) {
        return send(false, null, "init sem li_at/JSESSIONID (o Python manda os cookies em msg.args)");
      }
      const inst = Client({ li_at: a.li_at, JSESSIONID: normalizeJsessionid(a.JSESSIONID) });
      // O cookie hardcoded da lib NUNCA vai para o LinkedIn — ver
      // o comentario no topo. `a.cookie` e o cookie COMPLETO lido
      // do Chrome (mesma sessao do navegador, que
      // funciona); sem ele, o minimo (li_at + JSESSIONID).
      const cookie = (a.cookie || "").trim() || minimalCookie(a.li_at, a.JSESSIONID);
      const trocado = substituirCookieDaInstancia(inst, cookie);
      initialized = true;
      return send(true, { initialized: true, cookie_modo: (a.cookie || "").trim() ? "completo" : "minimo", cookie_trocado: trocado });
    }
    if (!initialized) return send(false, null, "Client nao inicializado (init primeiro)");
    const fn = OPS.get(msg.op);
    if (!fn) return send(false, null, `op desconhecida: ${msg.op}`);
    const result = await fn(msg.args ?? {});
    return send(true, result ?? null);
  } catch (e) {
    return send(false, null, String(e?.message ?? e).slice(0, 500));
  }
});
