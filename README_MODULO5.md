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
