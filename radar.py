#!/usr/bin/env python3
"""Radar de cursos ambientales gratuitos y especializados.

Lee páginas públicas (gob.pe y catálogos), puntúa cada anuncio según
config/criterios.toml y genera:
  data/cursos.json   todos los anuncios vistos con su puntaje
  docs/index.html    página con la lista ordenada por relevancia
  docs/nuevos.md     lo nuevo de la última ejecución

No inicia sesión en ninguna aula virtual y no usa datos personales.
Uso:  python radar.py [--max-detalles N] [--solo-gobpe]
"""
import argparse, datetime as dt, html, json, re, sys, time, tomllib, unicodedata
import urllib.request, urllib.error
from pathlib import Path
from urllib.parse import urljoin, urlparse

RAIZ = Path(__file__).resolve().parent
UA = "Mozilla/5.0 (compatible; radar-cursos-ambientales/1.0)"
LIMA = dt.timezone(dt.timedelta(hours=-5))


def leer_toml(nombre):
    with open(RAIZ / "config" / nombre, "rb") as f:
        return tomllib.load(f)


def bajar(url, intentos=2, pausa=1.0):
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "es"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", errors="ignore")
        except Exception as e:  # red, 403, timeout
            err = e
            time.sleep(pausa * (i + 1))
    print(f"  ! no se pudo leer {url}: {err}", file=sys.stderr)
    return None


def texto_plano(s):
    s = re.sub(r"(?is)<(script|style|noscript|svg).*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def normalizar(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def contiene(texto_norm, palabra):
    """Busca la palabra al inicio de una palabra del texto ("curso" no coincide con "concurso").
    Las palabras cortas (4 letras o menos, como "sig") deben coincidir completas."""
    p = normalizar(palabra)
    fin = r"\b" if (len(p) <= 4 and p.isalnum()) else ""
    inicio = r"\b" if p[:1].isalnum() else ""
    return re.search(inicio + re.escape(p) + fin, texto_norm) is not None


def enlaces(pagina, base):
    for href, cuerpo in re.findall(r'(?is)<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', pagina):
        t = texto_plano(cuerpo)
        if t:
            yield urljoin(base, html.unescape(href)), t


# ---------- lectura de fuentes ----------

def items_gobpe(ent):
    slug = ent["slug"]
    for tipo, ruta in (("Campaña", "campa%C3%B1as"), ("Noticia", "noticias")):
        url = f"https://www.gob.pe/institucion/{slug}/{ruta}"
        pag = bajar(url)
        if not pag:
            continue
        patron = re.compile(rf"https://www\.gob\.pe/institucion/{re.escape(slug)}/{ruta}/\d+")
        vistos = set()
        for href, titulo in enlaces(pag, url):
            href = href.split("?")[0]
            if patron.match(href) and href not in vistos and len(titulo) > 8:
                vistos.add(href)
                yield {"url": href, "titulo": titulo[:220], "fuente": ent["nombre"],
                       "area": ent["area"], "tipo": tipo}
        time.sleep(0.5)


def items_catalogo(cat):
    pag = bajar(cat["url"])
    if not pag:
        return
    patron = re.compile(cat.get("patron", "."))
    host = urlparse(cat["url"]).netloc
    vistos = set()
    for href, titulo in enlaces(pag, cat["url"]):
        if urlparse(href).netloc != host or not patron.search(href):
            continue
        if href in vistos or len(titulo) < 12:
            continue
        vistos.add(href)
        yield {"url": href, "titulo": titulo[:220], "fuente": cat["nombre"],
               "area": cat["area"], "tipo": "Catálogo"}


def detalle_gobpe(url):
    pag = bajar(url)
    if not pag:
        return ""
    t = texto_plano(pag)
    # recorta menú y pie de página de gob.pe
    i = t.find("Campañas y eventos")
    if i < 0:
        i = t.find("Noticias")
    return recortar(t[max(i, 0):])


def recortar(t):
    """Deja solo el cuerpo del anuncio: corta en el primer botón Imprimir/Compartir."""
    for marca in ("Imprimir Compartir", "Sobre el Estado Peruano"):
        j = t.find(marca, 80)
        if j > 0:
            t = t[:j]
            break
    return t[:6000]


# ---------- puntaje ----------

def horas(texto):
    hs = [int(h) for h in re.findall(r"(\d{2,4})\s*horas", texto, re.I) if 1 < int(h) < 2000]
    return max(hs) if hs else None


def todas_las_palabras(crit):
    ps = list(crit["formativo"]["palabras"])
    for grupo in ("temas", "positivas", "negativas"):
        for cfg in crit[grupo].values():
            ps += cfg["palabras"]
    return sorted(set(ps))


def resumir_texto(item, crit):
    """Reemplaza el texto del anuncio por las palabras de los criterios que aparecen en él
    y las horas declaradas. Así no se guarda ni publica el texto completo (que puede traer
    nombres, correos o teléfonos de terceros)."""
    texto = item.pop("texto", None)
    if texto is None:
        return
    tn = normalizar(recortar(texto))
    item["senales"] = [p for p in todas_las_palabras(crit) if contiene(tn, p)]
    item["horas_texto"] = horas(texto)


def puntuar(item, crit, anio):
    resumir_texto(item, crit)
    tn = normalizar(item["titulo"]) + " | " + " | ".join(normalizar(p) for p in item.get("senales", []))
    titulo_n = normalizar(item["titulo"])
    pts, motivos, temas = 0, [], []
    for tema, cfg in crit["temas"].items():
        if any(contiene(tn, p) for p in cfg["palabras"]):
            pts += cfg["peso"]; temas.append(tema)
    # el título debe decir que es un curso o programa; si no, es otra noticia
    if not any(contiene(titulo_n, p) for p in crit["formativo"]["palabras"]):
        pts -= 6; motivos.append("no parece un curso")
    anios = [int(y) for y in re.findall(r"\b(20\d\d)\b", item["titulo"])]
    if anios and max(anios) < anio:
        pts -= 5; motivos.append("edición pasada")
    for nombre, cfg in crit["positivas"].items():
        if any(contiene(tn, p) for p in cfg["palabras"]):
            pts += cfg["peso"]; motivos.append(nombre)
    for nombre, cfg in crit["negativas"].items():
        base = titulo_n if nombre in ("corto", "resultado") else tn
        if any(contiene(base, p) for p in cfg["palabras"]):
            pts -= cfg["peso"]; motivos.append(nombre)
    h = item.get("horas_texto") or horas(item["titulo"])
    u = crit["umbrales"]
    if h:
        if h >= u["horas_especializacion"]:
            pts += 3; motivos.append(f"{h} h")
        elif h >= u["horas_buenas"]:
            pts += 2; motivos.append(f"{h} h")
        elif h < u["horas_minimas"]:
            pts -= 3; motivos.append(f"solo {h} h")
        else:
            motivos.append(f"{h} h")
    nivel = ("Muy relevante" if pts >= u["muy_relevante"] else
             "Relevante" if pts >= u["relevante"] else "Otros")
    item.update(puntaje=pts, nivel=nivel, temas=temas, motivos=motivos, horas=h)
    return item


# ---------- salida ----------

def pagina_html(items, generado):
    filas = []
    for it in items:
        if it["nivel"] == "Otros":
            continue
        filas.append(
            "<tr class='{c}'><td>{p}</td><td><a href='{u}'>{t}</a><div class='m'>{m}</div></td>"
            "<td>{f}</td><td>{te}</td><td>{d}</td></tr>".format(
                c="muy" if it["nivel"] == "Muy relevante" else "rel", p=it["puntaje"],
                u=html.escape(it["url"]), t=html.escape(it["titulo"]),
                m=html.escape(", ".join(it["motivos"])), f=html.escape(it["fuente"]),
                te=html.escape(", ".join(it["temas"])), d=it["visto_desde"][:10]))
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Radar de cursos ambientales</title>
<style>body{{font-family:system-ui,sans-serif;margin:1.5rem;max-width:1100px}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:.45rem;vertical-align:top;text-align:left}}
tr.muy td:first-child{{font-weight:700;color:#0a6}} .m{{color:#666;font-size:.85em}}</style></head><body>
<h1>Radar de cursos ambientales gratuitos y especializados</h1>
<p>Actualizado: {generado}. Solo se leen páginas públicas; la inscripción se hace en la página de cada entidad.
Criterios y fuentes: <code>config/</code>.</p>
<table><tr><th>Puntaje</th><th>Curso o convocatoria</th><th>Fuente</th><th>Temas</th><th>Visto desde</th></tr>
{''.join(filas)}</table></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-detalles", type=int, default=80,
                    help="máximo de páginas de detalle nuevas a leer por ejecución")
    ap.add_argument("--solo-gobpe", action="store_true")
    ap.add_argument("--sin-red", action="store_true",
                    help="no lee fuentes; solo vuelve a puntuar lo guardado (útil al cambiar criterios)")
    a = ap.parse_args()

    fuentes, crit = leer_toml("fuentes.toml"), leer_toml("criterios.toml")
    ruta_datos = RAIZ / "data" / "cursos.json"
    previos = {}
    if ruta_datos.exists():
        previos = {x["url"]: x for x in json.loads(ruta_datos.read_text(encoding="utf-8"))}
    hoy = dt.datetime.now(LIMA)
    ahora, anio = hoy.strftime("%Y-%m-%d %H:%M"), hoy.year

    encontrados = []
    for ent in ([] if a.sin_red else fuentes["gobpe"]["entidades"]):
        print(f"gob.pe/{ent['slug']}")
        encontrados += list(items_gobpe(ent))
    if not (a.solo_gobpe or a.sin_red):
        for cat in fuentes.get("catalogos", []):
            print(f"catálogo {cat['nombre']}")
            encontrados += list(items_catalogo(cat))

    formativo = crit["formativo"]["palabras"]
    nuevos, leidos = [], 0
    actuales = {}
    for it in encontrados:
        if it["url"] in actuales:
            continue
        prev = previos.get(it["url"])
        if prev:
            for k in ("senales", "horas_texto", "visto_desde"):
                if k in prev:
                    it[k] = prev[k]
        else:
            it["visto_desde"] = ahora
            tn = normalizar(it["titulo"])
            # solo se abre el detalle de los anuncios que parecen formativos
            if it["tipo"] != "Catálogo" and leidos < a.max_detalles and any(contiene(tn, p) for p in formativo):
                it["texto"] = detalle_gobpe(it["url"]); leidos += 1
                time.sleep(0.5)
            nuevos.append(it)
        actuales[it["url"]] = puntuar(it, crit, anio)

    # conserva lo visto antes aunque hoy no aparezca en la portada de la fuente
    for url, prev in previos.items():
        if url not in actuales:
            actuales[url] = puntuar(prev, crit, anio)

    items = sorted(actuales.values(), key=lambda x: (-x["puntaje"], x["titulo"]))
    ruta_datos.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    (RAIZ / "docs" / "index.html").write_text(pagina_html(items, ahora), encoding="utf-8")

    rel = [x for x in nuevos if x["nivel"] != "Otros"]
    rel.sort(key=lambda x: -x["puntaje"])
    lineas = [f"# Nuevos cursos relevantes ({ahora})", ""]
    if previos and not a.sin_red:
        lineas += [f"- **{x['titulo']}** ({x['fuente']}, puntaje {x['puntaje']}): {x['url']}" for x in rel] or ["Nada nuevo relevante hoy."]
    else:
        lineas += ["Primera ejecución: todo lo encontrado es nuevo. Revisa docs/index.html."]
    (RAIZ / "docs" / "nuevos.md").write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print(f"{len(items)} anuncios, {len(nuevos)} nuevos, {len(rel)} nuevos relevantes, {leidos} detalles leídos")


if __name__ == "__main__":
    main()
