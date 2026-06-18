import streamlit as st
import zipfile
import xml.etree.ElementTree as ET
from shapely.geometry import LineString, Point, Polygon
import pyproj
import requests
import os
import folium
from streamlit_folium import st_folium
from datetime import date, datetime
import weather_service

# --- CONFIGURACIÓN DE PÁGINA ---
st.set_page_config(page_title="Localizador de Fallas", page_icon="⚡", layout="centered")
st.title("⚡ Localizador de Fallas de Línea")
st.markdown("Cálculo de ubicación por uno o dos extremos con análisis de entorno.")

archivo_kmz = "TRANSNOASDE12918.kmz"

# Listado oficial de líneas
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

# --- INTERFAZ ---
linea_seleccionada = st.selectbox("Seleccionar Línea AT:", sorted(lista_lineas))

if not os.path.exists(archivo_kmz):
    st.error(f"Falta el archivo {archivo_kmz} en el repositorio.")
    st.stop()

linea_coords, piquetes = extraer_datos_linea(archivo_kmz, linea_seleccionada)

if not linea_coords:
    st.error("No se pudo extraer la traza de esta línea.")
    st.stop()

# Proyecciones y Geometría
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

st.info(f"📏 **Longitud:** {longitud_km:.2f} km  |  🗼 **KM 0:** {nom_ini}  |  **KM Final:** {nom_fin}")

st.markdown("### 📡 Distancia de Falla (Relés)")
st.caption("Carga al menos una distancia para procesar.")
col1, col2 = st.columns(2)
with col1:
    dist_a = st.number_input(f"Desde {nom_ini} (km):", min_value=0.0, max_value=longitud_km, value=0.0, step=0.1)
with col2:
    dist_b = st.number_input(f"Desde {nom_fin} (km):", min_value=0.0, max_value=longitud_km, value=0.0, step=0.1)

st.markdown("### 🕐 Fecha y Hora de la Falla")
col_d, col_h = st.columns(2)
with col_d:
    fecha_falla = st.date_input("Fecha de ocurrencia:", value=date.today())
with col_h:
    hora_falla = st.slider("Hora local (0–23 hs):", min_value=0, max_value=23, value=datetime.now().hour)

if st.button("🗺️ LOCALIZAR FALLA Y ESCANEAR", type="primary"):
    if dist_a == 0 and dist_b == 0:
        st.warning("Debes ingresar al menos una distancia.")
    else:
        st.session_state['procesar'] = True

if st.session_state.get('procesar', False):
    with st.spinner("Procesando..."):
        # Determinar lógica: Un extremo o Doble extremo
        prog_a = dist_a * 1000
        prog_b = linea_m.length - (dist_b * 1000)
        
        usar_solo_a = dist_a > 0 and dist_b == 0
        usar_solo_b = dist_b > 0 and dist_a == 0
        usar_doble = dist_a > 0 and dist_b > 0

        if usar_solo_a:
            p_final_m = linea_m.interpolate(prog_a)
            radio_scan = 600
            txt_reporte = f"Falla a {dist_a} km de {nom_ini}"
        elif usar_solo_b:
            p_final_m = linea_m.interpolate(prog_b)
            radio_scan = 600
            txt_reporte = f"Falla a {dist_b} km de {nom_fin}"
        else: # usar_doble
            p_min, p_max = min(prog_a, prog_b), max(prog_a, prog_b)
            p_final_m = linea_m.interpolate((p_min + p_max) / 2)
            dist_incert = abs(p_max - p_min)
            radio_scan = (dist_incert / 2) + 600
            txt_reporte = f"Zona de incertidumbre: {dist_incert:.1f} m"

        f_lon, f_lat = to_latlon(p_final_m.x, p_final_m.y)
        
        st.success(f"✅ {txt_reporte}")
        st.write(f"📍 **Ubicación estimada:** `{f_lat:.6f}, {f_lon:.6f}`")

        # Reporte de Piquetes con control de errores (Listas vacías)
        c1, c2 = st.columns(2)
        if usar_doble:
            with c1:
                piq_a_list = [p for p in piquetes_proy if p['prog'] <= prog_a]
                if piq_a_list:
                    st.write(f"🔻 Ant. de A: **{piq_a_list[-1]['nombre']}**")
                else:
                    st.write("🔻 Ant. de A: **Ninguno (falla antes del 1° piquete)**")
            with c2:
                piq_b_list = [p for p in piquetes_proy if p['prog'] >= prog_b]
                if piq_b_list:
                    st.write(f"🔻 Ant. de B: **{piq_b_list[0]['nombre']}**")
                else:
                    st.write("🔻 Ant. de B: **Ninguno (falla después del último piquete)**")
        else:
            prog_ref = prog_a if usar_solo_a else prog_b
            with c1:
                p_ant_list = [p for p in piquetes_proy if p['prog'] <= prog_ref]
                if p_ant_list:
                    st.write(f"🔻 Piquete Anterior: **{p_ant_list[-1]['nombre']}**")
                else:
                    st.write("🔻 Piquete Anterior: **Ninguno**")
            with c2:
                p_post_list = [p for p in piquetes_proy if p['prog'] >= prog_ref]
                if p_post_list:
                    st.write(f"🔺 Piquete Posterior: **{p_post_list[0]['nombre']}**")
                else:
                    st.write("🔺 Piquete Posterior: **Ninguno**")

        # MAPA
        m = folium.Map(location=[f_lat, f_lon], zoom_start=15)
        folium.TileLayer(tiles='https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', attr='Esri', name='Sat').add_to(m)
        
        if usar_doble:
            p1_m, p2_m = linea_m.interpolate(prog_a), linea_m.interpolate(prog_b)
            z_coords = []
            poly = LineString([p1_m, p2_m]).buffer(100)
            for x, y in poly.exterior.coords:
                ln, lt = to_latlon(x, y)
                z_coords.append((lt, ln))
            folium.Polygon(z_coords, color="red", fill=True, opacity=0.4).add_to(m)
        
        folium.Marker([f_lat, f_lon], tooltip="Falla").add_to(m)
        st_folium(m, width=700, height=450, returned_objects=[])

        # KML y RADAR
        kml_str = f"""<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Falla</name><Placemark><name>Falla Estimada</name><Point><coordinates>{f_lon},{f_lat},0</coordinates></Point></Placemark></Document></kml>"""
        st.download_button("📥 Descargar KML", kml_str, file_name="falla.kml")

        st.subheader("🏘️ Radar de Infraestructura")
        query = f'[out:json];(node["building"](around:{radio_scan},{f_lat},{f_lon});way["building"](around:{radio_scan},{f_lat},{f_lon});node["amenity"](around:{radio_scan},{f_lat},{f_lon});way["amenity"](around:{radio_scan},{f_lat},{f_lon}););out center;'
        
        try:
            headers = {'User-Agent': 'AppMantenimientoSGO/5.0'}
            r = requests.get("https://overpass-api.de/api/interpreter", params={'data': query}, headers=headers, timeout=25)
            r.raise_for_status()
            
            items = r.json().get('elements', [])
            if items:
                st.warning(f"⚠️ Se detectaron {len(items)} estructuras en un radio de {radio_scan:.0f}m.")
                for it in items[:5]:
                    t = it.get('tags', {})
                    tipo = t.get('building', t.get('amenity', 'Construcción'))
                    nombre = t.get('name', 'S/N')
                    st.write(f"- **{tipo.upper()}**: {nombre}")
                if len(items) > 5:
                    st.write(f"*... y {len(items) - 5} estructuras más en la zona.*")
            else:
                st.info(f"🌳 Zona despoblada (Radio {radio_scan:.0f}m). No se detectaron edificios mapeados en el área.")
                
        except requests.exceptions.HTTPError as err:
            st.error(f"⛔ Servidor saturado o bloqueado temporalmente (Error: {err.response.status_code}). Intenta de nuevo en unos minutos.")
        except Exception as e:
            st.error(f"🔌 Error de red local con el radar: {e}")

        # METEOROLOGÍA
        st.subheader("🌤️ Condiciones Meteorológicas")
        clima = weather_service.get_weather_at(f_lat, f_lon, fecha_falla, hora_falla)
        if clima:
            wc1, wc2, wc3 = st.columns(3)
            with wc1:
                st.metric("🌡️ Temperatura", f"{clima['temperatura']:.1f} °C")
                st.metric("💧 Humedad relativa", f"{clima['humedad']:.0f} %")
            with wc2:
                st.metric("🌧️ Precipitación", f"{clima['precipitacion']:.1f} mm")
                st.metric("💨 Viento", f"{clima['viento_kmh']:.1f} km/h")
            with wc3:
                st.metric("🧭 Dir. viento", f"{clima['viento_dir']:.0f}°")
                st.info(f"**{clima['descripcion']}**")
            st.caption(f"Fuente: {clima['fuente']} · {clima['hora_local']} hora local")
        else:
            st.warning("No se pudieron obtener datos meteorológicos para esta fecha y ubicación.")
