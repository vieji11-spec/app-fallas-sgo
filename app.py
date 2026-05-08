import streamlit as st
import zipfile
import xml.etree.ElementTree as ET
from shapely.geometry import LineString, Point, Polygon
import pyproj
import requests
import os
import folium
from streamlit_folium import st_folium

# --- CONFIGURACIÓN ---
st.set_page_config(page_title="Localizador de Fallas Avanzado", page_icon="⚡", layout="centered")
st.title("⚡ Localizador de Fallas Doble Extremo")
st.markdown("Cálculo de zona de incertidumbre con datos de ambos relés, mapa interactivo y radar de infraestructura civil.")

archivo_kmz = "TRANSNOASDE12918.kmz"

lista_lineas = [
    'AÑA-BAN', 'RHO-TNO', 'SCO-QUI', 'LBA-SGE', 'SCO-AÑA', 
    'SCE-SCO', 'SGO-RHO', 'BRA-LBE', 'LBA-RHO', 'QUI-CGA', 
    'CGA-MQU', 'LBA-LBE', 'SGS-SGO500', 'SSR-LOR', 'SCE-SGE', 
    'SGO-SGO500', 'SCE-SGS', 'SGO-FAN'
]

# --- CACHÉ PARA LECTURA RÁPIDA DEL KMZ ---
@st.cache_data
def extraer_datos_linea(kmz_path, nombre_linea):
    with zipfile.ZipFile(kmz_path, 'r') as kmz:
        kml_filename = [n for n in kmz.namelist() if n.endswith('.kml')][0]
        with kmz.open(kml_filename, 'r') as kml_file:
            tree = ET.parse(kml_file)
            
    root = tree.getroot()
    carpeta_linea = None
    
    for folder in root.findall('.//{*}Folder'):
        name_node = folder.find('{*}name')
        if name_node is not None and nombre_linea.upper() == name_node.text.upper().strip():
            carpeta_linea = folder
            break
            
    if carpeta_linea is None:
        for folder in root.findall('.//{*}Folder'):
            name_node = folder.find('{*}name')
            if name_node is not None and nombre_linea.upper() in name_node.text.upper():
                carpeta_linea = folder
                break
                
    if carpeta_linea is None:
        return None, None

    linea_coords = []
    for placemark in carpeta_linea.findall('.//{*}Placemark'):
        linea_node = placemark.find('.//{*}LineString/{*}coordinates')
        if linea_node is not None and not linea_coords:
            coords = linea_node.text.strip().split()
            linea_coords = [tuple(map(float, c.split(',')[:2])) for c in coords]
            break

    piquetes = []
    for folder in carpeta_linea.findall('.//{*}Folder'):
        name_node = folder.find('{*}name')
        if name_node is not None and "PIQUETES" in name_node.text.upper():
            for placemark in folder.findall('.//{*}Placemark'):
                p_name = placemark.find('{*}name')
                nombre = p_name.text if p_name is not None else "Desconocido"
                punto_node = placemark.find('.//{*}Point/{*}coordinates')
                if punto_node is not None:
                    lon, lat = map(float, punto_node.text.strip().split(',')[:2])
                    piquetes.append({'nombre': nombre, 'lon': lon, 'lat': lat})
            break
            
    return linea_coords, piquetes

# --- INTERFAZ DE USUARIO ---
linea_seleccionada = st.selectbox("Seleccionar Línea AT:", sorted(lista_lineas))

if not os.path.exists(archivo_kmz):
    st.error(f"Falta el archivo {archivo_kmz}. Súbelo a GitHub.")
    st.stop()

linea_coords, piquetes = extraer_datos_linea(archivo_kmz, linea_seleccionada)

if not linea_coords:
    st.error("No se pudo extraer la geometría de esta línea.")
    st.stop()

# Proyecciones base
crs_wgs84 = pyproj.CRS('EPSG:4326')
crs_metros = pyproj.CRS(proj='aeqd', lat_0=linea_coords[0][1], lon_0=linea_coords[0][0])
to_meters = pyproj.Transformer.from_crs(crs_wgs84, crs_metros, always_xy=True).transform
to_latlon = pyproj.Transformer.from_crs(crs_metros, crs_wgs84, always_xy=True).transform

linea_m = LineString([to_meters(lon, lat) for lon, lat in linea_coords])
longitud_total_km = linea_m.length / 1000

# Proyectar piquetes para saber cuál es el primero y el último
piquetes_proyectados = []
for p in piquetes:
    pm = Point(to_meters(p['lon'], p['lat']))
    prog = linea_m.project(pm)
    piquetes_proyectados.append({'nombre': p['nombre'], 'prog': prog, 'lon': p['lon'], 'lat': p['lat'], 'pm': pm})

# Ordenar piquetes por progresión para identificar extremos
piquetes_proyectados.sort(key=lambda x: x['prog'])
nombre_inicio = piquetes_proyectados[0]['nombre'] if piquetes_proyectados else "Desconocido"
nombre_fin = piquetes_proyectados[-1]['nombre'] if piquetes_proyectados else "Desconocido"

st.info(f"📏 **Longitud de la traza:** {longitud_total_km:.2f} km\n\n🗼 **Extremo A (Inicio):** Piquete {nombre_inicio} | **Extremo B (Fin):** Piquete {nombre_fin}")

st.markdown("### 📡 Ingreso de Datos de Relés")
col1, col2 = st.columns(2)
with col1:
    dist_inicio = st.number_input(f"Distancia desde Extremo A ({nombre_inicio}) en km:", min_value=0.0, max_value=longitud_total_km, value=0.0, step=0.1)
with col2:
    dist_fin = st.number_input(f"Distancia desde Extremo B ({nombre_fin}) en km:", min_value=0.0, max_value=longitud_total_km, value=0.0, step=0.1)

if st.button("🗺️ Procesar Falla y Escanear Entorno", type="primary"):
    with st.spinner("Triangulando falla y buscando infraestructura..."):
        
        # 1. CALCULAR PUNTOS
        prog1_m = dist_inicio * 1000
        prog2_m = linea_m.length - (dist_fin * 1000)
        
        # Invertir si se cruzan las distancias
        p_min = min(prog1_m, prog2_m)
        p_max = max(prog1_m, prog2_m)
        
        punto1_m = linea_m.interpolate(prog1_m)
        punto2_m = linea_m.interpolate(prog2_m)
        
        p1_lon, p1_lat = to_latlon(punto1_m.x, punto1_m.y)
        p2_lon, p2_lat = to_latlon(punto2_m.x, punto2_m.y)
        
        # 2. PUNTO MEDIO Y RADIO PARA EL ESCÁNER
        mid_prog = (p_min + p_max) / 2
        mid_punto_m = linea_m.interpolate(mid_prog)
        mid_lon, mid_lat = to_latlon(mid_punto_m.x, mid_punto_m.y)
        
        distancia_entre_puntos_m = abs(p_max - p_min)
        radio_busqueda = (distancia_entre_puntos_m / 2) + 600 # Mitad de la falla + 600m de margen
        
        # 3. ZONA DE INCERTIDUMBRE (Polígono)
        zona_m = LineString([punto1_m, punto2_m]).buffer(150) # Polígono de 150m de ancho
        zona_lonlat = []
        for x, y in zona_m.exterior.coords:
            lon, lat = to_latlon(x, y)
            zona_lonlat.append((lat, lon)) # Para Folium
            
        # 4. PIQUETES ANTERIORES
        # Piquete anterior desde el Inicio (menor a prog1)
        piq_ant_inicio = [p for p in piquetes_proyectados if p['prog'] <= prog1_m]
        piq_ant_inicio = piq_ant_inicio[-1] if piq_ant_inicio else None
        
        # Piquete anterior desde el Fin (mayor a prog2)
        piq_ant_fin = [p for p in piquetes_proyectados if p['prog'] >= prog2_m]
        piq_ant_fin = piq_ant_fin[0] if piq_ant_fin else None

        # --- RESULTADOS INTERFAZ ---
        st.success("✅ Triangulación completada.")
        
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("#### 🎯 Según Relé Extremo A")
            st.code(f"{p1_lat:.6f}, {p1_lon:.6f}")
            if piq_ant_inicio:
                dist_a = punto1_m.distance(piq_ant_inicio['pm'])
                st.write(f"🔻 Piquete anterior: **{piq_ant_inicio['nombre']}** (a {dist_a:.1f}m del punto)")
        with c2:
            st.markdown("#### 🎯 Según Relé Extremo B")
            st.code(f"{p2_lat:.6f}, {p2_lon:.6f}")
            if piq_ant_fin:
                dist_b = punto2_m.distance(piq_ant_fin['pm'])
                st.write(f"🔻 Piquete anterior: **{piq_ant_fin['nombre']}** (a {dist_b:.1f}m del punto)")
                
        st.warning(f"📐 **Ancho de la zona de incertidumbre:** {distancia_entre_puntos_m:.1f} metros.")

        # --- MAPA INTERACTIVO FOLIUM ---
        st.subheader("🗺️ Mapa Satelital de la Falla")
        m = folium.Map(location=[mid_lat, mid_lon], zoom_start=14)
        
        # Capa Satelital
        tile = folium.TileLayer(
            tiles = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
            attr = 'Esri',
            name = 'Esri Satellite',
            overlay = False,
            control = True
        ).add_to(m)
        
        # Marcadores y Polígono
        folium.Marker([p1_lat, p1_lon], popup="Punto Relé A", icon=folium.Icon(color="red", icon="info-sign")).add_to(m)
        folium.Marker([p2_lat, p2_lon], popup="Punto Relé B", icon=folium.Icon(color="orange", icon="info-sign")).add_to(m)
        folium.Polygon(locations=zona_lonlat, color="red", fill=True, fill_color="red", fill_opacity=0.3, popup="Zona Incertidumbre").add_to(m)
        
        st_folium(m, width=700, height=500)

        # --- BOTÓN DESCARGA KML ---
        coords_kml = " ".join([f"{lon},{lat},0" for lat, lon in zona_lonlat])
        kml_content = f"""<?xml version="1.0" encoding="UTF-8"?>
        <kml xmlns="http://www.opengis.net/kml/2.2">
          <Document>
            <name>Falla {linea_seleccionada}</name>
            <Placemark><name>Relé A ({nombre_inicio})</name><Point><coordinates>{p1_lon},{p1_lat},0</coordinates></Point></Placemark>
            <Placemark><name>Relé B ({nombre_fin})</name><Point><coordinates>{p2_lon},{p2_lat},0</coordinates></Point></Placemark>
            <Placemark>
              <name>Zona de Incertidumbre</name>
              <Style><PolyStyle><color>7d0000ff</color></PolyStyle></Style>
              <Polygon><outerBoundaryIs><LinearRing><coordinates>{coords_kml}</coordinates></LinearRing></outerBoundaryIs></Polygon>
            </Placemark>
          </Document>
        </kml>
        """
        st.download_button(label="📥 Descargar KML para Google Earth", data=kml_content, file_name=f"Falla_{linea_seleccionada}.kml", mime="application/vnd.google-earth.kml+xml")

        # --- ESCÁNER OVERPASS ---
        st.subheader(f"🏘️ Análisis de Infraestructura (Radio: {radio_busqueda:.0f}m)")
        overpass_url = "https://overpass-api.de/api/interpreter"
        overpass_query = f"""
        [out:json];
        (
          node["building"](around:{radio_busqueda},{mid_lat},{mid_lon});
          way["building"](around:{radio_busqueda},{mid_lat},{mid_lon});
          relation["building"](around:{radio_busqueda},{mid_lat},{mid_lon});
          node["amenity"](around:{radio_busqueda},{mid_lat},{mid_lon});
          way["amenity"](around:{radio_busqueda},{mid_lat},{mid_lon});
        );
        out center;
        """
        try:
            headers = {'User-Agent': 'MantenimientoLineasSGO/2.0'}
            response = requests.get(overpass_url, params={'data': overpass_query}, headers=headers, timeout=30)
            response.raise_for_status()
            data = response.json()
            elementos = data.get('elements', [])
            
            if elementos:
                st.warning(f"⚠️ Se detectaron {len(elementos)} estructuras dentro del radio de búsqueda.")
                for el in elementos[:5]:
                    tags = el.get('tags', {})
                    tipo = tags.get('amenity', tags.get('building', 'Construcción'))
                    nombre = tags.get('name', 'Sin nombre')
                    st.write(f"- **{tipo.upper()}**: {nombre}")
                if len(elementos) > 5:
                    st.write(f"*... y {len(elementos) - 5} estructuras más.*")
            else:
                st.info("🌳 Zona despoblada. No se detectaron edificios mapeados en el área de incertidumbre.")
        except Exception as e:
            st.error("No se pudo conectar al radar espacial de infraestructura.")
