"""Monitoramento de conexoes — snapshot inicial vs novas ( 4.8/5.8).
Regra essencial da 0.3v, preservada exatamente:
- PRIMEIRO monitoramento (nenhuma conexao monitorada ainda): TODAS as
conexoes da conta sao gravadas com status 'Bloqueado' e
conexao_nova=0 — conexoes antigas NAO recebem o script automatico.
- Monitoramentos SEGUINTES: so conexoes novas (ausentes do snapshot
anterior) entram como 'Conectado', conexao_nova=1, aptas ao
SendMenssage.py.
- Convites pendentes (status 'Enviado'):
em getMyConnections -> 'Conectado', conexao_nova=1
em sentInvitation -> segue 'Enviado'
em nenhum dos dois -> 'Sem convite pendente'
(nunca assumir 'Recusado' sem sinal explicito.)
Via Voyager (preferencial): getMyConnections paginado + sentInvitation.
Via Selenium (fallback): https://www.linkedin.com/mynetwork/invite-connect/connections/
com ShadowDomNavigator (scroll profundo + a[href*='/in/'])."""
from __future__ import annotations

import time

from config import normalizar_url_perfil
from database import Database, RateLimiter
from shadow_dom_utils import ShadowDomNavigator

URL_CONEXOES = "https://www.linkedin.com/mynetwork/invite-connect/connections/"


class Controle_de_conexoes:
    def __init__(self, driver=None, db: Database | None = None,
                 rate_limiter: RateLimiter | None = None, voyager=None):
        self.driver = driver
        self.db = db or Database()
        self.rate_limiter = rate_limiter or RateLimiter(self.db)
        self.voyager = voyager
        # : parada no topo (ver _coletar_selenium).
        self._parou_no_topo = False
        self._total_pagina = 0

    # Compat 0.3v: nome antigo do metodo.
    def capturar_conexoes(self):
        return self.monitorar_conexoes()

    def _snapshot_existe(self) -> bool:
        """True se ja houve ao menos um monitoramento (qualquer perfil
com origem conexao_monitorada ou conexao_nova=0)."""
        rows = self.db.listar_perfis(
            "origem = 'conexao_monitorada' OR conexao_nova = 0")
        return len(rows) > 0

    def _aplicar_snapshot(self, conexoes_atuais: list[dict]) -> dict:
        """Aplica a regra Bloqueado(0) vs Conectado(1). Retorna estatisticas."""
        primeiro = not self._snapshot_existe()
        atuais = {}
        for c in conexoes_atuais:
            url = normalizar_url_perfil(c.get("url") or "")
            if url and "/in/" in url:
                atuais[url] = c.get("nome") or ""
        existentes = {normalizar_url_perfil(p["url"]): p
                      for p in self.db.listar_perfis()}
        novas = bloqueadas = atualizadas = 0
        # : o snapshot da primeira vez grava 1.300+ perfis —
        # um upsert por perfil (cada um com conexao e commit proprios)
        # travava igual ao filtro de 160. Junta tudo num lote so.
        lote = []
        # 1) Conexoes atuais: snapshot inicial -> Bloqueado; senao, novas -> Conectado
        for url, nome in atuais.items():
            anterior = existentes.get(url)
            if anterior is None:
                if primeiro:
                    lote.append((nome, url,
                                 {"origem": "conexao_monitorada",
                                  "status_conexao": "Bloqueado",
                                  "conexao_nova": 0}))
                    bloqueadas += 1
                else:
                    lote.append((nome, url,
                                 {"origem": "conexao_monitorada",
                                  "status_conexao": "Conectado",
                                  "conexao_nova": 1}))
                    novas += 1
            elif anterior.get("status_conexao") == "Enviado":
                # Convite aceito: virou conexao.
                lote.append((nome, url, {"status_conexao": "Conectado",
                                         "conexao_nova": 1}))
                atualizadas += 1
            elif anterior.get("status_conexao") in (
                    "Conectado", "Bloqueado", "Mensagem enviada"):
                # Ja e conexao — mantem o status (Bloqueado e
                # Mensagem enviada sao protegidos, nao se mexe).
                pass
            else:

                # curtidor ou funcionario ("Não realizado") que VIROU
                # conexao, ou "Sem convite pendente". Antes esse caso
                # caia em NENHUM ramo: o perfil ficava "Não
                # realizado", nao contava como nova, e o top-5 da
                # proxima vez falhava de novo — o Giovane era a
                # conexao mais recente e continuava "Não realizado"
                # no banco. Por isso a operacao dela coletou 95 e
                # disse "0 novas": rolou a lista toda atras de 5
                # conhecidas em seguida, e os curtidores que viraram
                # conexao nunca viravam "Conectado".
                if primeiro:
                    lote.append((nome, url,
                                 {"origem": "conexao_monitorada",
                                  "status_conexao": "Bloqueado",
                                  "conexao_nova": 0}))
                    bloqueadas += 1
                else:
                    lote.append((nome, url,
                                 {"status_conexao": "Conectado",
                                  "conexao_nova": 1}))
                    novas += 1
        self.db.upsert_perfis_em_lote(lote)
        # 2) Convites pendentes que nao estao mais na lista: sem a
        # listagem Voyager nao ha como saber se o convite ainda esta
        # pendente — mantem-se 'Enviado' ate a pessoa aparecer como
        # conexao (caso 1 acima).
        return {"primeiro_monitoramento": primeiro, "novas": novas,
                "bloqueadas_snapshot": bloqueadas,
                "enviados_aceitos": atualizadas,
                "total_atuais": len(atuais)}

    # Verificar Conexoes e so Selenium: a listagem Voyager devolvia
    # 400 e o erro aparecia mesmo quando funcionava. A Voyager
    # continua sendo usada para extrair perfis e ler o Inbox; so a
    # listagem de conexoes mudou de lado.

    def _urls_conhecidas_como_conexao(self) -> set[str]:
        """URLs que o banco JA conhece como conexao (Conectado,
Bloqueado, Enviado, Mensagem enviada, Sem convite pendente).
Quem esta no banco so como curtidor/funcionario ('Nao
realizado') NAO conta — se ele virou conexao, e novidade e
tem que ser detectado ."""
        from database import STATUS_PROTEGIDOS
        conhecidos = STATUS_PROTEGIDOS | {"Sem convite pendente"}
        return {normalizar_url_perfil(p["url"])
                for p in self.db.listar_perfis()
                if p.get("status_conexao") in conhecidos
                and normalizar_url_perfil(p["url"])}

    def _coletar_selenium(self, pausa: float = 0.5) -> list[dict]:
        if not self.rate_limiter.registrar("connectionmanager:listar", URL_CONEXOES):
            print("Rate limit atingido: 100 ações / 24h.")
            return []
        self.driver.get(URL_CONEXOES)
        time.sleep(3)
        nav = ShadowDomNavigator(self.driver)
        # Correcao : antes o scroll tinha teto
        # fixo de 80 voltas e parava em ~840 conexoes, sem relacao
        # com o total real. Agora le o total escrito no topo da
        # pagina ("1.342 conexoes") e so para quando os cards
        # carregados chegarem nele — com ate 5 tentativas, porque o
        # LinkedIn as vezes trava o carregamento e volta a carregar
        # depois de uma pausa.
        total = 0
        for _ in range(5):  # cabecalho pode demorar a aparecer
            total = nav.ler_total_conexoes()
            if total > 0:
                break
            time.sleep(2)
        self._parou_no_topo = False
        self._total_pagina = total
        # : verificar conexoes
        # NAO precisa mais rolar a lista inteira e recapturar tudo —
        # isso demora e pode duplicar informacao. O LinkedIn lista
        # as conexoes da mais recente para a mais antiga, entao as 5
        # primeiras do topo dizem se tem novidade: se as 5 ja estao
        # no banco como conexao, ninguem novo conectou e a operacao
        # para aqui, sem rolar nada. Se alguma das 5 e nova, rola e
        # capta SO as novas, parando quando encontra 5 conhecidas
        # em seguida (o resto ja esta no banco).
        conhecidos = self._urls_conhecidas_como_conexao()
        topo = [c for c in nav.get_cards()[:5]
                if normalizar_url_perfil(c.get("url", ""))
                and "/in/" in normalizar_url_perfil(c.get("url", ""))]
        if topo and all(normalizar_url_perfil(c.get("url", ""))
                        in conhecidos for c in topo):
            print(f"As {len(topo)} conexões mais recentes já estão "
                  "no banco — ninguém novo conectou. Parando sem rolar "
                  "a lista.")
            self._parou_no_topo = True
            return [{"nome": (c.get("nome") or "").strip(),
                     "url": normalizar_url_perfil(c.get("url", ""))}
                    for c in topo]
        if total > 0:
            print(f"Total na página: {total} conexões — vou rolando "
                  "em trechos e parando quando chegar nas que já "
                  "estão no banco (só as novas interessam).")
        else:
            print("Aviso: Não consegui ler o total de conexões da página — "
                  "vou rolar até o fim da lista.")
        conexoes, vistos = [], set()
        tentativas = 0
        sem_crescimento = 0
        while True:
            antes = len(conexoes)
            # : o scroll agora e em TRECHOS curtos (10
            # voltas por vez) em vez de uma unica rolada ate o fim.
            # Antes, o scroll_to_bottom sozinho ja carregava a lista
            # inteira — e a checagem de \"so as novas\" depois dele nao
            # economizava nada. Em trechos, a checagem roda a cada
            # trecho e o scroll para assim que encontra as conhecidas.
            nav.scroll_to_bottom(max_scrolls=10, pausa=pausa)
            for card in nav.get_cards():
                url = normalizar_url_perfil(card.get("url", ""))
                nome = (card.get("nome") or "").strip()
                if not url or "/in/" not in url or url in vistos:
                    continue
                vistos.add(url)
                conexoes.append({"nome": nome, "url": url})
            tentativas += 1
            # : capta SO as novas — quando a lista chega
            # em 5 conhecidas em seguida (e ja achou ao menos 1
            # nova), o resto e antigo e ja esta no banco: para de
            # rolar, sem recapturar tudo.
            conhecidos_seguidos = 0
            for c in reversed(conexoes):
                if normalizar_url_perfil(c["url"]) in conhecidos:
                    conhecidos_seguidos += 1
                else:
                    break
            novos = sum(1 for c in conexoes
                        if normalizar_url_perfil(c["url"]) not in conhecidos)
            if novos > 0 and conhecidos_seguidos >= 5:
                print(f"{novos} conexão(ões) nova(s) encontrada(s) — "
                      "cheguei nas que já estão no banco, parando de "
                      "rolar (o resto já foi capturado antes).")
                break
            if total > 0 and len(conexoes) >= total:
                break
            if total <= 0 and len(conexoes) == antes:
                print(f"Lista parou de crescer em {len(conexoes)} "
                      "conexões — salvando o que veio.")
                break
            # : o total da pagina e o ALVO, mas o
            # numero nunca fecha exato — no meio ha gente que excluiu
            # a propria conta (o LinkedIn conta, mas a linha nao
            # carrega). Se um trecho nao trouxe NINGUEM novo, espera
            # 2s e tenta de novo (o LinkedIn as vezes trava o
            # carregamento e volta depois) — so desiste depois de 3
            # trechos seguidos sem crescimento.
            if len(conexoes) == antes:
                sem_crescimento += 1
                if sem_crescimento >= 3:
                    print(f"Lista parou de crescer em {len(conexoes)}/"
                          f"{total} conexões — o resto deve ser de contas "
                          "excluídas/desativadas. Salvando o que veio.")
                    break
                print(f"{len(conexoes)}/{total} conexões carregadas — "
                      "tentando de novo...")
                time.sleep(2)
                continue
            sem_crescimento = 0
            if tentativas >= 60:
                print(f"Aviso: Lista travou em {len(conexoes)}/{total} conexões "
                      "depois de 60 trechos — o LinkedIn parou de "
                      "carregar mais. Salvando o que veio.")
                break
        if total > 0 and len(conexoes) < total:
            print(f"Aviso: {len(conexoes)} de {total} conexões carregadas "
                  "(a diferença pode ser de contas excluídas — "
                  "o número nunca fecha exato).")
        return conexoes

    def monitorar_conexoes(self) -> dict:
        print("Monitorando conexões...")
        self._ultimas_enviadas: set[str] = set()
        self._ultimas_conectadas: set[str] = set()
        # ( — "não foi pela api, pode
        # deixar pelo selenium mesmo que é melhor"): a listagem pela
        # Voyager devolvia "Request failed with status code 400" e o
        # erro aparecia no Status MESMO quando a operacao funcionava
        # (caia para o Selenium e completava). Verificar Conexoes
        # agora e SO Selenium — a Voyager nem e tentada aqui. A regra
        # continua a de : primeira vez pega tudo; nas
        # proximas, olha as 5 mais recentes do topo e, se ja estiverem
        # no banco, desconsidera (ninguem novo conectou).
        # A reconciliacao de pendentes ('Enviado' -> 'Sem convite
        # pendente') dependia da listagem Voyager (sentInvitation) e
        # saiu junto: sem ela, 'Enviado' fica 'Enviado' ate a pessoa
        # aparecer na lista de conexoes — ai o snapshot marca
        # 'Conectado' (ver _aplicar_snapshot).
        if self.driver is None:
            print("Sem driver Selenium para verificar conexões.")
            return {"novas": 0, "total_atuais": 0}
        try:
            conexoes = self._coletar_selenium()
        except Exception as e:
            print(f"Erro ao listar conexões: {e}")
            return {"novas": 0, "total_atuais": 0}
        stats = self._aplicar_snapshot(conexoes)
        # : quando parou no topo (as 5 mais recentes ja
        # conhecidas), o snapshot so viu 5 — mas o total real e o da
        # pagina, lido do cabecalho sem rolar.
        if getattr(self, "_parou_no_topo", False) and self._total_pagina:
            stats["total_atuais"] = self._total_pagina
        print(f"Monitoramento: {stats['total_atuais']} conexões atuais, "
              f"{stats['novas']} novas (Conectado), "
              f"{stats['bloqueadas_snapshot']} no snapshot inicial (Bloqueado).")
        return stats
