import streamlit as st
import zipfile
import xml.etree.ElementTree as ET
from shapely.geometry import LineString, Point, Polygon
import pyproj
import requests
import os
import folium
from streamlit_folium import st_folium

# --- CONFIGURACIÓN DE PÁGINA ---
st.set_page_config(page_title="Localizador de Fallas Avanzado", page_icon="⚡", layout="centered")
st.title("⚡ Localizador de Fallas Doble Extremo")
st.markdown("Cálculo de zona de incertidumbre con datos de ambos relés, mapa interactivo y radar de infraestructura civil.")

archivo_kmz = "TRANSNOASDE12918.kmz"

# Listado oficial de líneas (según imagen corregida)
lista_lineas = [
    'AÑA-BAN', 'RHO-TNO', 'SCO-QUI', 'LBA-SGE', 'SCO-AÑA', 
    'SCE-SCO', 'SGO-RHO', 'BRA-LBE', 'LBA-RHO', 'QUI-CGA', 
    'CGA-MQU', 'LBA-LBE', 'SGS-SGO500', 'SSR-LOR', 'SCE-SGE', 
    'SGO-SGO500', 'SCE-SGS', 'SGO-FAN'
]

# --- FUNCIONES DE APOYO ---
@st.cache_data
def extraer_datos_linea(kmz_path, nombre_linea):
    try:
        with zipfile.ZipFile(kmz_path, 'r') as kmz:
            kml_filename = [n for n in kmz.namelist() if n.endswith('.kml')][0]
            with kmz.open(kml_filename, 'r') as kml_file:
                tree = ET.parse(kml_file)
    except:
        return None, None
            
    root = tree.getroot()
    carpeta_linea = None
    
    for folder in root.findall('.//{*}Folder'):
        name_node = folder.find('{*}name')
        if name_node is not None and nombre_linea.upper() == name_node.text.upper().strip():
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
                nombre = p_name.text if p_name is not None else "S/N"
                punto_node = placemark.find('.//{*}Point/{*}coordinates')
                if punto_node is not None:
                    lon, lat = map(float, punto_node.text.strip().split(',')[:2])
                    piquetes.append({'nombre': nombre, 'lon': lon, 'lat': lat})
            break
            
    return linea_coords, piquetes

# --- INTERFAZ DE USUARIO ---
linea_seleccionada = st.selectbox("Seleccionar Línea AT:", sorted(lista_lineas))

if not os.path.exists(archivo_kmz):
    st.error(f"Falta el archivo {archivo_kmz} en el repositorio.")
    st.stop()

linea_coords, piquetes = extraer_datos_linea(archivo_kmz, linea_seleccionada)

if not linea_coords:
    st.error("No se pudo extraer la traza de esta línea.")
    st.stop()

# Cálculos Geométricos Base
crs_wgs84 = pyproj.CRS('EPSG:4326')
crs_metros = pyproj.CRS(proj='aeqd', lat_0=linea_coords[0][1], lon_0=linea_coords[0][0])
to_meters = pyproj.Transformer.from_crs(crs_wgs84, crs_metros, always_xy=True).transform
to_latlon = pyproj.Transformer.from_crs(crs_metros, crs_wgs84, always_xy=True).transform
linea_m = LineString([to_meters(lon, lat) for lon, lat in linea_coords])
longitud_km = linea_m.length / 1000

piquetes_proy = []
for p in piquetes:
    pm = Point(to_meters(p['lon'], p['lat']))
    prog = linea_m.project(pm)
    piquetes_proy.append({'nombre': p['nombre'], 'prog': prog, 'pm': pm, 'lat': p['lat'], 'lon': p['lon']})
piquetes_proy.sort(key=lambda x: x['prog'])

nom_ini = piquetes_proy[0]['nombre'] if piquetes_proy else "A"
nom_fin = piquetes_proy[-1]['nombre'] if piquetes_proy else "B"

st.info(f"📏 **Longitud:** {longitud_km:.2f} km  |  🗼 **Inicio:** {nom_ini}  |  **Fin:** {nom_fin}")

col1, col2 = st.columns(2)
with col1:
    dist_a = st.number_input(f"Dist. desde {nom_ini} (km):", min_value=0.0, max_value=longitud_km, step=0.1)
with col2:
    dist_b = st.number_input(f"Dist. desde {nom_fin} (km):", min_value=0.0, max_value=longitud_km, step=0.1)

# Gestión de Estado para evitar que los datos desaparezcan
if st.button("🗺️ Procesar Falla y Escanear Entorno", type="primary"):
    st.session_state['procesar'] = True

if st.session_state.get('procesar', False):
    with st.spinner("Procesando datos..."):
        prog1 = dist_a * 1000
        prog2 = linea_m.length - (dist_b * 1000)
        p_min, p_max = min(prog1, prog2), max(prog1, prog2)
        
        punto1_m, punto2_m = linea_m.interpolate(prog1), linea_m.interpolate(prog2)
        p1_lon, p1_lat = to_latlon(punto1_m.x, punto1_m.y)
        p2_lon, p2_lat = to_latlon(punto2_m.x, punto2_m.y)
        
        mid_m = linea_m.interpolate((p_min + p_max) / 2)
        m_lon, m_lat = to_latlon(mid_m.x, mid_m.y)
        dist_incert = abs(p_max - p_min)
        
        # Piquetes anteriores
        pa_ini = [p for p in piquetes_proy if p['prog'] <= prog1]
        pa_ini = pa_ini[-1] if pa_ini else None
        pa_fin = [p for p in piquetes_proy if p['prog'] >= prog2]
        pa_fin = pa_fin[0] if pa_fin else None

        st.success(f"Zona acotada: {dist_incert:.1f} metros.")
        
        c1, c2 = st.columns(2)
        with c1:
            st.write(f"**Punto A:** `{p1_lat:.6f}, {p1_lon:.6f}`")
            if pa_ini: st.write(f"🔻 Ant: **{pa_ini['nombre']}**")
        with c2:
            st.write(f"**Punto B:** `{p2_lat:.6f}, {p2_lon:.6f}`")
            if pa_fin: st.write(f"🔻 Ant: **{pa_fin['nombre']}**")

        # MAPA SATELITAL
        m = folium.Map(location=[m_lat, m_lon], zoom_start=15)
        folium.TileLayer(tiles='https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', attr='Esri', name='Sat').add_to(m)
        
        zona_coords = []
        zona_poly = LineString([punto1_m, punto2_m]).buffer(100)
        for x, y in zona_poly.exterior.coords:
            ln, lt = to_latlon(x, y)
            zona_coords.append((lt, ln))
            
        folium.Polygon(zona_coords, color="red", fill=True, opacity=0.4).add_to(m)
        folium.Marker([p1_lat, p1_lon], tooltip="Extremo A").add_to(m)
        folium.Marker([p2_lat, p2_lon], tooltip="Extremo B").add_to(m)
        
        # EL FIX: returned_objects=[] evita el rerun infinito
        st_folium(m, width=700, height=450, returned_objects=[])

        # DESCARGA KML
        kml_str = f"""<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Falla</name><Placemark><name>Punto A</name><Point><coordinates>{p1_lon},{p1_lat},0</coordinates></Point></Placemark><Placemark><name>Punto B</name><Point><coordinates>{p2_lon},{p2_lat},0</coordinates></Point></Placemark></Document></kml>"""
        st.download_button("📥 Descargar KML", kml_str, file_name="falla.kml")

       # ESCÁNER OVERPASS
        st.subheader("🏘️ Radar de Infraestructura")
        radio = (dist_incert / 2) + 600
        query = f'[out:json];(node["building"](around:{radio},{m_lat},{m_lon});way["building"](around:{radio},{m_lat},{m_lon});node["amenity"](around:{radio},{m_lat},{m_lon});way["amenity"](around:{radio},{m_lat},{m_lon}););out center;'
        
        try:
            # FIX: Cabeceras obligatorias para evitar el bloqueo del servidor
            headers = {'User-Agent': 'AppMantenimientoSGO/3.0'}
            r = requests.get("https://overpass-api.de/api/interpreter", params={'data': query}, headers=headers, timeout=25)
            r.raise_for_status() # Fuerza a mostrar el error exacto si lo rechaza
            
            items = r.json().get('elements', [])
            if items:
                st.warning(f"⚠️ Se detectaron {len(items)} estructuras dentro del radio de búsqueda.")
                for it in items[:5]:
                    t = it.get('tags', {})
                    tipo = t.get('building', t.get('amenity', 'Construcción'))
                    nombre = t.get('name', 'S/N')
                    st.write(f"- **{tipo.upper()}**: {nombre}")
            else:
                st.info("🌳 Zona despoblada. No se detectaron edificios mapeados en el área.")
                
        except requests.exceptions.HTTPError as err:
            st.error(f"⛔ Servidor saturado o bloqueado temporalmente (Error: {err.response.status_code}). El radar está descansando, intenta en un minuto.")
        except Exception as e:
            st.error(f"🔌 Error de red local con el radar: {e}")
