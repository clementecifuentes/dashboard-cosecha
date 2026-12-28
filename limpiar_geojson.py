
"""
LIMPIAR GEOJSON — John Deere Ceres Tolvas
==========================================
Lee los archivos GeoJSON de la carpeta 'data' y genera un archivo
'campos.json' liviano con solo los datos necesarios para el dashboard.

Uso: python limpiar_geojson.py
"""

import json, os, glob, re, math, datetime

def classify(name):
    if not name: return 'OTROS'
    n = name.lower()
    if 'wheat' in n: return 'Trigo'
    if 'barley' in n: return 'Cebada'
    if 'oats' in n: return 'Avena'
    if 'soybeans' in n or 'soybean' in n: return 'Soja'
    if 'corn' in n: return 'Maiz'
    if 'canola' in n: return 'Canola'
    if 'pea_trapper' in n: return 'Arvejas'
    if 'sunflower' in n: return 'Girasol'
    return 'OTROS'

# Rendimiento máximo plausible por cultivo (t/ha).
# Valores superiores indican error en los datos fuente.
MAX_REND_HA = {
    'Soja':    15.0,
    'Maiz':    15.0,
    'Girasol': 15.0,
    'Trigo':   15.0,
    'Cebada':  15.0,
    'Avena':   15.0,
    'Canola':  15.0,
}
MIN_AREA_HA = 0.5   # lotes menores a esto son artefactos de medición

# ── Reparto de los lotes cortados por el límite de partido ──────────────────
# Al intersectar con los partidos, QGIS parte en dos los lotes que cruzan un
# límite, pero COPIA los atributos originales en cada pedazo: cada mitad se
# lleva la superficie y las toneladas ENTERAS del lote. Sin corregir eso, el
# total de la campaña y los totales por partido quedan inflados de los dos
# lados del límite.
# Las geometrías, en cambio, sí están bien recortadas (se verificó que la suma
# de los pedazos reproduce la superficie declarada), así que se puede repartir
# Area y Yield (tons) según lo que mide cada pedazo.
# El rinde (yt/area) y la humedad no cambian: son valores por hectárea.

def _anillo_ha(anillo, cos_lat):
    """Área en hectáreas de un anillo lon/lat, por fórmula del cordón sobre un
    plano equirectangular. Es aproximada, pero alcanza de sobra para calcular
    en qué proporción se reparte un lote entre dos partidos."""
    n = len(anillo)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = anillo[i][0], anillo[i][1]
        x2, y2 = anillo[(i + 1) % n][0], anillo[(i + 1) % n][1]
        s += x1 * y2 - x2 * y1
    # grados^2 -> m^2 -> ha
    return abs(s) / 2.0 * (111320.0 * cos_lat) * 110540.0 / 10000.0

def geom_ha(geom):
    """Área en hectáreas de un Polygon o MultiPolygon, restando los huecos."""
    if not geom:
        return 0.0
    tipo = geom.get('type')
    if tipo == 'Polygon':
        poligonos = [geom.get('coordinates') or []]
    elif tipo == 'MultiPolygon':
        poligonos = geom.get('coordinates') or []
    else:
        return 0.0

    lat0 = None
    for poli in poligonos:
        for anillo in poli:
            if anillo:
                lat0 = anillo[0][1]
                break
        if lat0 is not None:
            break
    if lat0 is None:
        return 0.0
    cos_lat = math.cos(math.radians(lat0))

    total = 0.0
    for poli in poligonos:
        for i, anillo in enumerate(poli):
            a = _anillo_ha(anillo, cos_lat)
            total += a if i == 0 else -a   # el primer anillo es el borde, el resto huecos
    return max(total, 0.0)

def factores_reparto(features):
    """Devuelve ({indice: factor}, lotes_repartidos, ha_duplicadas).

    factor 1.0  -> el lote va entero (no está repetido)
    factor <1   -> es un pedazo: lleva esa fracción de superficie y toneladas
    factor 0.0  -> astilla descartada; su parte se sumó a los otros pedazos
    """
    por_id = {}
    for i, feat in enumerate(features):
        p = feat.get('properties') or {}
        fid = p.get('Field Operation ID') or p.get('Field Operation Id')
        if fid:
            por_id.setdefault(fid, []).append(i)

    factores = {}
    lotes = 0
    ha_duplicadas = 0.0

    for idxs in por_id.values():
        if len(idxs) < 2:
            continue
        declaradas = [round(float(features[i]['properties'].get('Area') or 0), 2)
                      for i in idxs]
        if len(set(declaradas)) > 1:
            # Las superficies ya vienen distintas en cada pedazo: alguien ya
            # las repartió y no hay doble conteo que corregir.
            continue

        geo = [geom_ha(features[i].get('geometry')) for i in idxs]
        # Las astillas no se emiten como lote propio: su parte va a los demás.
        validos = [k for k, g in enumerate(geo) if g >= MIN_AREA_HA]
        if not validos:
            validos = [max(range(len(geo)), key=lambda k: geo[k])]
        suma = sum(geo[k] for k in validos)

        for k, i in enumerate(idxs):
            if suma <= 0:
                factores[i] = 1.0 / len(idxs)   # sin geometría util: mitades iguales
            elif k in validos:
                factores[i] = geo[k] / suma
            else:
                factores[i] = 0.0

        lotes += 1
        ha_duplicadas += declaradas[0] * (len(idxs) - 1)

    return factores, lotes, ha_duplicadas

# La campaña sale del nombre del archivo: interseccion2027.geojson -> '2027',
# interseccion2026F.geojson -> '2026F'. La 'F' marca una campaña cerrada.
SEASON_RE = re.compile(r'(\d{4})\s*(F?)', re.IGNORECASE)

def season_label(nombre):
    m = SEASON_RE.search(nombre.replace('.geojson', ''))
    if not m:
        return None
    return m.group(1) + m.group(2).upper()

# Capas que el dashboard espera encontrar en data/. Sirve para avisar cuando
# falta alguna: el script no puede deducirlo solo, porque deduce la campaña del
# nombre de los archivos que SÍ están.
# ACTUALIZAR al rotar de campaña, junto con el bloque CAMPANAS de index.html.
CAPAS_ESPERADAS = {
    '2027':  ('interseccion2027.geojson',  'campaña en curso, desde dic 2026'),
    '2026':  ('interseccion2026.geojson',  'avance semanal de la 2026, recortado al mismo punto que la 2027'),
    '2026F': ('interseccion2026F.geojson', 'campaña 2026 cerrada'),
    '2025F': ('interseccion2025F.geojson', 'campaña 2025 cerrada'),
}

carpeta = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
archivos = glob.glob(os.path.join(carpeta, '*.geojson'))

if not archivos:
    print(f"No se encontraron archivos .geojson en: {carpeta}")
    input("Presioná Enter para cerrar...")
else:
    print(f"Encontrados {len(archivos)} archivo(s):\n")
    all_fields = []
    labels_cargados = set()
    ultima_por_capa = {}

    for archivo in sorted(archivos):
        nombre = os.path.basename(archivo)
        label = season_label(nombre)
        if not label:
            print(f"  ! {nombre}: no pude deducir la campaña del nombre, lo salteo.")
            print(f"    Renombralo con el año, por ejemplo interseccion2027.geojson")
            continue

        try:
            with open(archivo, encoding='utf-8') as f:
                gj = json.load(f)
            features = gj.get('features', [])
            size = os.path.getsize(archivo) / 1024

            factores, n_repartidos, ha_duplicadas = factores_reparto(features)
            if n_repartidos:
                print(f"    [REPARTO] {n_repartidos} lote(s) cortado(s) por el límite de "
                      f"partido: se reparten {ha_duplicadas:,.1f} ha que venían duplicadas")

            for idx, feat in enumerate(features):
                factor = factores.get(idx, 1.0)
                if factor <= 0:
                    continue   # astilla: su superficie se sumó a otro pedazo del mismo lote
                p = feat.get('properties', {})
                partido = (p.get('PARTIDO') or p.get('partido') or 'DESCONOCIDO').upper()
                entry = {
                    'org':    p.get('Organization Name') or p.get('org') or '—',
                    'partido': partido,
                    'crop':   classify(p.get('Crop Name') or p.get('crop') or ''),
                    'area':   round(float(p.get('Area')          or p.get('area') or 0) * factor, 1),
                    'yt':     round(float(p.get('Yield (tons)')  or p.get('yt')   or 0) * factor, 1),
                    'ya':     round(float(p.get('Yield Average') or p.get('ya')   or 0), 2),
                    'mo':     round(float(p.get('Moisture Average') or p.get('mo') or 0), 1),
                    'file':   label,
                    'mvin':   p.get('Machine VIN')   or p.get('mvin') or '—',
                    'mmod':   p.get('Machine Model') or p.get('mmod') or '—',
                }

                # ── Filtro de outliers ──────────────────────────────────────
                if entry['area'] < MIN_AREA_HA:
                    print(f"    [FILTRO] Área mínima: {entry['org']} {entry['crop']} {entry['area']} ha")
                    continue
                if entry['area'] > 0:
                    rend = entry['yt'] / entry['area']
                    max_r = MAX_REND_HA.get(entry['crop'], 15.0)
                    if rend > max_r:
                        print(f"    [FILTRO] Rinde imposible: {entry['org']} {entry['crop']} {rend:.1f} t/ha ({entry['area']} ha) — max {max_r} t/ha")
                        continue
                # ────────────────────────────────────────────────────────────

                all_fields.append(entry)
            # Hasta que fecha llega la capa. No se guarda en campos.json: va
            # aparte, solo para que el header diga de cuando son los datos.
            fechas = [(p0.get('End Date') or p0.get('Start Date') or '')[:10]
                      for p0 in (f0.get('properties') or {} for f0 in features)]
            fechas = [d for d in fechas if d]
            if fechas:
                ultima_por_capa[label] = max(fechas)
            labels_cargados.add(label)
            print(f"  v {nombre} [{label}]: {len(features)} lotes, {size:.0f}KB")
        except Exception as e:
            print(f"  x Error en {nombre}: {e}")

    # ── Capas que faltan ────────────────────────────────────────────────────
    faltan = [(lbl, dat) for lbl, dat in CAPAS_ESPERADAS.items()
              if lbl not in labels_cargados]
    if faltan:
        print("\n  ! FALTA(N) CAPA(S) QUE EL DASHBOARD ESPERA:")
        for lbl, (arch, que_es) in faltan:
            print(f"      data/{arch}")
            print(f"        campaña {lbl} — {que_es}")
        print("    No es un error: el dashboard anda igual, pero las tarjetas que")
        print("    dependen de esa campaña van a decir \"sin base\" en vez de un")
        print("    porcentaje, porque no hay contra que comparar.")
        print("    El archivo lo generás vos exportando del Operations Center y")
        print("    pasandolo por QGIS. Ver data/LEEME.txt.")

    output_path = os.path.join(carpeta, 'campos.json')
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(all_fields, f, ensure_ascii=False, separators=(',', ':'))

    size_final = os.path.getsize(output_path) / 1024
    print(f"\n  v campos.json generado: {len(all_fields)} lotes totales, {size_final:.0f}KB")

    # ── Fecha de actualización ──────────────────────────────────────────────
    # Archivo aparte para no tocarle la forma a campos.json, que es una lista
    # plana. Si no está, el dashboard no muestra la fecha y sigue andando.
    meta = {
        'generado': datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'datos_hasta': max(ultima_por_capa.values()) if ultima_por_capa else None,
        'por_capa': ultima_por_capa,
        'lotes': len(all_fields),
    }
    meta_path = os.path.join(carpeta, 'actualizado.json')
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"  v actualizado.json: datos hasta {meta['datos_hasta']}")
    print("\nListo! Recarga el dashboard en el browser.")
    input("Presioná Enter para cerrar...")
