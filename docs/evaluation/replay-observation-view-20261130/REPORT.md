# Replay real de tres vehículos y cierre de CI macOS

Fecha: 30/11/2026. Runtime del consumidor `0b03330`; productor TFG real de
`observation_replay play`, grabación sellada `EXE-240672bc97e8`. No hay vuelo nuevo,
hardware, cambios del TFG ni simuladores iniciados. [Procedimiento de dos terminales](../../REPLAY_OBSERVATION_VIEW.md).

## Incidencia geométrica

Los cuatro casos originales fallaron en ambos Mac:

- `test_two_original_photos_have_independent_identity_and_integrity`.
- `test_declared_timeout_has_no_fallback_image`.
- `test_import_callback_does_not_select_connect_authorize_or_send`.
- `test_configuration_change_invalidates_only_the_mismatched_photo`.

Los dos primeros alcanzaban el rechazo del sidecar; los de Flet recibían el álbum
rechazado y mantenían imágenes vacías. El origen era comparar exactamente el
diccionario de floats recalculado con el serializado. Los [informes nativos](geometry-platforms.json)
mantienen hashes de recibos y diferencias por campo:

| Plataforma | Diferencia del mismo recibo |
| --- | --- |
| Windows x64 | Igualdad numérica exacta |
| Linux x64 | Igualdad numérica exacta |
| macOS ARM64 | drone_02, esquina 3, latitud: 4 ULP |
| macOS Intel | El mismo campo y diferencia: 4 ULP |

Referencia `41.61697268432211°`; ambos Mac `41.61697268432208°`: diferencia
`2.842170943040401e-14°`, equivalente a `3.1638902212669554e-9 m` en la comprobación
esférica local. La expresión afectada es la inversa Mercator con `math.exp/atan`;
el resto de geometría coincide. No intervienen Pillow, numpy o PROJ en ese cálculo,
ni cambia la representación/pose de entrada. Es redondeo de la biblioteca matemática
de plataforma, no otro modelo de transformación ni una desviación física medida.

El comparador de producción del incremento anterior admite 32 ULP o 1e-12 absoluto
para números finitos, manteniendo estructura, etiquetas, tipos y hashes. El suelo
angular de 1e-12 grados es aproximadamente 0,111 μm; los campos Mercator del fixture
tienen una cota de decenas de nm. La regresión física independiente exige menos de
1 μm; un desplazamiento de 1 μm se rechaza. No se cambió la tolerancia 0,002 del
renderer, ninguna política operativa ni los bytes históricos. Esta equivalencia de
software no acredita precisión fotogramétrica.

[CI nativa de la corrección](https://github.com/Joowww/SafeFlightDesktop/actions/runs/46387678497):
cuatro plataformas correctas, incluidos ambos Mac reales. [CI del consumidor completo](https://github.com/Joowww/SafeFlightDesktop/actions/runs/46394999583):
cuatro plataformas correctas, sin omitir los casos geométricos.

## Ejecución entre WSL y Windows

[Comandos exactos](commands.json): `play --speed 0.5 --interval 1 --with-mission`,
desde el principio de la grabación hasta su final y cola de caducidad. El productor
se ejecutó en su entorno WSL y SafeFlight en Flet Windows nativo. Los lectores de
current.json y observation.json usan instancias independientes del adaptador.

[Informe del productor](producer-report.json): FINISHED, 36 comprobaciones de
grabaciones, 271 publicaciones originales. Se conservaron fuera de Git los bytes
de cada publicación y el índice; no se reconstruyeron mediciones ausentes.
[Informe GUI](native-gui-report.json) y [contraste de datos](cross-check.json): las
coordenadas a siete decimales, estados y cinco instantes originales mostrados
corresponden a publicaciones archivadas del productor. La lectura UI es asíncrona;
no se presenta esa comparación como sincronización individual de cada campo.

![Tres vehículos durante el replay](04-replay-three-vehicles-map.png)

Mapa: Esri World Imagery y proveedores. D1/SYSID 1, D2/SYSID 2 y R1/SYSID 3;
simulación ArduPilot SITL grabada. Captura original de Flet, sin editar posiciones.

![Drones finalizados y rover en marcha, con trazas](05-replay-rover-running.png)

Las trazas son posiciones recibidas muestreadas, no rutas planificadas ni una
reconstrucción exhaustiva de los tlogs. Los puntos de los drones pasan a gris al
caducar su telemetría; su finalización acreditada sigue siendo histórica. El rover
continúa RUNNING y acaba UNKNOWN por falta de contrato independiente de finalización.
El registro de misión mantiene los tres COMPLETED; RECORD_ONLY explica la diferencia
sin modificar estados. El timeline histórico se conserva en su panel.

![Caducidad después de acabar la publicación](08-replay-expired.png)

[Rechazo de corrupción](07-replay-corrupt-preserved.png), [registro histórico](03-replay-historical-mission.png)
y [estado final](06-replay-rover-unknown.png). El driver alteró un documento después
de finalizar el productor, identificado TEST_ONLY. CONTENT_HASH_MISMATCH conservó
la vista. Restaurar los bytes originales no creó una aceptación ni rejuveneció el
timestamp; a los cinco segundos aparece CADUCADO. REPLAY nunca se vuelve LIVE.

## Seguridad e interoperabilidad

Dos endpoints TCP efímeros propios: **0 conexiones y 0 bytes MAVLink** durante todo
el proceso. Logs sin CONNECT/PENDING/COMMAND, dos sesiones MONITOR desconectadas,
configuración y selección operativa drone_02 intactas. Consultar rover_01 no lo añade
al registro local ni cambia SYSID, UUID, trayectorias o permisos. Los tests comprueban
también disabled=True de los controles Flet tras observaciones y APPROVED externos.
La limitación conocida de UIA (IsEnabled=True ya antes/después) no se utiliza como
prueba de autorización: se contrastan guardas, propiedades reales y tráfico.

Se encontró y corrigió un fallo real de NTFS: el open CRT del lector podía bloquear
el reemplazo desde WSL. El lector ahora abre solo para lectura, comparte DELETE,
rechaza reparse points y cierra el handle sin herencia. No cambia ACL. La prueba
WSL/Windows conserva los bytes antiguos en el handle mientras aparece el archivo
nuevo; la reproducción final realizó sus 271 reemplazos sin ese error.

Los intentos anteriores quedan fuera de Git sin contarlos PASS: bloqueo de
reemplazo; selección UIA que no contemplaba la etiqueta compuesta del marcador y
aplicaba rueda sobre el mapa; consulta durante reconstrucción de tarjetas; carrera
exists/read del archivador. Se corrigieron la apertura Windows, la estabilidad de
controles y el driver. No se relajaron validaciones ni se modificó el productor.

## Cámaras y límites

![Fotografías sintéticas separadas del vuelo](09-synthetic-photographs-separate.png)

Las dos fotografías conservan AGL/poses SYNTHETIC 60/80 m, identidad, fecha y hashes.
Son vistas derivadas de ortofoto IGN, CC BY 4.0 scne.es, con atribución visible.
No se asignan al replay de Canberra. El vuelo no dispone de AGL verificable, montaje
de cámara ni tiempos por campo acreditados; AMSL y HOME siguen separados y AGL N/D.
No se genera una foto atribuida a ese vuelo ni se simula una adquisición agrícola.

Pruebas locales: Windows 598 PASS y 11 omitidas; cámaras Linux 131 PASS y una
específica de Windows omitida, incluidas las ocho pruebas del renderer externo.
Los resultados son baterías solapadas, no observaciones independientes acumulables.
Los JUnit, CI final, grabación MP4 real y hashes completos del cierre se conservan
en el informe externo de entrega. El vídeo es ilustrativo, no una medición de latencia.

Pendientes: revisión manual del usuario, salidas pasivas/tasas e identidad/frescura
para dos SITL vivos; AGL/montaje/sincronización para georreferenciar fotos; parcela,
plan y cobertura/solape para una misión agrícola. No se cambiaron failsafes,
retenciones ni políticas operativas; el hash de archivo no autentica al emisor.
