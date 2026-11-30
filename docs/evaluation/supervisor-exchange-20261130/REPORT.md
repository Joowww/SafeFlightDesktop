# Intercambio periódico y preparación de cámara — 30/11/2026

Continuación local de `d3d4d9f`, publicado por fast-forward sin mover etiquetas
ni crear Releases. El incremento nuevo no se publica automáticamente.

## Demostración real entre programas

El productor TFG `safeflight_exchange publish` se ejecutó en su entorno WSL;
SafeFlight, en su entorno Windows/Flet nativo, con un directorio NTFS explícito.
El lector solo abrió current.json, cada dos segundos en un worker.

1. Publicación PLANNED → detección automática → misión y vehículos en el panel.
2. Publicación COMPLETED del registro REAL_SITL histórico de 28/11/2026 → detección
   automática → estados/evidencias y sus 16 eventos originales.
3. Republicación antigua rechazada por el productor (`OLDER_THAN_PUBLISHED`).
4. Corrupción identificada como TEST_ONLY por el driver → CONTENT_HASH_MISMATCH;
   la misión COMPLETED anterior y su timeline siguen visibles.
5. Parada del lector; restauración del archivo válido mediante el productor.

[Comandos, stdout, instantes y hashes](producer-records.json),
[PLANNED original](planned.current.json), [COMPLETED original](completed.current.json),
[reporte nativo](native-gui-report.json). Ambos archivos válidos coinciden byte a
byte con los fixtures de intercambio reales. No se adelantó su timestamp ni se
atribuyó al consumidor la reverificación del vuelo realizada por el productor.

![Actualización PLANNED sin importación manual](03-supervisor-planned.png)

![Actualización COMPLETED histórica](04-supervisor-completed.png)

![Timeline original completo visible](05b-supervisor-timeline-end.png)

![Corrupción rechazada, vista anterior conservada](06-supervisor-invalid-rejected.png)

## Frontera operativa

Dos endpoints TCP efímeros de la prueba: cero conexiones y cero bytes. Logs sin
CONNECT/PENDING/COMMAND; ambas sesiones desconectadas y MONITOR, configuración y
selección drone_02 idénticas. La importación no añade el rover externo al registro
local ni cambia SYSID. Las propiedades disabled de los controles Flet se verifican
también tras APPROVED por intercambio. UIA mantiene su limitación conocida:
IsEnabled=True antes/después no es prueba de autorización; se contrastan propiedades
Flet, guardas y tráfico. No se accionaron mandos físicos ni se inició MAVLink/SITL.

ACL del directorio de demostración revisadas: usuario local, administradores y
SYSTEM, sin escritura concedida a otras cuentas no privilegiadas. DrvFs informa
modo no aplicado: eso se conserva en el stdout del productor. No se modificaron
las ACL ni se presenta SHA-256 como autenticación.

## Dos cámaras y datos preparados

![Dos fotografías virtuales independientes](01-two-virtual-photos.png)

Estas imágenes siguen siendo vistas derivadas de ortofoto IGN con poses y AGL
SYNTHETIC de 60/80 m, atribución visible CC BY 4.0 scne.es. No se vinculan falsamente
con las coordenadas de los tlogs SITL. Los recibos históricos no se modificaron.

[Replay real preparado](camera-real-replay.json): dos SYSID, origen de conexión,
misión/ejecución, hash de plan, posición, actitud NED/FRD, alturas AMSL/HOME y reloj
de recepción UTC separado del boot ms. SHA-256 de las fuentes contrastados con el
sello histórico antes de copiarlas; CRC verificado al decodificar.
[Comparación con el observador TFG real](camera-observer-comparison.json): posición,
altura relativa y dominio temporal coinciden en ambos vehículos.

Cada archivo tiene tres retrocesos del reloj UTC de recepción, de unos 1,1 s.
Se registran los valores originales y se deniega la acreditación de frescura del
conjunto. AGL, montaje de cámara y UUID de conexión viva quedan desconocidos.
`capture_ready=false`; no se generan fotografías nuevas desde ese replay.

El consumidor offline adicional reutiliza el contrato real
`tfg.safeflight-observation/1` de `0df9012fb` y sus casos aceptados/rechazados.
No sondea observation.json ni mezcla esas observaciones con la misión histórica.
El fixture no ofrece timestamps por campo: no se inventan para afirmar sincronía.

## Validación y límites

- Linux cámaras actual: 130 PASS, incluidas ocho del renderer externo fijado y
  los controles POSIX de permisos, symlink y FIFO.
- Focalizadas Windows: 183 PASS, 10 omitidas (ocho renderer opcional y dos POSIX).
- Prueba nativa automática entre procesos: PASS; las capturas son reales, obtenidas
  con foco de ventana comprobado, sin presentarlas como revisión manual del usuario.
- La regresión Windows completa, build y prueba del EXE final se identifican por
  su commit en los reportes externos de esta campaña; no se sustituyen por estos
  resultados focalizados ni se suman baterías solapadas.
- CI del código publicado d3d4d9f: Windows/Linux correctos; macOS falla en cuatro
  pruebas de igualdad exacta geométrica. Corrección local de redondeo con regresión
  de ULP y rechazo de micrómetro; confirmación macOS pendiente, sin segundo push.

Los intentos de preparación fallidos quedan fuera de Git, sin contarlos como
PASS: identificador de test de 4 MiB incompatible con entorno Windows; pin del
productor detenido al detectar su nueva revisión, después revisada; argumento
sequence ausente en una invocación del observador; rechazo inicial del replay
ante retrocesos de reloj, después conservados como diagnóstico y validez negativa.
Ninguna evidencia histórica ni etiqueta de referencia se cambió para hacer pasar
una prueba. Los originales de esta carpeta se verifican con SHA256SUMS.

Procedimiento, permisos, contratos y siguientes pasos:
[guía de intercambio y entradas de cámara](../../SUPERVISOR_EXCHANGE_AND_CAMERA_INPUTS.md).
