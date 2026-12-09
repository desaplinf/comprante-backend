# Módulo 5 – Backend: centros, catálogos con fechas, promociones, fotos, Mi lista y Cesta

Rutas nuevas:
- /centers (GET, POST, PATCH /{id}, DELETE /{id}, POST /select-all, POST /select-none)
- /offers/grouped  (?when=now|future|all)   /offers/{id}   /offers/{id}/image
- /shopping/from-offer/{id}   DELETE /shopping
- /basket (GET, POST, PATCH /{id}, DELETE /{id}, DELETE = LIMPIAR)
  /basket/from-offer/{id}  /basket/from-shopping/{id}  /basket/from-shopping  /basket/plan
- /remote-collect (?kind=all|offers|search&force=true)

Fuentes de tipo "search": URL del buscador de la web del centro con {q}, ej. https://tienda.es/buscar?q={q}
La base de datos se actualiza sola al arrancar (no hay que borrar nada en Neon).

## 5.1 Historial de folletos
- Cada folleto tratado queda en la tabla catalogs (historial). Si vuelve a aparecer (misma huella),
  NO se vuelve a pasar por la IA, aunque la recogida sea con force.
- Si alguna página falló (p. ej. cupo de Gemini), en la siguiente recogida se reintentan SOLO esas páginas.
- GET /catalogs = historial · DELETE /catalogs/{id} = olvidar un folleto mal leído para que se vuelva a analizar.

## 5.2 Índices de folletos y robots.txt
- Nuevo tipo de fuente "index": página oficial donde la cadena lista sus folletos.
  En cada recogida se buscan folletos nuevos; los que ya están en el historial ni se descargan.
- Se saltan folletos que no son de compra diaria (CATALOG_SKIP_WORDS: juguetes, decoración, electro...).
- Se respeta robots.txt: si una web prohíbe la lectura automática, la fuente queda en error con ese aviso.

## 5.3 Mi lista y Cesta
- POST /shopping/bulk (varias líneas) · POST /basket/from-shopping-selected {"ids": [...]} (Pasar a comprar)
- POST /basket/checkout?center_id= ("Compra hecha": guarda en historial y vacía la cesta)
- GET /purchases · GET /purchases/recent-items (Añadir últimas compras) · DELETE /purchases/{id}

## 5.4
- Se ignoran enlaces de menús/cabeceras/pies; los enlaces sin "folleto" en la URL solo valen si son tarjetas con imagen.
- PATCH /catalogs/{id} {"status": "ignored"|"active"}: ignorar un folleto inútil (no se vuelve a analizar).
- Si una página índice no da folletos, el error indica su título y cuántos enlaces tenía.
- Respuestas con charset=utf-8 (acentos bien en PowerShell).

## 5.5 PDFs de folletos
- La página índice también busca PDFs que no son enlaces <a> (botones de descarga, visores, iframes)
  y los PDFs que la página descarga por su cuenta.
- Hasta 24 páginas por folleto (MAX_PAGES_PER_CATALOG). Se saltan revistas.

## 5.6 Subir PDF desde el ordenador
- POST /catalogs/upload (multipart: file, center_id, title). Se analiza en el servidor (Render),
  que necesita GEMINI_API_KEY en sus variables de entorno. Script: subir_pdf.ps1

## 5.7
- Folletos que son páginas web (Aldi): se lee primero el texto (1 llamada a la IA); si da 8+ ofertas no se leen las imágenes.
- Páginas de PDF convertidas a JPEG (menos memoria en Render).

## 5.8 PDF subidos analizados por GitHub Actions
- POST /catalogs/upload guarda el PDF (tabla pending_uploads) y lanza GitHub Actions (only_uploads).
  Al terminar se borra el PDF guardado. GET /catalogs/uploads/pending muestra los que esperan o fallaron.
- Si fallan todas las páginas, el error indica el motivo (cupo de Gemini, clave...).
