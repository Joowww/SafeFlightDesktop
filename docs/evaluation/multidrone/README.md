# Evidencias iniciales de soporte multidrón — 27/11/2026

Validación posterior completa desde botones Windows: [22/22 E2E, ambos DISARM y protecciones conservadas](../multidrone-windows-e2e/README.md). Este directorio conserva la campaña inicial sin sustituir sus resultados históricos.

Rama local `feature/desktop-multidrone-stabilization`, base `1e6e9b7`, implementación `0b1bb5f`. Hashes de código y evidencias en [source-manifest.json](source-manifest.json). No hay push, merge ni control físico. La revisión del original se documenta en [review-original.md](review-original.md).

| Comprobación ejecutada | Resultado | Evidencia |
|---|---|---|
| Regresión Desktop y pruebas de flota | 342 correctas, 1 omitida: 330 Desktop + 12 nuevas; RTSP omitido por ausencia de servidor en 18554 | [tests.xml](tests.xml), [test-summary.txt](test-summary.txt) |
| Aislamiento UDP en kernel | Segundo emisor no recibe el tráfico; sin lista de clientes ni broadcast; cambiar el peer efectivo revoca antes del comando | `tests/fleet/test_fleet.py`, incluido en XML |
| Destino de comandos | Tramas con SYSID ajeno, SYSID 0 o COMPID 0 no llegan al receptor; permiso revocado tampoco transmite | Prueba de bytes reales con dos emisores sintéticos y captura de recepción por peer |
| Identidad ambigua y duplicada | Se rechazan SYSID duplicados y destinos compartidos; una identidad entrante incorrecta revoca solo su enlace y no altera el estado del otro | Pruebas de flota |
| Telemetría simultánea y desconexión individual | SYSID y posiciones distintos, selección sin revocar al otro, reconexión con generación nueva | Pruebas de flota |
| Vídeos y trayectorias independientes | Dos animaciones distintas; parar una conserva la otra; rutas guardadas y recuperadas por vehículo | Pruebas de flota y capturas |
| Interfaz real Flet web | Dos conexiones/vídeos/rutas; SYSID incorrecto rechazado; autorización válida, revocación y reapertura en monitorización | [gui-report.json](gui-report.json), [captura de rutas](03-synthetic-two-paths.png), [diálogo](02-synthetic-authorization.png), [reapertura](04-ui-reopened.png) |
| Ventana nativa Windows | Dos SITL desarmados conectados mediante botones reales, selección, dos vídeos simulados y cierre del proceso; no se autoriza ni vuela en esta prueba | [windows-smoke.json](windows-smoke.json), [captura Windows](05-windows-native-two-sitl.png) |
| Dos ArduCopter SITL | 19 comprobaciones correctas: conexiones, identidad/procedencia/pre-arm, monitor, autorización, despegues concurrentes 3/4 m, dos rutas GUIDED de 3 puntos, LAND/RTL y desarmado, segundo vuelo y pérdida individual | [sitl-report.json](sitl-report.json), [consola](sitl-console.txt) |
| Pérdida de enlace durante trayectoria | Revocación y parada solo de drone_01; drone_02 sigue supervisado; recuperación sin autorización automática; RTL del failsafe GCS del primero y LAND solicitado al segundo; ambos desarmados | Pasos finales del informe SITL, telemetría y auditoría por vehículo |
| Arranque individual y recursos | `App_flet.py --self-check` correcto; sin abrir enlaces de vuelo | [self-check.json](self-check.json) |
| Adaptador TFG | Snapshot de drone_01/drone_02/rover validado, actualización atómica, sin cambiar autorización ni trayectoria ejecutable | `tests/fleet/test_adapter.py` |

El vuelo automatizado usa `Fleet`, `DroneManager`, `CommandGuard`, `TrajectoryController` e `IsolatedConnection`, los mismos modelos invocados por la ventana. No se presenta como un vuelo completo pulsando sus botones ni como una misión AUTO. Los emisores sintéticos no ejecutan comandos. Los vídeos incluidos son fuentes `sim:`, no cámaras reales ni dos RTSP validados.

## Aislamiento del experimento

[isolation.json](isolation.json) registra hash del binario, imagen, IDs de los dos contenedores y sus puertos de loopback. Los contenedores no tienen dispositivos serie/USB, privilegios, red del host ni MAVProxy. Cada uno tiene un bridge exclusivo sin enmascaramiento IP saliente y un bind read-only a una copia de binario/parámetros, separado del workspace ArduPilot activo. Se comprobó además que no había procesos de vuelo ni puertos serie detectados antes de iniciar la demostración. No se conectó el Cube Orange.

Auditoría y telemetría del vuelo en [drone_01.jsonl](sitl-logs/drone_01.jsonl) y [drone_02.jsonl](sitl-logs/drone_02.jsonl), cada entrada con vehículo y UUID de conexión. El entorno Linux se conserva en [linux-test-environment.txt](linux-test-environment.txt). Windows utilizó el Python 3.13 del entorno existente indicado en la guía; no se empaquetó un nuevo EXE.

## Repetición y limitaciones

Seguir [la guía Windows/SITL](../../operations/multidrone-windows.md). Los scripts no deben competir por los mismos puertos con otra interfaz o experimento. El cierre de una página conserva sesiones de telemetría mientras vive el proceso; no conserva autorizaciones ni promete conexiones después de terminar el ejecutable.

N>2, hardware, cámaras reales, transporte serie/VPN, un router MAVLink con destinos ocultos y la alimentación automática del adaptador desde LangGraph quedan fuera de la validación. La importación visual de QGC `.plan` se conserva en la vista individual y no constituye esta prueba de navegación GUIDED.
