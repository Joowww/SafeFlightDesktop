# Estabilización del control multidrón

Código final de aplicación y build: `de954f0`, rama `feature/desktop-multidrone-stabilization`.
La base `1e6e9b7` conserva `270841e`, `d1b0609` y `2b469c3`.
[Verificación final de protecciones](base-protections-final.json): procedencia SITL,
checklist físico, cierre individual y bytes de fixtures conservados.
La regla de fixtures de `.gitattributes` se mantiene; se añade `-text` para
`docs/evaluation/**`, preservando los hashes de evidencias en checkouts Windows.
No se ha integrado código del prototipo `df94f96`.

## Altura de retorno y velocidad

[Lectura de ambos autopilotos](parameter-readback.json): `RTL_ALT_M=15`,
`RTL_CLIMB_MIN_M=0`, `RTL_ALT_TYPE=0` (HOME), `RTL_CONE_SLOPE=3`,
`RALLY_TOTAL=0`, geocerca desactivada, `WP_SPD=10`, `WP_ACC=2.5`,
`WP_SPD_UP=2.5`, `WP_SPD_DN=1.5`, `RTL_SPEED_MS=0`.
No se ha escrito ningún parámetro. La configuración antigua contiene
`WPNAV_SPEED=200`, pero el autopiloto actual expone `WP_SPD` en m/s.
En versiones anteriores, `RTL_ALT`, `RTL_CLIMB_MIN` y `WPNAV_SPEED`
se expresan en cm o cm/s; el lector convierte ambas nomenclaturas y rechaza
valores contradictorios o no finitos.

El ascenso histórico a 15 m durante RTL es compatible con los parámetros leídos.
La estimación de la UI considera altura actual y de navegación, ascenso mínimo,
distancia HOME y cono. Expone por separado una cota conservadora que no depende
de que el cono o la geocerca reduzcan el ascenso. HOME relativa no equivale a
altitud MSL. Rally points o referencia terreno desconocidos impiden acreditar
esta previsión. Si falta información o un techo validado es incompatible, se
rechaza una autorización normal/nuevo vuelo; LAND/RTL de recuperación siguen
disponibles con autorización explícita. La aplicación no filtra el failsafe
interno del autopiloto ni reemplaza automáticamente RTL por LAND.

El selector anterior solo guardaba `TrajectoryController.speed`; los mensajes
`SET_POSITION_TARGET_GLOBAL_INT` ignoraban las velocidades y no existía una
solicitud efectiva de cambio. Se envía ahora `MAV_CMD_DO_CHANGE_SPEED` (178),
tipo 1, velocidad horizontal en m/s, ligado al SYSID/COMPID y permiso de esa
conexión. La ruta requiere ACK aceptado antes de enviar sus destinos. Se solicita primero
la posición actual para inicializar el submodo Pos; después se aplica la velocidad
y se inicia la ruta. No se utiliza
`PARAM_SET`. Un ACK acredita aceptación de la orden, no un límite físico.
La medida horizontal es `hypot(vx,vy)`; vertical positiva hacia arriba es `-vz`.
El HUD individual también separa ambas. Los pulsos diagonales de teclado
normalizan su vector horizontal. Se registra exceso sostenido tras dos segundos
por encima de consigna + máximo(0,3 m/s, 20 %); RTL usa su propia política.

La evidencia externa histórica de 5,54 m/s representa velocidad horizontal
máxima y procede de `safeflight_sitl_20261126T194805Z_full/results.json` del TFG,
consultado sin modificarlo. El defecto de la consigna permitía que la navegación
usara la configuración del autopiloto. El antiguo HUD mostraba además el módulo
3D como velocidad, un problema distinto. Ninguna cifra de UI constituye por sí
misma un límite físico acreditado.

Referencias: [RTL de ArduPilot](https://ardupilot.org/copter/docs/rtl-mode.html),
[órdenes GUIDED](https://ardupilot.org/dev/docs/copter-commands-in-guided-mode.html),
[MAV_CMD_DO_CHANGE_SPEED](https://mavlink.io/en/messages/common.html#MAV_CMD_DO_CHANGE_SPEED).
La versión exacta del binario está identificada por SHA-256 en los manifiestos.

La [ejecución intermedia](speed-before-transition-fix/report.json) completó
los 22 checks del flujo, con ambos DISARM, pero **no resolvió la velocidad**:
los máximos fueron 4,43 y 4,50 m/s pese al ACK de 1 m/s. Esa evidencia se
conserva intacta. Al pasar de TAKEOFF a Pos, `ModeGuided::pva_control_start`
reinicializa el controlador desde `WP_SPD`. La corrección `de954f0` solicita
primero la posición actual, aplica después la velocidad y exige el ACK antes
de enviar los destinos de ruta. Se comprueba el orden en tramas reales con
emisores sintéticos y el efecto en el E2E final. La solicitud de posición actual
no acredita inmovilidad física. Los avisos de exceso se mantienen.

## E2E final Windows y precisión observada

[Informe final](windows-final/report.json): **24/24 checks correctos**, ambos
DISARM confirmados. Incluye GUIDED → ARM → TAKEOFF, tres destinos independientes,
selección mientras el otro navega, cierre nativo bloqueado con sesiones revocadas,
recuperación explícita y desconexión individual. Añade dos checks de velocidad
medida, realizados después de recuperar y desarmar ambos simuladores.

| Vehículo | Ruta | Final | Máximo H en GUIDED, consigna 1 m/s | Exceso sostenido | Altura máxima de toda la prueba |
|---|---|---|---:|---:|---:|
| drone_01 | 3/3 | LAND → DISARM | 1,040 m/s | 0 muestras | 3,083 m |
| drone_02 | 3/3 | RTL → DISARM | 1,050 m/s | 0 muestras | 15,002 m |

[Dron 1: traza](windows-final/drone_01-events.json) y
[métricas](windows-final/drone_01-metrics.json);
[Dron 2: traza](windows-final/drone_02-events.json) y
[métricas](windows-final/drone_02-metrics.json).
Las medidas de velocidad provienen de GLOBAL_POSITION_INT (cm/s), supervisadas
cada 40 ms y volcadas cada segundo; no son una medición física independiente.
RTL de Dron 2 llegó a 2,36 m/s horizontal: su política de velocidad no es la de
la ruta GUIDED. El retorno partió de unos 4 m y ascendió hasta la altura de
retorno prevista, aproximadamente 15 m. Los 2 mm observados sobre 15 m ilustran
que una cota calculada no garantiza un techo físico sin margen validado.

El controlador confirma waypoints con radio 1,5 m y tolerancia vertical 0,8 m.
[Análisis derivado](windows-final/derived-summary.json), identificado por hashes
de las entradas originales: distancias mínimas a los puntos en muestras GUIDED
1 Hz, respectivamente 0,79 / 0,80 / 0,04 m y 0,73 / 0,83 / 0,03 m.
Son aproximaciones muestreadas, no errores instantáneos exactos de aceptación.
Los JSON originales no se han modificado; su antiguo `mode_sequence` enumera
modos únicos, mientras el análisis derivado registra las transiciones del vuelo
GUIDED → LAND y GUIDED → RTL. Las métricas originales de proximidad solo incluían
muestras con secuenciador activo, excluyendo la aproximación final ya completada.

![Velocidad y altura](windows-final/speed-and-altitude.png)
![Trayectorias](windows-final/trajectories.png)

[Captura de navegación concurrente](windows-final/04-concurrent-guided-paths.png),
[cierre bloqueado](windows-final/06-close-blocked-links-retained.png) y
[estado final](windows-final/08-final-disarm.png). Tras desconectar el primer dron,
su tarjeta indica estado desconocido; la prueba de su DISARM es el registro
anterior a la desconexión, conservado en `final_disarm_evidence`.

El [intento previo con pre-arm rechazado](attempt-prearm-rejected/report.json)
no está completado y no se cuenta como vuelo. ArduPilot rechazó ARM por falta de
estimación de posición; el runner ahora espera `is_armable` y `ekf_ok`, además
de GPS y heartbeat. No se relajó el pre-arm.

## Compilación limpia y ejecutable Windows

[Build](windows-build-report.json): **SUCCESS**, fuente exportada `de954f0`,
`dirty_worktree=false`, Python 3.12.1 Windows x64, dependencias instaladas en un
entorno nuevo, **384 tests correctos y uno omitido** (RTSP ausente).
[JUnit](windows-regressions.xml), [registro del build](windows-build.txt),
[versiones resueltas](windows-environment.txt) y
[self-check empaquetado](windows-packaged-self-check.json), `frozen=true`.
Incluye PyAV/H.264, dialectos MAVLink, recursos, perfiles y cliente Flet.
[Checkout limpio](clean-checkout-byte-check.json) de `c42d4d0`, con
`core.autocrlf=true`: 84 archivos de fixtures/evidencias conservaron exactamente
sus bytes; [115 tests de contrato, resultados y confianza](clean-checkout-tests.txt)
correctos y checkout sin cambios. Las reglas de atributos preservan los hashes.
El ZIP generado tiene SHA-256
`2fa0d1bf3e803cee16ee384de50e519e67e0fc9fd66623a73504fcc00f3e0fed`.

[Prueba del EXE multidrón](windows-packaged-fleet/report.json):
`prepare_only_pass=true`, dos conexiones/telemetrías, dos vídeos simulados y
edición de las dos rutas mediante botones reales. Ambas sesiones MONITOR,
sin autorización ni vuelo. Esta prueba registra el hash del ejecutable.
[Prueba del EXE individual](windows-packaged-single/report.json): apertura,
monitorización visible, ningún CONNECT solicitado y cierre normal, código 0.
La ejecución de vuelo completa de 24 checks corresponde a **código fuente**;
no se presenta la comprobación del EXE como otro vuelo.

La primera comprobación empaquetada no pudo revelar un control; no se cuenta
como éxito. Se restauró el desplazamiento al principio antes de controles
principales y la repetición pasó. El primer smoke individual usaba un umbral
arbitrario de 50 elementos de accesibilidad; la ventana tenía 31. Se corrigió
para esperar el control CONNECT real, se limpió la ventana propia desconectada
y la prueba final pasó. No se modificó el código de aplicación tras `de954f0`.

[Main público](public-main-tests.txt): revisión `4470f0d`, 156 tests y self-check
correctos con una omisión RTSP, desde copia independiente y sin modificar main.
Se usó el entorno limpio de esta campaña; no se repitió el empaquetado de main.
[Guía PowerShell para estudiantes](../../operations/windows-student.md).
Build local, ejecución fuente, prueba GUI, artefactos CI y Releases tienen
alcances separados. No se ha publicado ningún artefacto ni lanzado nuevo CI.

## Aislamiento y robustez

Capturas reales de tramas recibidas por emisores **sintéticos** de loopback:
[Dron 1](drone_01-recipient-capture.json),
[Dron 2](drone_02-recipient-capture.json). Cada prueba intenta destino contrario,
broadcast SYSID, broadcast COMPID y destino propio. Resultado esperado: una sola
orden crítica recibida por el destinatario propio y cero por el otro. Son tramas
MAVLink y contadores de aplicación; no se presentan como una captura PCAP.

| Caso | Comportamiento y comprobación |
|---|---|
| Pérdida de telemetría 1 durante ruta 2 | Se revoca y detiene el secuenciador 1; siguen saliendo posiciones de 2. Sockets sintéticos, `test_transport_matrix`. |
| Pérdida de vídeo 2 | Se retira la imagen antigua; vídeo 1 y MAVLink de ambos siguen vigentes. `test_video_lifecycle`. |
| Reconexión mismo SYSID | UUID nuevo, MONITOR y autorización explícita; token anterior rechazado. `test_fleet`. |
| Emisor inesperado | Conexión afectada contaminada y revocada, destino del otro intacto. `test_fleet`, `test_transport_matrix`. |
| Puerto incorrecto | Handshake acotado y error individual sin revocar el otro. `test_transport_matrix`. |
| Comando cruzado/broadcast | Bloqueado antes de transmitir, en ambos sentidos; capturas por receptor. |
| Selector durante TAKEOFF | Identidad, UUID, altura y trayectoria se capturan antes de programar el worker. Prueba de despacho con acción simulada. |
| Selector durante RTL | Mismo aislamiento del despacho; prueba con acción simulada. |
| Aterrizaje individual | E2E nativo: LAND/DISARM 1 mientras 2 conserva enlace, autorización y armado. |
| Recarga/pérdida de sesión | `detach_ui` conserva conexiones y rutas, revoca sesiones; reapertura no autoriza. Pruebas de ciclo de vida. |
| Cierre de ventana armado | E2E nativo: cierre bloqueado, mismo UUID, monitorización, recuperación explícita. |
| Muerte de backend | Ventana nativa desaparece; el autopiloto conserva responsabilidad de recuperación. Pruebas independientes abajo. |
| Pérdida de heartbeat | Se revoca autoridad y se inhibe heartbeat saliente de ese enlace. Prueba de entrada perdida sin pausar SITL. |
| Imagen congelada | Se distingue falta de frames de imágenes nuevas idénticas; estas últimas son «posible congelación», también compatibles con escena estática. |
| ARM/TAKEOFF repetido | No se encolan duplicados; ARM ya armado se rechaza; TAKEOFF en vuelo conocido se rechaza; LAND/RTL no quedan bloqueados por un campo de altura inválido. |

TCP conserva un único stream sin reconexión silenciosa; UDP conecta un socket
exclusivo al peer configurado. La identidad se verifica antes de DroneKit.
Un GCS no acredita un autopiloto, aunque copie SYSID/COMPID. Los mensajes
no soportados por el dialecto no se convierten en telemetría: se verifica la
identidad de su cabecera y se descartan. Esto evita interpretar el encabezado
vacío 0/0 del objeto `MAVLink_unknown` como un nuevo emisor. El contenido
no reconocido tampoco acredita procedencia ni permisos.

## Ciclo de vida y failsafe independiente

[Backend muerto](backend-death/report.json): SYSID 1, despegue GUIDED a 3 m;
terminación del proceso de estación, RTL y DISARM observados por otra UART.
Reloj del autopiloto avanzó **19 700 ms**, máximo relativo observado 3,070 m.
[Pérdida de entrada](inbound-loss/report.json): se drena y descarta la entrada
solo en la estación; el reloj avanzó **20 700 ms**, RTL/DISARM confirmados,
máximo 3,072 m. La estación terminó en MONITOR, heartbeat inhibido y datos
últimos marcados como antiguos; su copia local seguía diciendo ARM/GUIDED,
lo que ilustra por qué no es evidencia de estado actual.

El observador usa la UART TCP 5762 dentro del contenedor y SYSID 254/COMPID 191;
solo solicita datos y parámetros. Nunca transmite heartbeat GCS ni órdenes de
recuperación. Los JSONL conservan `time_boot_ms`, modos y armado originales.
`FS_GCS_ENABLE=1`, `FS_GCS_TIMEOUT=5`, `FS_OPTIONS=16` y los archivos de parámetros
se conservaron. El cono de retorno y la proximidad HOME explican que estas
pruebas no ascendieran a 15 m. La prueba anterior basada en pausar el contenedor
solo demuestra revocación local y no se utiliza aquí para acreditar failsafe.

[Caída nativa sin vuelo](windows-backend-lifetime.json): cliente y backend
Windows reales, dos sesiones MONITOR desconectadas, backend terminado por fuerza
y ausencia de ventana huérfana. [Captura previa](windows-before-backend-loss.png).
El modo flota Windows utiliza un Job Object con `KILL_ON_JOB_CLOSE`, creado antes
del frontend; si falla su instalación, el arranque se detiene antes de conectar.
No se aplica al modo individual. [Semántica de Windows](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

Cerrar/recargar una página conserva supervisión mientras vive el backend, detiene
secuenciadores y revoca autorización. Cerrar voluntariamente un enlace solo afecta
a su vehículo. Finalizar normalmente exige DISARM. Morir el backend destruye la
estación: la aplicación no puede retener enlaces en memoria ni pilotar después;
la recuperación corresponde al autopiloto. No se ha acreditado seguridad física,
RC, batería, geocerca real, dos cámaras reales, ni failsafe físico. Las dos pruebas
independientes de failsafe se ejecutaron sobre SYSID 1.

## Integración y publicación

[Contrato del supervisor](../../integration/supervisor-view.md): solo lectura,
versionado, run_id, plan/hash, progreso, medidas, GUIDED/LAND/RTL/DISARM declarados,
errores y timestamps. Los datos externos se distinguen de MAVLink y envejecen.
No se ha habilitado ningún comando del supervisor ni modificado el TFG.

[Exportación portable](../../operations/source-publication.md),
[auditoría inicial de contenido](publication-audit.json) e
[integridad de la exportación inicial](source-integrity-audit.json), correspondientes
a `ae8b8cd`. La entrega final lleva un inventario de su revisión y una auditoría
actualizada junto al paquete. El candidato Git independiente no tiene remoto;
el historial original se conserva aparte sin reescribirlo.
Los diagnósticos originales excluidos conservan SHA-256 y archivo local separado.
No se ha reescrito historial ni publicado código, ramas, binarios o Releases.
