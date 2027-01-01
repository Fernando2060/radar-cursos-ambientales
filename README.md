# Radar de cursos ambientales gratuitos y especializados

Busca cada día cursos y programas gratuitos y de varias semanas en temas ambientales,
gestión del riesgo, salud ambiental (incluido dengue y vectores) y seguridad y salud en el
trabajo, publicados por entidades del Estado peruano y por plataformas internacionales.

**Resultado:** `docs/index.html` (la lista ordenada por relevancia, se puede publicar con
GitHub Pages) y `docs/nuevos.md` (lo nuevo de la última búsqueda).

## Cómo funciona

1. Lee las páginas públicas de **Campañas** y **Noticias** de cada entidad en gob.pe
   (OEFA, MVCS, SERFOR, SUNASS, OSINERGMIN, SUNAFIL, MTPE, ENSAP, CENEPRED y más) y los
   catálogos públicos de Capacíta-T, OPS, FAO, UN CC:e-Learn, BID, OIT y CEPAL.
2. Abre el detalle de los anuncios nuevos que parecen cursos.
3. Les da un puntaje según `config/criterios.toml`: temas, si es gratis, certificado,
   horas, si es virtual; y resta si es de pago, corto, cerrado, de una edición pasada o
   solo para un público restringido.
4. Guarda todo en `data/cursos.json` y arma la página.

No inicia sesión en ninguna aula virtual ni guarda datos personales: de cada anuncio solo guarda
el título, el enlace y las palabras de los criterios que aparecen en él. La inscripción se hace
en la página de cada entidad.

## Cómo ajustarlo

- **Temas y pesos:** `config/criterios.toml` (sección `[temas]`).
- **Umbrales:** `muy_relevante`, `relevante`, horas mínimas.
- **Fuentes:** `config/fuentes.toml`. Para sumar una entidad de gob.pe basta su nombre corto
  de la dirección (por ejemplo `oefa` en `www.gob.pe/institucion/oefa`).
- Tras cambiar criterios: `python radar.py --sin-red` vuelve a puntuar sin descargar nada.

## Uso

```
pip install -r requirements.txt  # pypdf, para leer las bases en PDF
python radar.py                 # búsqueda completa (Python 3.11 o más)
python radar.py --sin-red       # solo recalcula puntajes
```

La búsqueda diaria corre sola con GitHub Actions (`.github/workflows/diario.yml`) a las
7:00 a. m. de Lima y guarda los resultados en el repositorio.

## Límites de esta primera versión

- gob.pe muestra en cada página solo los anuncios más recientes; lo anterior se conserva
  en `data/cursos.json` desde la primera búsqueda.
- El puntaje se basa en palabras: puede subir alguna noticia que no es un curso o dejar
  abajo uno bueno con título poco claro.
- Vigencia de inscripción y requisitos se toman del texto del anuncio; si no están, de sus PDF y de la página oficial a la que lleva el botón de inscripción (micrositio, plataforma o aula), con sus bases. Nunca inicia sesión ni llena formularios. Marca "Cupo lleno" y "Abierto todo el año" para cursos de autoaprendizaje. Si el dato está en un formulario externo o en un PDF escaneado, la tabla lo indica.
- Las aulas virtuales (OEFA, CENEPRED, Serfor Educa, ENAP) no se revisan por dentro.
