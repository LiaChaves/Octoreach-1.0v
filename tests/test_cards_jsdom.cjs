// Testa JS_CARDS de shadow_dom_utils.py contra o DOM do vídeo:
// 1) card de /company/totus/people/ (div, não <li>): <a href="/in/vito-...">
//    com <p><span>Vito Cobucci Neto</span></p> dentro, e <p> headline fora.
// 2) modal de Reações: linhas em <div>, nome é o próprio <a>.
// 3) o JS antigo (só <li>) deve dar 0 nos dois — prova do bug.
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

// Rodar com: cd tests && npm install jsdom && node test_cards_jsdom.cjs
const py = fs.readFileSync(
  path.join(__dirname, '..', 'shadow_dom_utils.py'), 'utf8');
const m = py.match(/JS_CARDS = DEEP_JS \+ r"""([\s\S]*?)"""/);
const d = py.match(/DEEP_JS = r"""([\s\S]*?)"""/);
if (!m || !d) { console.error('JS_CARDS/DEEP_JS não encontrado'); process.exit(1); }
const jsCards = d[1] + m[1];

const html = `
<body>
  <div class="org-people-card">
    <a tabindex="0" class="juqko3" href="https://www.linkedin.com/in/vito-cobucci-neto-30118a379/">
      <div class="juqg3i"><p class="juqjq5"><span>Vito Cobucci Neto</span></p></div>
    </a>
    <p class="juqjq5">Gestor Comercial | Construção de Novos Negócios</p>
  </div>
  <div class="org-people-card">
    <a tabindex="0" href="https://www.linkedin.com/in/sonia-maria-siqueira/">
      <div><p><span>Sonia Maria Siqueira</span></p></div>
    </a>
    <p>Gerente de Projetos</p>
  </div>
  <div class="reactions-modal">
    <div class="reactor-row">
      <a href="https://www.linkedin.com/in/luciana-silva-de-souza/"><span>Luciana Silva de Souza</span></a>
      <span>Analista Tributária</span>
    </div>
    <div class="reactor-row">
      <a href="https://www.linkedin.com/in/victor-santiago/"><span>VICTOR SANTIAGO</span></a>
    </div>
  </div>
  <a href="https://www.linkedin.com/in/">link vazio, descartar</a>
  <a href="https://www.linkedin.com/company/totus/">empresa, descartar</a>
</body>`;

function run(js, label) {
  const dom = new JSDOM(html, { pretendToBeVisual: true });
  const { window } = dom;
  // jsdom: getComputedStyle + getBoundingClientRect existem; rects são 0,
  // então __octoVisible rejeitaria tudo. Para o teste, forçamos rects > 0.
  window.Element.prototype.getBoundingClientRect = () => ({ width: 100, height: 20, top: 0, left: 0, right: 100, bottom: 20 });
  // Roda o JS num sandbox com document/getComputedStyle do jsdom,
  // como o navegador faria. No driver, execute_script aceita
  // "return out;" no topo; aqui embrulhamos numa IIFE.
  const vm = require('vm');
  const sandbox = { document: window.document, getComputedStyle: window.getComputedStyle.bind(window), console };
  vm.createContext(sandbox);
  const wrapped = '(function(){\n' + js.replace(/return out;\s*$/, 'return out;\n})();');
  const out = vm.runInContext(wrapped, sandbox);
  console.log(label, JSON.stringify(out, null, 2));
  return out;
}

const novo = run(jsCards, 'NOVO JS_CARDS:');
const assert = require('assert');
assert.strictEqual(novo.length, 4, 'esperava 4 perfis, veio ' + novo.length);
assert.strictEqual(novo[0].nome, 'Vito Cobucci Neto');
assert.strictEqual(novo[0].url, 'https://www.linkedin.com/in/vito-cobucci-neto-30118a379/');
assert.ok(novo[0].headline.includes('Gestor Comercial'), 'headline do Vito: ' + novo[0].headline);
assert.strictEqual(novo[1].nome, 'Sonia Maria Siqueira');
assert.strictEqual(novo[1].headline, 'Gerente de Projetos');
assert.strictEqual(novo[2].nome, 'Luciana Silva de Souza');
assert.strictEqual(novo[3].nome, 'VICTOR SANTIAGO');
console.log('OK: JS_CARDS novo encontra nome + link + headline nos 2 layouts do vídeo.');
