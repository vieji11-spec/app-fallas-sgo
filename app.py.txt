import streamlit as st
import zipfile
import xml.etree.ElementTree as ET
from shapely.geometry import LineString, Point
import pyproj
import requests
import os

# Configuración de la página
st.set_page_config(page_title="Localizador de Fallas AT", page_icon="⚡", layout="centered")

st.title("⚡ Localizador de Fallas - Líneas AT")
st.markdown("Herramienta de cálculo topológico y análisis de entorno.")

# Listado de líneas
lista_lineas = [
    'AÑA-BAN', 'RHO-TNO', 'SCO-QUI', 'LBA-SGE', 'SCO-AÑA', 
    'SCE-SCO', 'SGO-RHO', 'BRA-LBE', 'LBA-RHO', 'QUI-CGA', 
    'CGA-MQU', 'LBA-LBE', 'SGS-SGO500', 'SSR-LOR', 'SCE-SGE', 
    'SGO-SGO500', 'SCE-SGS', 'SGO-FAN'
]

# Interfaz de usuario
linea_seleccionada = st.selectbox("Seleccionar Línea:", sorted(lista_lineas))
distancia_km = st.number_input("Distancia de Falla (km):", min_value=0.0, value=0.0, step=0.1)
archivo_kmz = "TRANSNOASDE12918.kmz"

if st.button("📍 Localizar Falla y Escanear Entorno", type="primary"):
    
    if not os.path.exists(archivo_kmz):
        st.error(f"No se encuentra el archivo base '{archivo_kmz}' en el sistema.")
    else:
        with st.spinner("Calculando geometría y escaneando radar espacial..."):
            
            # 1. LEER KMZ
            with zipfile.ZipFile(archivo_kmz, 'r') as kmz:
                kml_filename = [n for n in kmz.namelist() if n.endswith('.kml')][0]
                with kmz.open(kml_filename, 'r') as kml_file:
                    tree = ET.parse(kml_file)
            
            root = tree.getroot()
            carpeta_linea = None
            
            for folder in root.findall('.//{*}Folder'):
                name_node = folder.find('{*}name')
                if name_node is not None and linea_seleccionada.upper() in name_node.text.upper():
                    carpeta_linea = folder
                    break
                    
            if carpeta_linea is None:
                st.error(f"Línea '{linea_seleccionada}' no encontrada en el KMZ.")
                st.stop()

            # 2. EXTRAER TRAZA Y PIQUETES
            linea_coords = []
            for placemark in carpeta_linea.findall('.//{*}Placemark'):
                linea_node = placemark.find('.//{*}LineString/{*}coordinates')
                if linea_node is not None and not linea_coords:
                    coords = linea_node.text.strip().split()
                    linea_coords = [tuple(map(float, c.split(',')[:2])) for c in coords]
                    break

            piquetes = []
            carpeta_piquetes = None
            for folder in carpeta_linea.findall('.//{*}Folder'):
                name_node = folder.find('{*}name')
                if name_node is not None and "PIQUETES" in name_node.text.upper():
                    carpeta_piquetes = folder
                    break
                    
            if carpeta_piquetes is not None:
                for placemark in carpeta_piquetes.findall('.//{*}Placemark'):
                    name_node = placemark.find('{*}name')
                    nombre = name_node.text if name_node is not None else "Desconocido"
                    punto_node = placemark.find('.//{*}Point/{*}coordinates')
                    if punto_node is not None:
                        lon, lat = map(float, punto_node.text.strip().split(',')[:2])
                        piquetes.append({'nombre': nombre, 'lon': lon, 'lat': lat})

            if not linea_coords:
                st.error("La carpeta de la línea no tiene una traza dibujada.")
                st.stop()

            # 3. CÁLCULO TOPOLÓGICO
            crs_wgs84 = pyproj.CRS('EPSG:4326')
            crs_metros = pyproj.CRS(proj='aeqd', lat_0=linea_coords[0][1], lon_0=linea_coords[0][0])
            to_meters = pyproj.Transformer.from_crs(crs_wgs84, crs_metros, always_xy=True).transform
            to_latlon = pyproj.Transformer.from_crs(crs_metros, crs_wgs84, always_xy=True).transform
            
            linea_m = LineString([to_meters(lon, lat) for lon, lat in linea_coords])
            distancia_falla_m = distancia_km * 1000
            
            if distancia_falla_m > linea_m.length:
                st.error(f"La distancia ingresada supera la longitud total de la línea ({linea_m.length/1000:.2f} km).")
                st.stop()
                
            punto_falla_m = linea_m.interpolate(distancia_falla_m)
            falla_lon, falla_lat = to_latlon(punto_falla_m.x, punto_falla_m.y)
            
            piquete_anterior = None
            piquete_posterior = None
            max_prog_ant = -1
            min_prog_post = float('inf')

            for p in piquetes:
                p_m = Point(to_meters(p['lon'], p['lat']))
                progresion = linea_m.project(p_m)
                distancia_real = p_m.distance(punto_falla_m)
                
                if progresion <= distancia_falla_m:
                    if progresion > max_prog_ant:
                        max_prog_ant = progresion
                        piquete_anterior = (p['nombre'], distancia_real)
                else:
                    if progresion < min_prog_post:
                        min_prog_post = progresion
                        piquete_posterior = (p['nombre'], distancia_real)

            # 4. MOSTRAR RESULTADOS
            st.success("✅ Cálculo finalizado con éxito.")
            st.subheader("📍 Ubicación Exacta")
            st.code(f"{falla_lat:.6f}, {falla_lon:.6f}")
            
            # Enlace a Google Earth
            url_earth = f"https://earth.google.com/web/@{falla_lat:.6f},{falla_lon:.6f},500a,0d,0y,0h"
            st.markdown(f"[🌍 **ABRIR EN GOOGLE EARTH**]({url_earth})")

            col1, col2 = st.columns(2)
            with col1:
                if piquete_anterior:
                    st.metric(label="🔻 Piquete Anterior", value=piquete_anterior[0], delta=f"{piquete_anterior[1]:.1f} m", delta_color="off")
            with col2:
                if piquete_posterior:
                    st.metric(label="🔺 Piquete Posterior", value=piquete_posterior[0], delta=f"{piquete_posterior[1]:.1f} m", delta_color="off")

            # 5. ESCÁNER OVERPASS
            st.subheader("🏘️ Análisis de Infraestructura (600m)")
            overpass_url = "https://overpass-api.de/api/interpreter"
            overpass_query = f"""
            [out:json];
            (
              node["building"](around:600,{falla_lat},{falla_lon});
              way["building"](around:600,{falla_lat},{falla_lon});
              relation["building"](around:600,{falla_lat},{falla_lon});
              node["amenity"](around:600,{falla_lat},{falla_lon});
              way["amenity"](around:600,{falla_lat},{falla_lon});
            );
            out center;
            """
            try:
                headers = {'User-Agent': 'MantenimientoLineasSGO/1.0'}
                response = requests.get(overpass_url, params={'data': overpass_query}, headers=headers, timeout=30)
                response.raise_for_status()
                data = response.json()
                elementos = data.get('elements', [])
                
                if elementos:
                    st.warning(f"⚠️ ¡ATENCIÓN! Se detectaron {len(elementos)} estructuras civiles cercanas.")
                    for el in elementos[:5]:
                        tags = el.get('tags', {})
                        tipo = tags.get('amenity', tags.get('building', 'Construcción'))
                        nombre = tags.get('name', 'Sin nombre')
                        st.write(f"- **{tipo.upper()}**: {nombre}")
                    if len(elementos) > 5:
                        st.write(f"*... y {len(elementos) - 5} estructuras más.*")
                else:
                    st.info("🌳 Zona despoblada. No se detectaron edificios ni escuelas mapeadas en 600m.")
            except Exception as e:
                st.error("No se pudo conectar al radar espacial. Intenta abrir Google Earth manualmente.")