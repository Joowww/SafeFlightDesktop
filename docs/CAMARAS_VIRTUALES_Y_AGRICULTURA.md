# Cámaras virtuales y agricultura de precisión

## Separación de fotografías y replay SITL — 30/11/2026

El [replay visual](REPLAY_OBSERVATION_VIEW.md) muestra posiciones reales de una
grabación ArduPilot SITL de dos drones y un rover. Las dos fotografías virtuales
actuales siguen usando poses y AGL SYNTHETIC 60/80 m; no son capturas de ese vuelo.
AMSL, HOME y AGL se muestran separados y AGL permanece N/D. Para enlazar el proveedor
existente faltan AGL con procedencia verificable, montaje, sincronización de pose
por campo y continuidad de reloj/conexión. Después se podrán asociar recibos de
foto, misión, plan y muestras, y evaluar cobertura/solape sin inventar alturas.


## Incremento implementado en rama separada

`feature/virtual-nadir-camera` incorpora el proveedor CLI externo, capturas independientes para SYSID 1/2, sidecars y galerías offline/IGN/replay. [Guía y contrato actuales](VIRTUAL_NADIR_CAMERA.md) · [evidencias](evaluation/virtual-camera-20261129/REPORT.md). El panel Flet de importación y metadatos ya está implementado y probado, junto con [la misión externa de solo lectura](SUPERVISOR_MISSION_CONSUMER.md). La main publicada permanece sin actualizar hasta revisión. Las secciones siguientes conservan la inspección y el diseño previos como referencia; no todos sus campos propuestos forman parte del incremento mínimo.

## Inspección reproducible previa, separada de la consolidación

Repositorio inspeccionado en modo de lectura: [jlopezr/nadir-cam](https://github.com/jlopezr/nadir-cam), commit `f814059d8dabe4ffa02aedc064b3b6b50d924754`, 29/11/2026. No se modifica ni se incorpora su código a SafeFlight. No se instala un servicio de cámara ni se declara una prueba de streaming.

Hay dos entradas reales. [nadir_cam.py](https://github.com/jlopezr/nadir-cam/blob/f814059d8dabe4ffa02aedc064b3b6b50d924754/nadir_cam.py) recibe WMS/capa, lat/lon, altitud AGL, roll/pitch/yaw, HFOV, resolución y salida. Convierte a EPSG:3857, proyecta las esquinas sobre un plano z=0, obtiene ortofoto y rectifica con homografía. Escribe una imagen y muestra esquinas/BBOX; no produce por sí solo un GeoTIFF georreferenciado, EXIF de misión ni un stream. El README menciona `nadir_cam_rpy.py`, nombre que no existe en este commit; utilizar el archivo real.

[terrain_cam.py](https://github.com/jlopezr/nadir-cam/blob/f814059d8dabe4ffa02aedc064b3b6b50d924754/terrain_cam.py) añade WCS/DEM, reproyección con rasterio e intersección rayo-terreno por píxel. Construye altura de cámara con elevación central más AGL, procesa por bloques y escribe imagen. Admite WCS 2.0.1 y coberturas con prefijos Elevacion4258_ y Elevacion25830_. Tiene muestreo bilineal, tratamiento de nodata y parámetros de marcha/bisección. No incluye puente MAVLink ni registro de vehículos.

Dependencias declaradas, sin versiones fijadas: requests, Pillow, NumPy, OpenCV, pyproj y rasterio. La variante plana no importa rasterio; la de terreno sí depende de GDAL/rasterio. No se añaden estas dependencias a la aplicación consolidada.

## Licencia y datos

En el árbol inspeccionado no hay LICENSE/COPYING ni concesión de licencia de código identificada. No se presupone permiso de redistribución o modificación por ser un repositorio público. Antes de empaquetar un adaptador que redistribuya código, aclarar la licencia con su titular; esta fase solo documenta una interfaz externa y referencias.

Los ejemplos usan ortofoto PNOA máxima actualidad del IGN, WMS `https://www.ign.es/wms-inspire/pnoa-ma`, capa `OI.OrthoimageCoverage`; la variante terreno ejemplifica WCS `https://servicios.idee.es/wcs-inspire/mdt`, cobertura `Elevacion4258_25`. Son configuraciones del código, no una garantía de disponibilidad o rendimiento actual. Consultar capacidades, fecha, resolución, límites y cobertura efectiva antes de cada campaña. No se descargó una parcela ni se midió el servicio en esta consolidación.

La [política de datos IGN](https://www.ign.es/web/ign/portal/politica-datos) describe condiciones compatibles con CC BY 4.0 y atribución del origen. Conservar el identificador/fecha del producto y la atribución correspondiente en cada derivado. La licencia de los datos no sustituye la licencia del código ni autoriza omitir condiciones específicas del servicio.

## Coordenadas, orientación y precisión

El contrato de los scripts usa lat/lon geográficos y AGL en metros; las coordenadas horizontales de cálculo son Web Mercator. Orientación declarada: cámara inicialmente nadir, parte superior norte, derecha este, yaw 0 norte y positivo horario; la rotación combina cámara→cuerpo, cuerpo→NED y NED→ENU. Los ángulos son de la cámara, no necesariamente los del vehículo. `TODO.md` del origen registra sospechas de giro de yaw y acoplamiento roll/yaw; no se presentan como resueltas ni se afirma calibración geométrica.

La documentación [PROJ de Web Mercator](https://proj.org/en/stable/operations/projections/webmerc.html) da una proyección con escala variable. Inferencia del análisis: usar desplazamientos físicos en metros junto a XY Mercator y AGL sin una transformación local coherente puede distorsionar la huella. Cerca de 40,4° el factor es aproximadamente 1/cos(lat)≈1,31. Hay que verificarlo con controles conocidos; no corregir silenciosamente la altitud de entrada para compensarlo. Es preferible un marco ENU/CRS métrico local y transformación explícita a WMS para una implementación agrícola validada.

No se modela una lente real, oclusión de edificios, vegetación 3D o radiometría de cultivo. Una ortofoto histórica no permite inferir salud actual del cultivo, NDVI ni precisión multiespectral. La variante plana no representa relieve; la variante DEM sigue necesitando verificación de datum vertical, resolución y convergencia de intersección. No hay medidas propias de error, FPS, latencia o uso de memoria: permanecen pendientes.

## Diseño previo del adaptador mínimo — referencia histórica

Un worker externo de solo lectura, con entorno separado y commit del motor fijado, procesa solicitudes de captura finitas. No abre un segundo enlace que compita con el control MAVLink ni envía comandos de vuelo. No se añaden endpoints a SafeFlight por esta propuesta.

Interfaz propuesta:

```text
capture(request: CaptureRequest) -> CaptureResult
```

`CaptureRequest`, versión propuesta `safeflight.virtual-capture-request/1`:

| Campo | Criterio |
|---|---|
| capture_id / camera_id / vehicle_id | Identificadores inmutables; asociación explícita, nunca inferida del selector activo |
| connection_id / sysid / compid | Vincular la muestra a la conexión cuya pose se está usando |
| mission_id / run_id / plan_sha256 | Opcionales si no hay misión; cuando existen, conservar versión y bytes exactos |
| pose_timestamp_utc / request_timestamp_utc | Separar instante observado y petición; comprobar antigüedad/coherencia |
| source_kind | REAL, REPLAY o SYNTHETIC; no cambiar el origen al generar la imagen |
| latitude_deg / longitude_deg | WGS84; coordenadas válidas, con procedencia de la muestra |
| altitude_agl_m / agl_source / vertical_datum | AGL positiva verificada; desconocido provoca rechazo |
| camera_roll_deg / camera_pitch_deg / camera_yaw_deg | Pose de cámara tras aplicar montaje/gimbal y conversión de unidades |
| hfov_deg / width_px / height_px | Configuración calibrada o marcada experimental, con límites de resolución |
| ortho_provider / layer / epoch / terrain_provider | Fuente, atribución y configuración de datos, sin credenciales en el archivo |
| backend_revision / deadline_s | Versión fijada y presupuesto acotado |
```

El worker devuelve `CaptureResult` propuesto: capture_id y correlaciones originales, estado OK/REJECTED/TIMEOUT, ruta inmutable, SHA-256, tamaño, formato, tiempos de solicitud/descarga/render, pose usada, huella geográfica si se calculó y verificó, atribución, datum y advertencias. PNG/JPEG más sidecar JSON es la primera salida propuesta; georreferenciación formal/GeoTIFF o EXIF es una etapa posterior verificable, no una propiedad implícita de guardar PNG.

El backend inicial puede invocar el script fijado en un subprocess con argumentos estructurados y timeout, sin shell. Debe validar rutas, impedir sobrescritura y conservar stderr/errores sin secretos. Como el motor no entrega hoy un resultado JSON completo, cualquier lectura de stdout sería un adaptador experimental que necesita tests; no se presenta como API pública estable del origen.

## Obtener una pose sin inventar medidas

El módulo receptor existente debe publicar snapshots de solo lectura con identidad y reloj. `GLOBAL_POSITION_INT` aporta lat/lon en 1e7, altitud MSL y relativa HOME en mm; `ATTITUDE` usa radianes. Convertir expresamente a grados/metrificación. La relativa HOME no es AGL salvo terreno/home coincidentes verificados. Se necesita terreno, sensor apropiado o pose sintética explícita; si falta, rechazar captura geométrica.

Los ángulos de actitud NED del dron no equivalen a la pose de una cámara nadir montada ni a la convención de AR actual. Definir rotación cuerpo→montaje→gimbal→cámara, verificar ejes y sincronizar posición/actitud. Si una muestra está antigua o procede de otra reconexión/versión, no completar campos con ceros ni reutilizar la última pose de otro dron.

Un registro `camera_id→vehicle_id→connection_id` mantiene una cámara por dron. La primera prueba debe ser fotografía individual bajo demanda; después dos workers/colas independientes con concurrencia y rate limit acotados. No se propone aún cuatro cámaras o streaming. Mostrar cada captura con origen, pose/edad y estado «imagen virtual», separado del vídeo en directo.

## Cobertura agrícola propuesta

En terreno plano nadir ideal: ancho≈2·AGL·tan(HFOV/2), alto≈ancho·height/width. Es una comprobación analítica inicial, no una medida del script. Para 120 m, 70° y 1280×720: aproximadamente 168×94,5 m antes de relieve, inclinación y distorsiones. GSD ideal≈ancho/width; no equivale a la resolución efectiva de la ortofoto WMS.

Para medir cobertura: transformar huellas y parcela al mismo CRS métrico local; intersectar cada huella con la parcela; unirlas sin doble conteo; informar área cubierta, huecos, solape entre capturas y entre drones. En oblicuo/relieve usar el polígono real calculado y máscara válida, no la fórmula nadir. El espaciamiento longitudinal/transversal puede estimarse desde huella y solape deseado, pero no convertirse en órdenes de vuelo sin el planificador/validador del TFG.

## Pruebas pendientes y criterios de aceptación

1. Aclarar licencia del código y verificar capacidades/atribución del proveedor de datos.
2. Congelar dependencias en entorno separado; ejecutar con imagen/DEM locales sintéticos para separar geometría de latencia de red.
3. Cuadrícula con norte/este y yaw 0/90/180/270; roll y pitch por separado y combinados; casos reportados en TODO.
4. Huella teórica, escala Mercator, latitudes distintas, datum vertical, altitud HOME≠terreno y límites de FOV/horizonte.
5. DEM plano/inclinado, nodata, salida fuera de cobertura y convergencia del marching; contrastar con intersecciones analíticas.
6. WMS/WCS timeout, error XML en vez de imagen, tamaño límite, caché y atribución por fecha/capa.
7. Dos identidades con poses distintas: cero intercambio de cámaras/resultados y aislamiento de reconexiones.
8. Medir p50/p95 y memoria por resolución, red frente a render y errores; todavía no hay un presupuesto de latencia demostrado.
9. Sidecar/hashes/correlación, captura obsoleta, repetición idempotente y visualización claramente virtual.
10. Cobertura/solape contrastados con polígonos de referencia antes de afirmar utilidad agrícola o precisión métrica.

La inspección anterior no ejecutó una PoC de imágenes. El incremento posterior enlazado al principio sí genera fotografías virtuales con el motor original, sin streaming ni cámara física, en una rama separada de la main Windows publicada.
