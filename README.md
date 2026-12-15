# Dashboard Cosecha — John Deere Ceres Tolvas

Dashboard web para seguir la campaña en curso y compararla contra la anterior,
a partir de los datos exportados del John Deere Operations Center.

## Campañas

El dashboard muestra cuatro campañas con tres roles distintos:

| Rol | Campaña | Qué es |
|---|---|---|
| Actual | **2027** | La campaña en curso. Se actualiza cada semana. |
| Comparativo | **2026 parcial** | La 2026 recortada al mismo punto de campaña que lleva la 2027. Es contra la que se calculan los deltas. |
| Cerrada | **2026 Final** | El recorrido completo de la 2026. |
| Cerrada | **2025 Final** | El recorrido completo de la 2025. |

La campaña arranca en **diciembre**, no en enero. La 2027 empieza en dic 2026
y su comparativo, la 2026 parcial, empieza en dic 2025.

### Rotar de campaña

Se edita **un solo bloque** arriba de `index.html` (buscá `const CAMPANAS`):

```js
const CAMPANAS = {
  actual:      { label: '2027',  titulo: '2027',        color: '#58a6ff' },
  comparativo: { label: '2026',  titulo: '2026 parcial', color: '#f0b429' },
  cerradas: [
    { label: '2026F', titulo: '2026 Final', color: '#a78bfa' },
    { label: '2025F', titulo: '2025 Final', color: '#6ee7b7' },
  ],
};
```

El `label` tiene que coincidir con el año que lleva el nombre del `.geojson`
en `data/`. De ahí salen los KPIs, los botones, los colores, las leyendas y
las comparaciones: no hay que tocar nada más.

## Contenido

- **`index.html`** — El dashboard completo, autocontenido (Leaflet + Chart.js).
  Cinco pestañas:
  - 📍 Mapa & Resumen — mapa de lotes y KPIs comparativos
  - 📊 Comparación — actual contra comparativo, por cultivo y por partido
  - 🗂️ Detalle — tabla de lotes
  - 🚜 Máquinas — área y rendimiento por cosechadora
  - 💰 Rentabilidad — análisis económico
- **`limpiar_geojson.py`** — Procesa los GeoJSON crudos y genera `data/campos.json`.
  Deduce la campaña del nombre del archivo, traduce los cultivos y descarta
  outliers (lotes menores a 0,5 ha y rindes mayores a 15 t/ha).
  También **reparte los lotes cortados por el límite de partido**: al
  intersectar, QGIS parte el lote en dos pero copia los atributos enteros en
  cada pedazo, así que cada mitad se lleva la superficie y las toneladas
  completas. El script los detecta por `Field Operation ID` repetido con la
  misma `Area`, y reparte superficie y toneladas según lo que mide la
  geometría de cada pedazo, que sí está bien recortada. El rinde y la humedad
  no se tocan: son valores por hectárea. Avisa en pantalla con `[REPARTO]`.

  Distinto es el lote que cruza de un partido de la ADR a uno de afuera: como
  la capa se intersecta solo contra los 10 partidos de la ADR, el pedazo de
  afuera no viene en el archivo. Queda una sola feature con la `Area` entera,
  no hay ID repetido y el reparto ni lo ve. **Es a propósito: el criterio es
  que si el lote toca la ADR, cuenta entero.** Son 96 lotes entre las cuatro
  capas, que declaran 3.888,7 ha de las cuales 1.837,8 caen adentro —
  alrededor del 1% de cada campaña.
- **`data/campos.json`** — Lo que consume el dashboard. Es lo único que se publica.
- **`data/LEEME.txt`** — Qué capa va en cada nombre de archivo.

> Los GeoJSON crudos (80–115 MB cada uno) **no van al repositorio**. Ver `.gitignore`.

## Rutina semanal

1. Exportar del Operations Center y pasar por QGIS **las dos capas**: la 2027
   al día y la 2026 cortada en la misma fecha de campaña.
2. Dejarlas en `data/` como `interseccion2027.geojson` e `interseccion2026.geojson`.
3. Regenerar los datos:

   ```bash
   python limpiar_geojson.py
   ```

4. Ver el resultado antes de publicar:

   ```bash
   python -m http.server 8777
   ```

   y abrir `http://localhost:8777`. Abrir el `index.html` como archivo suelto
   no funciona: el navegador no lo deja leer `campos.json`.

5. Publicar:

   ```bash
   git add -A && git commit -m "Actualizo campos.json" && git push
   ```

Queda en vivo en https://clementecifuentes.github.io/dashboard-cosecha/

> El recorte de la 2026 se hace al exportar. El dashboard no guarda fechas,
> así que no puede avisar si el comparativo quedó corrido: si una semana se
> exporta la 2026 entera, el delta da mal sin ningún aviso.
