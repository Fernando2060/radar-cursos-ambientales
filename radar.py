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
            yield urljoin(base, html.unescape(href).strip()), t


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
               "area": cat["area"], "tipo": "Catálogo", "permanente": bool(cat.get("autoaprendizaje"))}


def bajar_bytes(url, maximo=8_000_000):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=45) as r:
            datos = r.read(maximo + 1)
        return datos if len(datos) <= maximo else None
    except Exception as e:
        print(f"  ! no se pudo bajar {url}: {e}", file=sys.stderr)
        return None


PDF_PREFERIDOS = re.compile(r"bases|convocatoria|brochure|informaci|cronograma|requisito|curso|programa|"
                            r"diptico|díptico|triptico|tríptico|lineamientos|extensi", re.I)


def pdfs_de(pagina, base, maximo=2):
    """Enlaces a PDF publicados en el anuncio (bases, brochure, cronograma), los más útiles primero."""
    vistos, lista = set(), []
    for href, texto in enlaces(pagina, base):
        if not re.search(r"\.pdf($|\?)", href, re.I) or href in vistos:
            continue
        vistos.add(href)
        lista.append((0 if PDF_PREFERIDOS.search(href + " " + texto) else 1, href))
    return [h for _, h in sorted(lista)[:maximo]]


def texto_de_pdf(datos, paginas=12):
    import logging
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        from pypdf import PdfReader
        import io
        lector = PdfReader(io.BytesIO(datos))
        partes = [(lector.pages[i].extract_text() or "") for i in range(min(paginas, len(lector.pages)))]
        return re.sub(r"\s+", " ", " ".join(partes))
    except Exception as e:  # sin pypdf, PDF escaneado o dañado
        print(f"  ! no se pudo leer un PDF: {e}", file=sys.stderr)
        return ""


OFICIALES = (".gob.pe", "campus.paho.org", "elearning.fao.org", "unccelearn.org", "cursos.iadb.org",
             "itcilo.org", "cepal.org", "capacitacionlaboral.trabajo.gob.pe")
NO_SEGUIR = re.compile(r"forms\.gle|docs\.google\.com/forms|forms\.office|forms\.cloud\.microsoft|"
                       r"login|logout|signup|registrarse|/user/|facebook|twitter|x\.com|instagram|"
                       r"linkedin|youtube|wa\.me|tiktok|mailto:", re.I)
BOTON_INSCRIPCION = re.compile(r"ingres|inscr|postul|más información|mas información|bases|convocatoria|"
                               r"requisit|cronograma|brochure|curso|programa|aula|matr", re.I)


def es_oficial(href):
    host = urlparse(href).netloc.lower()
    return any(host == d.lstrip(".") or host.endswith(d) for d in OFICIALES)


def cuerpo_html(pagina):
    """HTML del cuerpo del anuncio de gob.pe (sin menú ni pie), para no seguir enlaces del menú."""
    i = pagina.find("Campañas y eventos")
    if i < 0:
        i = pagina.find("Nota de prensa")
    j = pagina.find("Imprimir", max(i, 0) + 200)
    return pagina[max(i, 0):j if j > 0 else None]


def enlaces_inscripcion(pagina, base, maximo=2):
    """Botones del anuncio que llevan a otra página oficial: micrositio, plataforma o aula."""
    out = []
    for href, texto in enlaces(cuerpo_html(pagina), base):
        if href in out or NO_SEGUIR.search(href) or re.search(r"\.pdf($|\?)", href, re.I):
            continue
        if not es_oficial(href) or href.rstrip("/") == base.rstrip("/"):
            continue
        host, ruta = urlparse(href).netloc, urlparse(href).path
        if host == "www.gob.pe" and "/institucion/" in ruta and "/campa" not in ruta:
            continue  # menú o noticias de gob.pe
        # plataformas de cursos (OPS, FAO, etc.) se siguen siempre; en .gob.pe solo botones de inscripción
        if not host.endswith("gob.pe") or BOTON_INSCRIPCION.search(texto + " " + href):
            out.append(href)
        if len(out) >= maximo:
            break
    return out


def leer_pdfs(pagina, base, maximo=2):
    textos = []
    for h in pdfs_de(pagina, base, maximo):
        datos = bajar_bytes(h)
        if datos:
            textos.append(texto_de_pdf(datos))
        time.sleep(0.5)
    return [t for t in textos if t]


def material_del_anuncio(url):
    """Texto extra para completar inscripción y requisitos, sin iniciar sesión ni llenar nada:
    1) PDF enlazados en el anuncio; 2) páginas oficiales a las que lleva el botón de inscripción,
    sus PDF y, en el mismo sitio, sus secciones de requisitos o bases."""
    pag = bajar(url)
    if not pag:
        return "", []
    textos, visitados = leer_pdfs(pag, url), []
    for destino in enlaces_inscripcion(pag, url):
        p2 = bajar(destino)
        visitados.append(destino)
        if not p2:
            continue
        textos += leer_pdfs(p2, destino)  # primero las bases, que traen el cronograma completo
        host = urlparse(destino).netloc
        sub = [h for h, t in enlaces(p2, destino)
               if urlparse(h).netloc == host and not NO_SEGUIR.search(h)
               and re.search(r"requisit|inscr|bases|cronograma|convocatoria", h + " " + t, re.I)
               and not re.search(r"\.pdf($|\?)", h, re.I)]
        for h in list(dict.fromkeys(sub))[:2]:
            p3 = bajar(h)
            if p3:
                textos.append(texto_plano(p3)[:8000])
            time.sleep(0.5)
        textos.append(texto_plano(p2)[:8000])
        time.sleep(0.5)
    return " ".join(textos), visitados


def detalle_gobpe(url):
    pag = bajar(url)
    if not pag:
        return ""
    t = texto_plano(pag)
    # recorta menú y pie de página de gob.pe
    i = t.find("Campañas y eventos")
    if i < 0:
        i = t.find("Noticias")
    cuerpo = recortar(t[max(i, 0):])
    # año de la última actualización de la página, para fechas escritas sin año
    m = re.search(r"Último cambio \d{1,2} \w+ (20\d\d)", t)
    return cuerpo + (f" [ultimo cambio {m.group(1)}]" if m else "")


def recortar(t):
    """Deja solo el cuerpo del anuncio: corta en el primer botón Imprimir/Compartir."""
    for marca in ("Imprimir Compartir", "Sobre el Estado Peruano"):
        j = t.find(marca, 80)
        if j > 0:
            t = t[:j]
            break
    return t[:6000]


# ---------- vigencia de inscripción y requisitos ----------

MESES = {m: i + 1 for i, m in enumerate(
    ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
     "setiembre", "octubre", "noviembre", "diciembre"])}
MESES["septiembre"] = 9
RE_FECHA = re.compile(r"(\d{1,2})\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
                      r"setiembre|septiembre|octubre|noviembre|diciembre)(?:\s+(?:de|del)\s+(\d{4}))?", re.I)
RE_FECHA_NUM = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b")


def limpiar_fragmento(t, n):
    """Quita correos, teléfonos y enlaces, y corta el texto a n caracteres."""
    t = re.sub(r"\S+@\S+", "", t)
    t = re.sub(r"https?://\S+|\bforms\.\S+", "", t)
    t = re.sub(r"(\+?51)?\s?\b9\d{2}[\s-]?\d{3}[\s-]?\d{3}\b|\(\d{2,3}\)\s?\d{3}[\s-]?\d{4}", "", t)
    t = re.sub(r"\s+", " ", t).strip(" .;:-")
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def anio_base(texto, anio_hoy):
    """Año de referencia del anuncio: el más reciente que aparece escrito (sin pasar del próximo año)."""
    m = re.search(r"\[ultimo cambio (20\d\d)\]", texto)
    if m:
        return int(m.group(1))
    ys = [int(y) for y in re.findall(r"\b(20\d\d)\b", texto) if int(y) <= anio_hoy + 1]
    return max(ys) if ys else anio_hoy


def fechas_en(fragmento, anio_ref):
    """Fechas de un fragmento. Una fecha sin año toma el siguiente año escrito en el fragmento
    ("del 21 de setiembre al 15 de noviembre de 2026") o, si no hay, el año del anuncio."""
    out = []
    ms = list(RE_FECHA.finditer(fragmento))
    for i, m in enumerate(ms):
        d, mes, y = m.group(1), m.group(2), m.group(3)
        if not y:
            sig = next((x.group(3) for x in ms[i + 1:] if x.group(3)), None)
            y = sig or anio_ref
        try:
            out.append(dt.date(int(y), MESES[mes.lower()], int(d)))
        except ValueError:
            pass
    for d, mes, y in RE_FECHA_NUM.findall(fragmento):
        try:
            out.append(dt.date(int(y), int(mes), int(d)))
        except ValueError:
            pass
    return out


# Palabras que abren la parte de inscripción, en orden de preferencia.
CLAVES_INSCRIPCION = ["inscripciones", "inscripción", "inscripcion", "postulación", "postulacion",
                      "recepción de expedientes", "convocatoria", "registro", "matrícula", "plazo"]
# Palabras que suelen abrir la parte siguiente del cronograma (clases, examen, resultados).
FIN_INSCRIPCION = re.compile(r"(examen|evaluación|evaluacion|publicación|publicacion|resultados|inicio de|"
                             r"desarrollo|clases|duración|duracion|modalidad|vacantes|confirmación|envío)", re.I)


def extraer_inscripcion(texto, anio_hoy):
    """Busca el tramo del anuncio que dice hasta cuándo hay inscripción y su fecha de cierre."""
    anio_ref = anio_base(texto, anio_hoy)
    tl = texto.lower()
    for clave in CLAVES_INSCRIPCION:
        for m in re.finditer(re.escape(clave), tl):
            tramo = texto[m.start():m.start() + 150]
            f = FIN_INSCRIPCION.search(tramo, len(clave) + 3)
            if f:
                tramo = tramo[:f.start()]
            fs = fechas_en(tramo, anio_ref)
            if fs:
                return {"texto": limpiar_fragmento(tramo, 160), "cierre": max(fs).isoformat()}
    return None


def extraer_requisitos(texto):
    """Toma el tramo de requisitos o de público al que se dirige el curso."""
    patrones = [r"\bREQUISITOS\b", r"Requisitos\s*(?:de postulación|para postular|generales)?\s*:?",
                r"¿Quiénes pueden (?:postular|participar)\??", r"¿A quiénes? (?:está|va) dirigido\??",
                r"\bDirigido a\b", r"\bdirigido a\b", r"Perfil del postulante", r"\bPARTICIPANTES\b"]
    for pat in patrones:
        m = re.search(pat, texto)
        if not m:
            continue
        frag = texto[m.start():m.start() + 420]
        for fin in ("CRONOGRAMA", "Cronograma", "Beneficios", "¿Cómo", "¿Qué aprenderás", "Vacantes",
                    "PROCEDIMIENTO", "Inscripciones:", "Imprimir", "Metodología", "Objetivo"):
            j = frag.find(fin, 25)
            if j > 0:
                frag = frag[:j]
        return limpiar_fragmento(frag, 260)
    return None


def analizar_detalle(item, texto, hoy, texto_pdf=""):
    """Saca vigencia de inscripción y requisitos del anuncio; si no están, los busca en sus PDF."""
    t = recortar(texto)
    insc = extraer_inscripcion(t, hoy.year)
    req = extraer_requisitos(t)
    origen = []
    if texto_pdf and not insc:  # texto_pdf = PDF y páginas oficiales enlazadas
        insc = extraer_inscripcion(texto_pdf + " " + t[-30:], hoy.year)
        if insc:
            origen.append("inscripción")
    if texto_pdf and not req:
        req = extraer_requisitos(texto_pdf)
        if req:
            origen.append("requisitos")
    item["inscripcion"] = insc["texto"] if insc else ""
    item["cierre"] = insc["cierre"] if insc else ""
    item["requisitos"] = req or ""
    item["desde_pdf"] = origen
    todo = (t + " " + texto_pdf).lower()
    item["lleno"] = bool(re.search(r"cubrió su capacidad|cupo(s)? (lleno|cubierto|agotado)|vacantes agotadas|"
                                   r"no hay vacantes|inscripciones cerradas", todo))
    item["permanente"] = (not item["cierre"]) and bool(re.search(
        r"autoaprendizaje|autoformativ|a tu ritmo|a su propio ritmo|acceso libre|abierto todo el año|"
        r"disponible todo el año|inscripción permanente", todo))
    item["revisado_v"] = 2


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
    if item.get("lleno"):
        pts -= 4; motivos.append("cupo lleno")
    elif item.get("permanente"):
        motivos.append("abierto todo el año")
    elif item.get("cierre"):
        if item["cierre"] < dt.date.today().isoformat():
            pts -= 4; motivos.append("inscripción cerrada")
        else:
            motivos.append("inscripción abierta")
    nivel = ("Muy relevante" if pts >= u["muy_relevante"] else
             "Relevante" if pts >= u["relevante"] else "Otros")
    item.update(puntaje=pts, nivel=nivel, temas=temas, motivos=motivos, horas=h)
    return item


# ---------- salida ----------

def celda_inscripcion(it):
    if it.get("lleno"):
        return "<span class='ce'>Cupo lleno</span>"
    if it.get("permanente"):
        return "<span class='ab'>Abierto todo el año (autoaprendizaje)</span>"
    c = it.get("cierre")
    frase = html.escape(it.get("inscripcion") or "")
    if "inscripción" in it.get("desde_pdf", []):
        frase += " (según las bases o la página de inscripción)"
    if c:
        fecha = dt.date.fromisoformat(c).strftime("%d/%m/%Y")
        if c >= dt.date.today().isoformat():
            return f"<span class='ab'>Abierta hasta {fecha}</span><div class='f'>{frase}</div>"
        return f"<span class='ce'>Cerrada el {fecha}</span><div class='f'>{frase}</div>"
    if "requisitos" not in it:
        return "<span class='nd'>Aún no revisado</span>"
    return "<span class='nd'>Fechas no indicadas en el anuncio, sus PDF ni su página de inscripción</span>"


def pagina_html(items, generado):
    filas = []
    for it in items:
        if it["nivel"] == "Otros":
            continue
        filas.append(
            "<tr class='{c}'><td>{p}</td><td><a href='{u}'>{t}</a><div class='m'>{m}</div></td>"
            "<td>{ins}</td><td class='rq'>{rq}</td><td>{f}</td><td>{te}</td><td>{d}</td></tr>".format(
                ins=celda_inscripcion(it), rq=html.escape((it.get("requisitos") + (" (según las bases o la página de inscripción)" if "requisitos" in it.get("desde_pdf", []) else ""))
                             if it.get("requisitos") else "No indicados en el anuncio, sus PDF ni su página de inscripción"),
                c="muy" if it["nivel"] == "Muy relevante" else "rel", p=it["puntaje"],
                u=html.escape(it["url"]), t=html.escape(it["titulo"]),
                m=html.escape(", ".join(it["motivos"])), f=html.escape(it["fuente"]),
                te=html.escape(", ".join(it["temas"])), d=it["visto_desde"][:10]))
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Radar de cursos ambientales</title>
<style>body{{font-family:system-ui,sans-serif;margin:1.5rem;max-width:1100px}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:.45rem;vertical-align:top;text-align:left}}
tr.muy td:first-child{{font-weight:700;color:#0a6}} .m,.rq,.f{{color:#555;font-size:.85em}}
.ab{{color:#0a6;font-weight:600}} .ce{{color:#b33;font-weight:600}} .nd{{color:#888}}</style></head><body>
<h1>Radar de cursos ambientales gratuitos y especializados</h1>
<p>Actualizado: {generado}. Solo se leen páginas públicas; la inscripción se hace en la página de cada entidad.
Criterios y fuentes: <code>config/</code>.</p>
<table><tr><th>Puntaje</th><th>Curso o convocatoria</th><th>Inscripción</th><th>Requisitos</th><th>Fuente</th><th>Temas</th><th>Visto desde</th></tr>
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
            for k in ("senales", "horas_texto", "visto_desde", "inscripcion", "cierre", "requisitos",
                      "desde_pdf", "pdf_revisado", "revisado_v", "lleno", "permanente"):
                if k in prev:
                    it[k] = prev[k]
        else:
            it["visto_desde"] = ahora
            tn = normalizar(it["titulo"])
            # solo se abre el detalle de los anuncios que parecen formativos
            if it["tipo"] != "Catálogo" and leidos < a.max_detalles and any(contiene(tn, p) for p in formativo):
                it["texto"] = detalle_gobpe(it["url"]); leidos += 1
                extra, _ = material_del_anuncio(it["url"]) if it["texto"] else ("", [])
                analizar_detalle(it, it["texto"], hoy, extra)
                time.sleep(0.5)
            nuevos.append(it)
        actuales[it["url"]] = puntuar(it, crit, anio)

    # conserva lo visto antes aunque hoy no aparezca en la portada de la fuente
    for url, prev in previos.items():
        if url not in actuales:
            actuales[url] = puntuar(prev, crit, anio)

    # completa vigencia y requisitos de los anuncios relevantes que aún no los tienen
    if not a.sin_red:
        for it in sorted(actuales.values(), key=lambda x: -x["puntaje"]):
            if leidos >= a.max_detalles or it["nivel"] == "Otros":
                continue
            if it.get("revisado_v", 0) >= 2 or it["tipo"] == "Catálogo":
                continue
            texto = detalle_gobpe(it["url"]); leidos += 1
            if texto:
                analizar_detalle(it, texto, hoy, material_del_anuncio(it["url"])[0])
                it.pop("senales", None)
                it["texto"] = texto
                puntuar(it, crit, anio)
            else:
                it.update(inscripcion="", cierre="", requisitos="")
            time.sleep(0.5)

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
