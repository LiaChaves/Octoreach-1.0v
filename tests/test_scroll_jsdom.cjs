// Testa o scroll de shadow_dom_utils.py:
// - JS_SCROLLABLE tem que devolver o MODAL de Reacoes (que tem os
//   links /in/), nao o feed atras dele (o primeiro rolavel do DOM).
// - JS_CLICK_MORE tem que clicar o botao "Exibir mais resultados"
//   cujo texto esta num <span> dentro do <button>.
// Rodar com: cd tests && npm install jsdom && node test_scroll_jsdom.cjs
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const py = fs.readFileSync(path.join(__dirname, '..', 'shadow_dom_utils.py'), 'utf8');
const deep = py.match(/DEEP_JS = r"""([\s\S]*?)"""/)[1];
function jsBlock(name) {
  const m = py.match(new RegExp(name + ' = DEEP_JS \\+ r"""([\\s\\S]*?)"""'));
  if (!m) throw new Error(name + ' nao encontrado');
  return deep + m[1];
}

const html = `
<body>
  <div id="feed">
    <div><a href="https://www.linkedin.com/in/autor/">Autor do post</a></div>
    <div><a href="https://www.linkedin.com/in/coment1/">Comentarista 1</a></div>
    <div><a href="https://www.linkedin.com/in/coment2/">Comentarista 2</a></div>
    <div><a href="https://www.linkedin.com/in/coment3/">Comentarista 3</a></div>
    <div><a href="https://www.linkedin.com/in/premium/">Premium</a></div>
  </div>
  <dialog data-testid="dialog">
    <div id="modal-reacoes" data-testid="lazy-column">
      <div><a href="https://www.linkedin.com/in/ana/">Ana</a></div>
      <div><a href="https://www.linkedin.com/in/beto/">Beto</a></div>
      <div><a href="https://www.linkedin.com/in/carla/">Carla</a></div>
      <button id="btn-mais"><span>Exibir mais resultados</span></button>
    </div>
  </dialog>
</body>`;
// O modal do LinkedIn e um <dialog> NATIVO sem role="dialog" e o
// feed atras tem MAIS links
// /in/ que o modal (autor + comentaristas + Premium). Com o seletor
// antigo ('[role="dialog"]'), o scroll caia no feed ("scroll no
// fundo") e a captura trazia 24 num post com 11. A fixture imita o
// DOM real: o scroll TEM que mirar a lazy-column dentro do <dialog>,
// mesmo o feed tendo mais links.

const dom = new JSDOM(html, { pretendToBeVisual: true });
const { window } = dom;
const doc = window.document;

// jsdom nao faz layout: scrollHeight/clientHeight sao 0. Simula:
// o feed e rolavel e GRANDE, o modal e rolavel e tem os cards.
function stubScroll(el, scrollH, clientH) {
  Object.defineProperty(el, 'scrollHeight', { value: scrollH, configurable: true });
  Object.defineProperty(el, 'clientHeight', { value: clientH, configurable: true });
  el.getBoundingClientRect = () => ({ width: 400, height: clientH, top: 0, left: 0, right: 400, bottom: clientH });
}
stubScroll(doc.getElementById('feed'), 5000, 800);
stubScroll(doc.getElementById('modal-reacoes'), 1000, 200);
doc.querySelectorAll('*').forEach((el) => {
  if (!el.getBoundingClientRect || el.getBoundingClientRect().width === 0) {
    el.getBoundingClientRect = () => ({ width: 100, height: 20, top: 0, left: 0, right: 100, bottom: 20 });
  }
});

const sandbox = { document: doc, getComputedStyle: window.getComputedStyle.bind(window), console };
vm.createContext(sandbox);
function run(js) {
  const wrapped = '(function(){\n' + js.replace(/return [^;]+;\s*$/, (m) => m + '\n})();');
  // O JS termina com "return X;" — a IIFE precisa do return no fim.
  return vm.runInContext(wrapped, sandbox);
}

// 1) container certo: o modal, nao o feed.
const container = run(jsBlock('JS_SCROLLABLE'));
assert.strictEqual(container.id, 'modal-reacoes', 'scroll devia mirar o modal, veio: ' + (container && container.id));

// 2) clique em "Exibir mais resultados" (span dentro de button).
let clicado = false;
doc.getElementById('btn-mais').addEventListener('click', () => { clicado = true; });
const ok = run(jsBlock('JS_CLICK_MORE'));
assert.strictEqual(ok, true, 'JS_CLICK_MORE devia retornar true');
assert.strictEqual(clicado, true, 'o botao Exibir mais resultados devia ter sido clicado');

console.log('OK: scroll mira o modal com os cards e clica em Exibir mais resultados.');
