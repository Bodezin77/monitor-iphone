#!/usr/bin/env python3
"""Monitor iPhone 17 Pro novo: avisa no celular (ntfy) quando o preço cair na faixa.
Só biblioteca padrão. Uso: python monitor.py   (ou: python monitor.py --teste)"""
import html, json, os, re, sys
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET

# Avisa de PRECO_MAX para baixo (se cair abaixo de 7.000 melhor ainda).
# O piso só ignora valores de parcela/acessório.
PRECO_PISO, PRECO_MAX = 4000, 7700

# 1) Links diretos de anúncios (Amazon, Magalu, Kabum, Mercado Livre...). Cole os seus aqui.
PRODUTOS = [
    # "https://www.amazon.com.br/dp/XXXXXXXXXX",
]

# 2) Feeds de promoção (pegam cupom e relâmpago postados por sites/comunidades).
FEEDS = [
    "https://news.google.com/rss/search?q=" + urllib.parse.quote('"iphone 17 pro" when:1d')
    + "&hl=pt-BR&gl=BR&ceid=BR:pt-419",
    "https://tecnoblog.net/achados/feed/",
]

ESTADO = "state.json"
UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36")
RE_PRECO = re.compile(r"R\$\s*([0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{2})?|[0-9]+(?:,[0-9]{2})?)")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", errors="replace")


def para_float(v, br=False):
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if br or "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def limpar(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def titulo_ok(t):
    t = t.lower()
    if not re.search(r"iphone\s*17\s*pro", t):
        return False
    if re.search(r"(?<!\d)(512|1024)\s*gb|(?<!\d)[12]\s*tb", t):  # só 256 GB
        return False
    return not re.search(r"\b(max|air|usado|seminovo|recondicionado|vitrine|capa|pel[ií]cula|case|carregador)\b", t)


def na_faixa(p):
    return p is not None and PRECO_PISO <= p <= PRECO_MAX


def parcelado(texto):
    """'12x de R$ 641,58' -> (total, '12x de R$ 641,58'). Total parcelado = n * parcela."""
    res = []
    for n, v in re.findall(r"(\d{1,2})\s*x\s*(?:de\s*)?R\$\s*([\d.,]+)", texto, re.I):
        v = para_float(v, True)
        if v and int(n) >= 6:
            res.append((round(int(n) * v, 2), "%sx de %s" % (n, brl(v))))
    return res


def precos_json(o):
    achados = []
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("price", "lowPrice") and not isinstance(v, (dict, list)):
                achados.append(para_float(v))
            else:
                achados += precos_json(v)
    elif isinstance(o, list):
        for i in o:
            achados += precos_json(i)
    return achados


def ler_produto(url):
    h = get(url)
    precos = []
    for m in re.finditer(r'<script[^>]+ld\+json[^>]*>(.*?)</script>', h, re.S | re.I):
        try:
            precos += precos_json(json.loads(m.group(1)))
        except ValueError:
            pass
    for m in re.finditer(r'(?:product:price:amount|og:price:amount)"[^>]*content="([^"]+)"', h):
        precos.append(para_float(m.group(1)))
    for m in re.finditer(r'a-offscreen">\s*R\$\s*([\d.,]+)', h):
        precos.append(para_float(m.group(1)))
    precos = [p for p in precos if p and p >= 1000]
    t = re.search(r"<title[^>]*>(.*?)</title>", h, re.S | re.I)
    return limpar(t.group(1))[:80] if t else url, (min(precos) if precos else None)


def ler_feed(url):
    itens = []
    for it in ET.fromstring(get(url)).iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        d = {"titulo": "", "texto": "", "link": "", "id": ""}
        for c in it:
            tag = c.tag.split("}")[-1]
            if tag == "title":
                d["titulo"] = limpar(c.text)
            elif tag in ("description", "summary", "content", "encoded"):
                d["texto"] += " " + limpar(c.text)
            elif tag == "link":
                d["link"] = c.text or c.attrib.get("href", "")
            elif tag in ("guid", "id"):
                d["id"] = c.text or ""
        itens.append(d)
    return itens


def notificar(titulo, msg, link=None):
    topico = os.environ.get("NTFY_TOPIC")
    if not topico:
        print("[sem NTFY_TOPIC]", titulo, "|", msg)
        return
    corpo = {"topic": topico, "title": titulo, "message": msg, "priority": 5,
             "tags": ["rotating_light", "moneybag"]}
    if link:
        corpo["click"] = link
    req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=20).read()


def brl(p):
    return "R$ {:,.2f}".format(p).replace(",", "X").replace(".", ",").replace("X", ".")


def main():
    if "--teste" in sys.argv:
        notificar("Teste do monitor", "Se você viu isso, o push está funcionando.")
    try:
        estado = json.load(open(ESTADO))
    except (OSError, ValueError):
        estado = {}
    ok_fontes = 0

    for url in PRODUTOS:
        try:
            nome, p = ler_produto(url)
            print("PRODUTO", "OK" if p else "SEM PREÇO", p, url[:70])
            ok_fontes += bool(p)
            if na_faixa(p) and estado.get(url) != p:
                notificar("iPhone 17 Pro: " + brl(p), nome + "\n(preço de tela; confira parcelado e cupom no site)", url)
            if p:
                estado[url] = p
        except Exception as e:
            print("PRODUTO ERRO", url[:70], e)

    for url in FEEDS:
        try:
            itens = ler_feed(url)
            print("FEED OK", len(itens), "itens", url[:70])
            ok_fontes += 1
            for it in itens:
                if not titulo_ok(it["titulo"]):
                    continue
                texto = it["titulo"] + " " + it["texto"]
                cands = [(q, "") for q in (para_float(m, True) for m in RE_PRECO.findall(texto))]
                cands += parcelado(texto)
                faixa = [c for c in cands if na_faixa(c[0])]
                chave = it["id"] or it["link"]
                if not faixa or chave in estado:
                    continue
                p, parc = min(faixa)
                extras = [parc + " (total parcelado)"] if parc else []
                if not re.search(r"(?<!\d)256\s*gb", texto, re.I):
                    extras.append("confira se é 256 GB")
                if re.search(r"rel[aâ]mpago", texto, re.I):
                    extras.append("RELÂMPAGO")
                cupom = re.search(r"cupom\s*[:\-]?\s*([A-Z0-9]{4,20})\b", texto)
                if cupom:
                    extras.append("cupom " + cupom.group(1))
                elif re.search(r"cupom", texto, re.I):
                    extras.append("com cupom")
                notificar("iPhone 17 Pro: " + brl(p), it["titulo"][:120] + ("\n" + " | ".join(extras) if extras else ""), it["link"])
                estado[chave] = p
        except Exception as e:
            print("FEED ERRO", url[:70], e)

    if ok_fontes == 0 and not estado.get("_falha"):
        notificar("Monitor sem fontes", "Nenhuma fonte respondeu. Veja o log no GitHub Actions.")
        estado["_falha"] = 1
    elif ok_fontes:
        estado.pop("_falha", None)

    if len(estado) > 800:
        estado = dict(list(estado.items())[-500:])
    json.dump(estado, open(ESTADO, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
