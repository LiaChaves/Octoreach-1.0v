"""Bypass de Shadow Root do LinkedIn ( 4.2 / 5.2).
O LinkedIn renderiza modais (#interop-outlet), mensagens e botoes dentro
de Shadow DOMs abertos e fechados. XPaths absolutos (/html/body/div[4]...)
falham. Este modulo faz UMA travessia profunda:
document -> el.shadowRoot (aberto) -> el.__octoShadowRoot (fechado,
exposto pelo hook CDP em OpenChrome.py) -> iframe.contentDocument
Regras:
- display: contents conta como visivel (wrappers SDUI com rect.width == 0).
- Match exato (exact_text=True) para "Conectar" nao clicar "Desconectar".
- Distinguir "nao encontrado" de "erro JS": metodos retornam None/False
em vez de levantar quando o elemento simplesmente nao existe."""
from __future__ import annotations

import time

# JS de travessia profunda — uma unica funcao reutilizada por tudo.
DEEP_JS = r"""
function __octoRoots(root){
  const out=[root];
  const walk=(node)=>{
    if(!node||!node.querySelectorAll) return;
    node.querySelectorAll('*').forEach(el=>{
      const sh = el.shadowRoot || el.__octoShadowRoot;
      if(sh){ out.push(sh); walk(sh); }
      if(el.tagName==='IFRAME'){
        try{ const d=el.contentDocument; if(d){ out.push(d); walk(d);} }catch(e){}
      }
    });
  };
  walk(root);
  return out;
}
function __octoVisible(el){
  if(!el) return false;
  const cs=getComputedStyle(el);
  if(cs.display==='none'||cs.visibility==='hidden'||cs.opacity==='0') return false;
  if(cs.display==='contents') return true; // wrapper SDUI: rect 0, mas visivel
  const r=el.getBoundingClientRect();
  return r.width>0 && r.height>0;
}
function __octoText(el){ return (el.innerText||el.textContent||'').trim(); }
"""

JS_FIND_BY_TEXT = DEEP_JS + r"""
const [needle, exact, tag] = arguments;
const roots=__octoRoots(document);
for(const root of roots){
  const els=root.querySelectorAll(tag||'button, a, [role="button"], div, span, li');
  for(const el of els){
    const t=__octoText(el);
    const ok = exact ? (t===needle) : (t.toLowerCase().includes(needle.toLowerCase()));
    if(ok && __octoVisible(el)) return el;
  }
}
return null;
"""

JS_CLICK_BY_TEXT = DEEP_JS + r"""
const [needle, exact] = arguments;
const roots=__octoRoots(document);
for(const root of roots){
  const els=root.querySelectorAll('button, a, [role="button"]');
  for(const el of els){
    const t=__octoText(el);
    const ok = exact ? (t===needle) : (t.toLowerCase().includes(needle.toLowerCase()));
    if(ok && __octoVisible(el)){ el.click(); return true; }
  }
}
return false;
"""

JS_SCROLLABLE = DEEP_JS + r"""
// A versao anterior devolvia o PRIMEIRO elemento rolavel do
// documento — na pagina do post, isso e o feed
// atras do modal de Reacoes, nao o modal. Rolar ele nao carrega nenhum
// curtidor, o scrollTop para de mudar na 2a volta e o loop quebra.
// Agora devolve o container rolavel que contem MAIS links /in/
// (a lista/modal que se quer carregar); empate: maior scrollHeight.
// Sem nenhum candidato, cai para document.scrollingElement (a pagina,
// que e o certo em /people/ e em /connections/).
const roots=__octoRoots(document);
let best=null, bestLinks=-1, bestH=0;
let bestDlg=null, bestDlgLinks=-1, bestDlgH=0;
for(const root of roots){
  const els=root.querySelectorAll('*');
  for(const el of els){
    if(!(el.scrollHeight>el.clientHeight+20)) continue;
    if(!__octoVisible(el)) continue;
    let n=0;
    try{ n=el.querySelectorAll('a[href*="/in/"]').length; }catch(e){}
    // Quando ha um modal aberto (o modal de Reacoes),
    // a lista que interessa e a DE DENTRO dele — o feed atras tem
    // autor, comentaristas e ate o cartao "Premium", e o scroll
    // antigo pegava o feed quando ele tinha mais links /in/ que o
    // modal. Com dialogo aberto, so valem os rolaveis de dentro
    // dele; sem dialogo, vale o melhor geral (o certo em /people/
    // e /connections/).
    // O modal de Reacoes e um elemento <dialog> NATIVO, sem atributo
    // role="dialog" (só data-testid="dialog"). O seletor antigo
    // '[role="dialog"]' NUNCA casava com ele — por isso a
    // preferencia por dialogo nunca engatou de verdade, o scroll
    // caia no feed atras do modal ("scroll no fundo") e os cards
    // vinham do documento inteiro (24 num post com 11/13). O
    // seletor agora casa com as tres formas: tag <dialog>,
    // role="dialog" e data-testid="dialog".
    const emDialogo = !!(el.closest && el.closest('dialog, [role="dialog"], [data-testid="dialog"]'));
    if(emDialogo){
      if(n>bestDlgLinks || (n===bestDlgLinks && el.scrollHeight>bestDlgH)){
        bestDlg=el; bestDlgLinks=n; bestDlgH=el.scrollHeight;
      }
    } else if(n>bestLinks || (n===bestLinks && el.scrollHeight>bestH)){
      best=el; bestLinks=n; bestH=el.scrollHeight;
    }
  }
}
return bestDlg || best || document.scrollingElement;
"""

JS_SCROLLABLE_GERAL = DEEP_JS + r"""
// Igual ao JS_SCROLLABLE, mas SEM a preferencia por dialogo: o
// scroll antigo, que funcionava nos curtidores, escolhia o rolavel
// com MAIS links /in/ no documento inteiro. A versao com dialogo
// passou a escolher um rolavel de dentro do modal que, na pratica,
// nao rolava a lista — o scroll parou de funcionar. Sem dialogo,
// vale o melhor geral (o certo em /people/ e /connections/).
const roots=__octoRoots(document);
let best=null, bestLinks=-1, bestH=0;
for(const root of roots){
  const els=root.querySelectorAll('*');
  for(const el of els){
    if(!(el.scrollHeight>el.clientHeight+20)) continue;
    if(!__octoVisible(el)) continue;
    let n=0;
    try{ n=el.querySelectorAll('a[href*="/in/"]').length; }catch(e){}
    if(n>bestLinks || (n===bestLinks && el.scrollHeight>bestH)){
      best=el; bestLinks=n; bestH=el.scrollHeight;
    }
  }
}
return best || document.scrollingElement;
"""

JS_TOTAL_CONEXOES = DEEP_JS + r"""
// Total de conexoes escrito no topo da pagina de conexoes
// ("1.342 conexoes" / "1,342 connections"). Varre o texto de todos
// os roots (o cabecalho fica fora da lista rolavel) e devolve o
// MAIOR numero encontrado antes de "conex" — o total e sempre o
// maior; outros "conexoes" na pagina sao contagens menores. 0 se
// a pagina ainda nao carregou o cabecalho ou nao for a pagina de
// conexoes.
const re=/([\d.,]+)\s*conex/gi;
let maior=0;
for(const root of __octoRoots(document)){
  const txt=root.body ? (root.body.innerText||'') : (root.innerText||'');
  let m;
  while((m=re.exec(txt))!==null){
    const n=parseInt(m[1].replace(/[.,]/g,''),10);
    if(!isNaN(n) && n>maior) maior=n;
  }
}
return maior;
"""

JS_CLICK_MORE = DEEP_JS + r"""
// Botao "ver mais" do LinkedIn: o texto fica num <span> dentro de um
// <button> ("Exibir mais resultados" / "Carregar mais" / "Show more
// results" / "Load more"). A versao 0.4v clicava o span
// //span[text()='Exibir mais resultados']; o JS_CLICK_BY_TEXT so
// procurava button/a/[role=button] e ignorava o resultado. Aqui
// procura button, span e a, e clica o botao mais proximo (ou o
// proprio elemento) — atravessando os shadow roots.
const textos=["exibir mais resultados","carregar mais","show more results","load more"];
const roots=__octoRoots(document);
for(const root of roots){
  const els=root.querySelectorAll('button, span, a, [role="button"]');
  for(const el of els){
    const t=__octoText(el).toLowerCase();
    if(!textos.some(x=>t===x || t.includes(x))) continue;
    if(!__octoVisible(el)) continue;
    const alvo=(el.tagName==='SPAN'||el.tagName==='A')
      ? (el.closest('button') || el) : el;
    try{ alvo.click(); return true; }catch(e){ try{ el.click(); return true; }catch(e2){} }
  }
}
return false;
"""

JS_CARDS = DEEP_JS + r"""
// A versao anterior so procurava
// <li> com a[href*="/in/"] dentro. No LinkedIn atual os cards NAO sao
// <li>: na pagina /company/totus/people/ o card e um <div> com
//   <a href="https://www.linkedin.com/in/vito-cobucci-neto-30118a379/">
//     <div><p><span>Vito Cobucci Neto</span></p></div>
//   </a>
//   <p>Gestor Comercial | Construcao de Novos Negocios | ...</p>
// e no modal de Reacoes as linhas tambem nao sao <li>. Resultado:
// get_cards() devolvia [] e a captura terminava com "Total: 0 perfis",
// mesmo com os nomes visiveis na tela. Agora a busca e por ANCORA:
// todo a[href*="/in/"] em todas as raizes (document + shadow roots),
// com o nome tirado do proprio <a> e, se ele for so o avatar (texto
// vazio), do primeiro texto do card que o contem; a headline e a
// segunda linha do card. Links que nao sao perfil (/in/ vazio,
// /in/ac/..., navegacao) sao descartados.
// Raiz opcional (arguments[0]): quando o scroll ja achou o container
// da lista (ex.: o modal de Reacoes), os cards sao lidos SO de dentro
// dele — sem isso, get_cards() varria o documento inteiro e trazia
// tambem o autor/comentaristas do feed atras do modal (16 perfis num
// post com 8 curtidores). Sem raiz, varre o documento.
const raiz=arguments[0]||document;
const out=[];
const roots=__octoRoots(raiz);
const seen=new Set();
function __octoClean(t){ return (t||'').replace(/\s+/g,' ').trim(); }
function __octoLines(el){
  return (el.innerText||el.textContent||'').split('\n')
    .map(s=>__octoClean(s))
    .filter(s=>s && !/^(2º|3º|1º)$/.test(s) && !/^(Conectar|Seguir|Enviar mensagem|Ver perfil)$/i.test(s));
}
function __octoNome(a){
  let linhas=__octoLines(a);
  if(linhas.length) return linhas[0];
  let el=a;
  for(let i=0;i<5 && el;i++){
    el=el.parentElement;
    if(!el) break;
    linhas=__octoLines(el);
    if(linhas.length) return linhas[0];
  }
  return '';
}
function __octoHeadline(a){
  const nome=__octoNome(a);
  let el=a;
  for(let i=0;i<5 && el;i++){
    el=el.parentElement;
    if(!el) break;
    // Parou de subir quando o ancestral ja contem varios perfis
    // (a lista/modal inteira): a headline dali seria de outro perfil.
    try{
      if(el.querySelectorAll && el.querySelectorAll('a[href*="/in/"]').length>1) return '';
    }catch(e){}
    const linhas=__octoLines(el);
    const idx=linhas.indexOf(nome);
    if(idx>=0 && linhas.length>idx+1) return linhas[idx+1];
    if(linhas.length>=2) return linhas[1];
  }
  return '';
}
for(const root of roots){
  root.querySelectorAll('a[href*="/in/"]').forEach(a=>{
    const raw=(a.getAttribute('href')||'').split('?')[0].split('#')[0];
    const m=raw.match(/\/in\/([^\/]+)\/?$/);
    if(!m || !m[1] || m[1].length<2) return;
    const href='https://www.linkedin.com/in/'+m[1]+'/';
    if(seen.has(href)) return;
    const nome=__octoNome(a);
    if(!nome || /^(Conectar|Seguir|Enviar mensagem|Ver perfil)$/i.test(nome)) return;
    if(!__octoVisible(a) && !__octoVisible(a.parentElement)) return;
    seen.add(href);
    out.push({nome: nome, url: href, headline: __octoHeadline(a)});
  });
}
return out;
"""

JS_CARD_INFO = DEEP_JS + r"""
// Mesma regra do JS_CARDS, para um unico elemento (li, div ou a).
const el=arguments[0];
const a=el.tagName==='A' ? el : el.querySelector('a[href*="/in/"]');
if(!a) return null;
const raw=(a.getAttribute('href')||'').split('?')[0];
const m=raw.match(/\/in\/([^\/]+)\/?$/);
if(!m) return null;
const nome=(a.innerText||a.textContent||'').trim().split('\n')[0].trim()
  || (el.innerText||el.textContent||'').trim().split('\n')[0].trim();
return {nome: nome, url: 'https://www.linkedin.com/in/'+m[1]+'/', headline: ''};
"""


def is_element_visible(driver, element) -> bool:
    """Visibilidade real, tratando display: contents como visivel."""
    try:
        return bool(driver.execute_script(
            DEEP_JS + "return __octoVisible(arguments[0]);", element))
    except Exception:
        return False


class ShadowDomNavigator:
    """Navegador profundo para Selenium + LinkedIn SDUI."""

    def __init__(self, driver):
        self.driver = driver
        # Container da lista achado pelo scroll (o modal de Reacoes,
        # a pagina /people/, etc.). get_cards le SO de dentro dele
        # quando existe — sem isso, o feed atras do modal entrava na
        # conta .
        self._container = None
        # Flags: preferir_dialogo=False volta o scroll antigo
        # (melhor rolavel geral, sem preferir o modal); usar_container
        # =False volta os cards do documento inteiro (sem restringir
        # ao container rolado). O padrao continua o comportamento
        # novo (dialogo + container), que funciona em /people/ e
        # /connections/; o GetLikers desliga os dois.
        self.preferir_dialogo = True
        self.usar_container = True
        self.somente_dialogo = False
        # (2a parte — o post com 11 curtidores trouxe 24):
        # somente_dialogo=True le os cards SO de dentro do modal
        # aberto ([role="dialog"]), mesmo com o scroll geral. E o
        # meio-termo certo para o GetLikers: o scroll com preferencia
        # por dialogo nao rolava o modal (revertido em 07/12), mas os
        # cards do documento inteiro trazem o autor e os comentaristas
        # do feed atras do modal. So o GetLikers liga esta flag.

    def find_by_text(self, texto: str, exact: bool = False, tag: str | None = None):
        try:
            return self.driver.execute_script(JS_FIND_BY_TEXT, texto, exact, tag)
        except Exception:
            return None

    def click_by_text(self, texto: str, exact: bool = False,
                      timeout: float = 8) -> bool:
        fim = time.time() + timeout
        while time.time() < fim:
            try:
                if self.driver.execute_script(JS_CLICK_BY_TEXT, texto, exact):
                    return True
            except Exception:
                pass
            time.sleep(0.5)
        return False

    def click_button_aria(self, fragmento_aria: str, timeout: float = 8) -> bool:
        """Botao por aria-label (ex.: 'Convidar ... se conectar')."""
        js = DEEP_JS + r"""
const [frag]=arguments;
for(const root of __octoRoots(document)){
  for(const el of root.querySelectorAll('button[aria-label]')){
    if(el.getAttribute('aria-label').includes(frag) && __octoVisible(el)){
      el.click(); return true;
    }
  }
}
return false;
"""
        fim = time.time() + timeout
        while time.time() < fim:
            try:
                if self.driver.execute_script(js, fragmento_aria):
                    return True
            except Exception:
                pass
            time.sleep(0.5)
        return False

    def click_enviar_mensagem(self, timeout: float = 8) -> bool:
        """Abre o compositor de mensagem do perfil : no perfil, 'Enviar mensagem' NAO e um
<button> com aria-label — e um <a href=".../messaging/
compose/?profileUrn=...&interop=msgOverlay"> com o texto num
<span> dentro. Por isso click_button_aria (so
button[aria-label]) nunca achava o link e o envio morria
(no reforco, em silencio: o `continue` sem log). Tenta,
nesta ordem: o link de compor (href), o botao por aria-label
e o texto 'Enviar mensagem'."""
        js = DEEP_JS + r"""
for(const root of __octoRoots(document)){
  for(const el of root.querySelectorAll('a[href*="/messaging/compose"]')){
    if(__octoVisible(el)){ el.click(); return true; }
  }
  for(const el of root.querySelectorAll('button[aria-label]')){
    const a=el.getAttribute('aria-label')||'';
    if(a.includes('Enviar mensagem') && __octoVisible(el)){ el.click(); return true; }
  }
}
return false;
"""
        fim = time.time() + timeout
        while time.time() < fim:
            try:
                if self.driver.execute_script(js):
                    return True
            except Exception:
                pass
            if self.click_by_text("Enviar mensagem", timeout=0.5):
                return True
            time.sleep(0.5)
        return False

    def click_send_button(self, timeout: float = 5) -> bool:
        """Clica o botao de envio do compositor : <button class="msg-form__send-button
...">Enviar</button> no rodape do overlay. O click_by_text
generico ('Enviar') pegava o PRIMEIRO 'Enviar' da pagina —
o link 'Enviar mensagem' do perfil atras do overlay — em
vez do botao de enviar. So clica quando esta habilitado
(o LinkedIn so habilita depois de digitar o texto)."""
        js = DEEP_JS + r"""
for(const root of __octoRoots(document)){
  for(const el of root.querySelectorAll('button.msg-form__send-button')){
    if(__octoVisible(el) && !el.disabled){ el.click(); return true; }
  }
}
return false;
"""
        fim = time.time() + timeout
        while time.time() < fim:
            try:
                if self.driver.execute_script(js):
                    return True
            except Exception:
                pass
            time.sleep(0.5)
        return False

    def has_text(self, texto: str, exact: bool = False) -> bool:
        return self.find_by_text(texto, exact=exact) is not None

    def scroll_to_bottom(self, max_scrolls: int = 60, pausa: float = 0.5) -> int:
        """Rola a lista ate o fim — o MESMO scroll para Curtidores
(modal de Reacoes), Funcionarios (/people/) e Conexoes
(/connections/), que e o que pediu .
Igual ao scroll da 0.4v que funcionava (ConnectionManager e
GetBusiness): rola o container, espera carregar e clica em
"Exibir mais resultados" / "Carregar mais" quando aparece.
Diferencas para a versao anterior, que falhava no modal:
- o container e o que contem os cards (JS_SCROLLABLE novo),
nao o primeiro rolavel do documento (o feed atras do modal);
- alem do scroll por JS, manda PAGE_DOWN no container
(o gesto da 0.4v, que dispara o carregamento do LinkedIn);
- o clique em "ver mais" procura tambem o <span> e clica o
botao dele (JS_CLICK_MORE), e o resultado e respeitado;
- so para quando NADA cresce por 3 voltas seguidas (nem
scrollHeight, nem n. de cards) — antes parava na 1a volta
em que o scrollTop nao mudava, que e exatamente quando o
botao "ver mais" aparece.
Retorna quantos scrolls foram feitos."""
        feitos = 0
        sem_progresso = 0
        ultimo_altura = -1
        ultimo_n_cards = -1
        js_rolavel = JS_SCROLLABLE if self.preferir_dialogo else JS_SCROLLABLE_GERAL
        el = None
        # (2a parte — a captura de conexoes demorava 5+ min):
        # cada volta rodava TRES varreduras do documento inteiro
        # (achar o rolavel, clicar em "ver mais" e contar os cards) —
        # numa lista de 1.300 conexoes, cada varredura leva segundos e
        # sao ~140 voltas. Agora o rolavel e achado UMA vez e reusado
        # (reacha so se ficar velho ou a cada 10 voltas), e o "ver
        # mais" + a contagem de cards so rodam quando a altura PAROU
        # de crescer — que e quando o botao aparece e quando a
        # contagem decide o fim. Enquanto a altura cresce, o progresso
        # ja esta provado e nao ha nada para varrer.
        for rodada in range(max_scrolls):
            if el is None or rodada % 10 == 0:
                try:
                    el = self.driver.execute_script(js_rolavel)
                except Exception:
                    el = None
                if el is None:
                    break
                self._container = el  # get_cards le so daqui em diante
            try:
                # 1) Rola ate o fim por JS (0.4v: scrollTop = scrollHeight).
                altura = self.driver.execute_script(
                    "arguments[0].scrollTop = arguments[0].scrollHeight;"
                    "return arguments[0].scrollHeight;", el)
                # 2) PAGE_DOWN no container (0.4v: html.send_keys(PAGE_DOWN)).
                try:
                    from selenium.webdriver.common.keys import Keys
                    el.send_keys(Keys.PAGE_DOWN)
                except Exception:
                    pass
                feitos += 1
            except Exception:
                el = None  # elemento ficou velho: reacha na proxima volta
                continue
            time.sleep(pausa)
            # Progresso barato: so a altura do container (um numero).
            try:
                altura_atual = self.driver.execute_script(
                    "return arguments[0].scrollHeight;", el)
            except Exception:
                altura_atual = altura
                el = None
            if altura_atual != ultimo_altura:
                # A lista cresceu: progresso provado, sem varrer o DOM.
                sem_progresso = 0
                ultimo_altura = altura_atual
                continue
            # Altura parou: pode ser o fim — ou o elemento rolavel
            # foi RECRIADO pelo LinkedIn (o lazy-column do modal de
            # Reacoes e re-renderizado quando a leva carrega; o
            # elemento guardado fica velho e a altura "nao cresce"
            # para sempre — foi o que deixou 7 curtidores para tras
            # num post com 39). Antes de declarar o fim, reacha o
            # rolavel uma vez e rola de novo.
            try:
                el_novo = self.driver.execute_script(js_rolavel)
            except Exception:
                el_novo = None
            if el_novo is not None and el_novo != el:
                el = el_novo
                self._container = el
                try:
                    self.driver.execute_script(
                        "arguments[0].scrollTop = arguments[0].scrollHeight;", el)
                except Exception:
                    pass
                time.sleep(pausa)
                continue
            # Ou o botao "ver mais". So agora vale o custo de varrer
            # o documento.
            try:
                if self.driver.execute_script(JS_CLICK_MORE):
                    time.sleep(0.5)
            except Exception:
                pass
            try:
                n_cards = len(self.get_cards())
            except Exception:
                n_cards = ultimo_n_cards
            # Sem crescimento de altura nem de cards por 3 voltas: fim.
            # (O clique em "ver mais" nao reseta sozinho: se ele nao
            # carregar nada por 3 voltas, o botao esta travado e o loop
            # tem que parar — senao ficaria clicando ate o max_scrolls.)
            if n_cards == ultimo_n_cards:
                sem_progresso += 1
                if sem_progresso >= 3:
                    break
            else:
                sem_progresso = 0
            ultimo_n_cards = n_cards
            ultimo_altura = altura_atual
        return feitos

    # Alias: o nome que GetLikers/GetBusiness/ConnectionManager usam.
    rolar_ate_fim = scroll_to_bottom

    def ler_total_conexoes(self) -> int:
        """Total de conexoes que o LinkedIn mostra no topo da pagina
de conexoes (ex.: '1.342 conexoes'). 0 se nao achou (pagina
ainda carregando ou texto em outro idioma)."""
        try:
            total = self.driver.execute_script(JS_TOTAL_CONEXOES)
            return int(total or 0)
        except Exception:
            return 0

    def get_cards(self) -> list[dict]:
        """Cards com link /in/ — so do container rolado (modal/pagina),
nao do documento inteiro (o feed atras do modal nao entra).
Com usar_container=False ,
le o documento inteiro, como o scroll antigo que funcionava.
Com somente_dialogo=True , le
SO de dentro do modal aberto ([role="dialog"]) — o scroll
continua geral (que funciona), mas o autor e os comentaristas
do feed atras do modal nao entram na conta."""
        try:
            if self.somente_dialogo:
                try:
                    # (3a parte): o modal e <dialog> nativo
                    # sem role="dialog" — ver o comentario em
                    # JS_SCROLLABLE. Sem a tag no seletor, o dialogo
                    # nunca era achado e os cards vinham do documento
                    # inteiro (24 num post com 11).
                    dialogo = self.driver.execute_script(
                        "return document.querySelector('dialog, [role=\"dialog\"], [data-testid=\"dialog\"]');")
                except Exception:
                    dialogo = None
                if dialogo is not None:
                    return list(self.driver.execute_script(
                        JS_CARDS, dialogo) or [])
            if self.usar_container and self._container is not None:
                return list(self.driver.execute_script(
                    JS_CARDS, self._container) or [])
            return list(self.driver.execute_script(JS_CARDS) or [])
        except Exception:
            # Container ficou velho (navegou de pagina): tenta o
            # documento inteiro uma vez, sem o container.
            if self._container is not None:
                self._container = None
                try:
                    return list(self.driver.execute_script(JS_CARDS) or [])
                except Exception:
                    return []
            return []

    def get_card_info(self, li_element) -> dict | None:
        try:
            return self.driver.execute_script(JS_CARD_INFO, li_element)
        except Exception:
            return None

    def compositor_aberto(self) -> bool:
        """True se o compositor de mensagem esta aberto. A prova nao
e a classe --is-compose (ela so aparece na mensagem NOVA) e
sim a caixa de texto do overlay — ela existe tanto na
conversa nova quanto na conversa com historico, embaixo das
mensagens. Antes, numa conversa com historico, o metodo
devolvia False e o envio desistia mesmo com a caixa ali."""
        js = DEEP_JS + r"""
for(const root of __octoRoots(document)){
  if(root.querySelector){
    const cx = root.querySelector('div.msg-form__contenteditable[contenteditable="true"]');
    if(cx && __octoVisible(cx)) return true;
    if(root.querySelector('.msg-overlay-conversation-bubble--is-compose')) return true;
  }
}
return false;
"""
        try:
            return bool(self.driver.execute_script(js))
        except Exception:
            return False

    def contar_mensagens_historico(self) -> int:
        """N. de itens clearfix no historico (0.3v: li[2] => ja houve troca)."""
        js = DEEP_JS + r"""
let n=0;
for(const root of __octoRoots(document)){
  n += root.querySelectorAll ? root.querySelectorAll('ul li.clearfix').length : 0;
}
return n;
"""
        try:
            return int(self.driver.execute_script(js) or 0)
        except Exception:
            return 0

    def inserir_texto_multiline(self, caixa, texto: str) -> bool:
        """Insere texto preservando quebras de linha (ProseMirror):
execCommand insertText + InputEvent, sem depender de pyperclip."""
        js = """
const [el, txt]=arguments;
el.focus();
document.execCommand('selectAll', false, null);
document.execCommand('insertText', false, txt);
el.dispatchEvent(new InputEvent('input', {bubbles:true, inputType:'insertText', data:txt}));
return el.innerText || el.textContent || '';
"""
        try:
            self.driver.execute_script(js, caixa, texto)
            return True
        except Exception:
            return False

    def anexar_arquivo(self, caminho: str) -> bool:
        """Anexa um arquivo (imagem etc.) no compositor de mensagem
aberto . O compositor do LinkedIn tem um <input type=file>
escondido — o JS o procura em todas as raizes (document +
shadow roots) e devolve o elemento; o Selenium manda o
caminho para ele com send_keys, como se a pessoa tivesse
escolhido o arquivo no seletor. True se o arquivo foi
entregue ao input."""
        js = DEEP_JS + r"""
for(const root of __octoRoots(document)){
  if(!root.querySelectorAll) continue;
  for(const inp of root.querySelectorAll('input[type="file"]')){
    const form = inp.closest('.msg-form, .msg-overlay-conversation-bubble, [class*="msg-form"]');
    if(form) return inp;
  }
}
const qualquer = document.querySelector('input[type="file"]');
return qualquer || null;
"""
        try:
            elemento = self.driver.execute_script(js)
            if elemento is None:
                return False
            elemento.send_keys(caminho)
            return True
        except Exception:
            return False
