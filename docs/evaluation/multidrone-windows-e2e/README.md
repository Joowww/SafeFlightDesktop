# Validación final: vuelo desde botones Windows reales

27/11/2026 · Código de control `8a77657` · Rama `feature/desktop-multidrone-stabilization`.

**Resultado: E2E COMPLETADO, 22/22 comprobaciones correctas**, con `App_flet.py --fleet` ejecutado por el Python nativo Windows **3.12.1** de `C:\Users\joelm\SafeFlightDesktop-GitHub\.venv\Scripts\python.exe`.

El [runner](../../../tests/gui/desktop_fleet_windows_e2e.py) usa pywinauto/UI Automation para pulsar botones, escribir coordenadas y marcar las cinco casillas. No importa modelos de vuelo, no crea un emisor MAVLink y no llama a métodos internos para autorizar, armar o navegar. Lee los logs exclusivamente para comprobar los efectos. El vuelo anterior mediante modelos y esta prueba nativa son evidencias distintas.

## Base y protecciones conservadas

[base-protections.json](base-protections.json) comprueba:

| Protección | Resultado |
|---|---|
| `270841e`: autorización SITL verificada | Incluido por ascendencia; `SimulationProvenance.py` conserva sus bytes de la base |
| `d1b0609`: cierre Flet durante vuelo | Incluido; `retain_link_on_ui_close` y `_on_closing` individuales conservan su AST; ampliado el cierre nativo de flota |
| `2b469c3`: fixtures | Incluido; todos los bytes de fixtures y `.gitattributes` coinciden con la base |
| Checklist físico completo | `_build_authorize_dialog` conserva su AST y sus cinco confirmaciones |
| Bloqueo físico por defecto | Regresión de monitorización y comandos crudos correcta; autorización física prohibida en flota |
| Emisores múltiples | Regresión real con `mavudpin_multi`, tanto SYSID distintos como mismo SYSID local; no hay fan-out de vuelo |

No se fusionó ni copió código de `df94f96` (`origin/multiple_drones`). Se inspeccionó esa rama y se diseñó el registro/conexiones de flota sobre `1e6e9b7`, reutilizando DroneManager, CommandGuard, SimulationProvenance y controladores existentes. La idea de flota y colores coincide con el prototipo, cuya selección estaba desactivada; no se presentó como código integrado.

Correcciones selectivas necesarias para cerrar la validación, sin otra arquitectura:

1. UDP antiguo: bloquear la autorización y revocar permisos si aparecen varios peers, aunque anuncien el mismo SYSID. La escritura captura un único peer y no llama al bucle de difusión de DroneKit, evitando la carrera entre comprobar y transmitir. La flota conserva sus sockets independientes.
2. ARM seguido de TAKEOFF: no volver a solicitar ARM cuando ese mismo vehículo ya confirma armado. TAKEOFF conserva sesión, identidad, GUIDED, GPS y límites de altura; no se fuerza el armado ni se omiten controles del autopiloto.
3. Cierre nativo: con algún vehículo armado/estado desconocido, se bloquea cerrar la ventana y terminar el host, se conservan los enlaces y se revocan sesiones. LAND/RTL requiere una autorización explícita de recuperación. Con ambos desarmados se permite el cierre.

## Flujo ejecutado

[Informe completo](20261127T125602Z/report.json), campaña `20261127T125602Z`:

- Apertura del punto de entrada real con `--fleet` y conexión a dos TCP independientes.
- Ambas identidades y telemetrías con GPS válido; edición de ruta A/B por los campos de la ventana y guardado por vehículo.
- Cinco confirmaciones y SYSID escrito por cada autorización; autorizar Dron 1 deja Dron 2 en MONITOR.
- Botones separados **GUIDED → ARM → TAKEOFF**, en ambos; alturas confirmadas por telemetría.
- Botón **Ejecutar GUIDED** de ambos; cambio de selección en ambos sentidos durante la navegación. El dron no seleccionado siguió desplazándose (7,20 m y 5,08 m observados en esas ventanas de comprobación).
- Ambos controladores confirmaron **3/3 waypoints**, `finished=true`.
- CLOSE nativo mientras ambos estaban armados: el proceso y las dos conexiones permanecieron vivos, con el mismo UUID; ambas sesiones quedaron MONITOR, sin autorización implícita.
- Recuperaciones LAND/RTL autorizadas explícitamente mediante el diálogo.
- **LAND Dron 1 → DISARM**, después desconexión Dron 1 mientras Dron 2 seguía armado y autorizado; el enlace/control de Dron 2 mantuvo su UUID y telemetría vigente.
- **RTL Dron 2 → DISARM**, y cierre seguro de la ventana/proceso.

Las casillas y la procedencia siguen siendo obligatorias: el primer intento nativo de autorización se rechazó porque la automatización dejó dos casillas sin marcar. Se corrigió el clic al glifo y se comprobó el estado de cada casilla. Ese intento y las comprobaciones previas sin vuelo no se cuentan como E2E completados: [resumen de intentos](attempts-summary.json); originales archivados localmente en `build/windows-e2e/attempts`.

## Estado final, capturas y métricas

| Vehículo | TAKEOFF confirmado | Waypoints | Acción final | DISARM | Máximo de altitud observado | Distancia horizontal aproximada |
|---|---:|---:|---|---|---:|---:|
| drone_01 / SYSID 1 | 2,996 m | 3/3 | LAND, después desconexión | **Confirmado** | 3,012 m | 28,39 m |
| drone_02 / SYSID 2 | 4,056 m | 3/3 | RTL | **Confirmado** | 15,002 m | 36,69 m |

Los 15 m de Dron 2 corresponden a RTL del autopiloto con sus parámetros previos, no al TAKEOFF de 4 m. **No se modificaron failsafes ni se solicitaron escrituras de parámetros.** Los hashes de todos los `.parm` coinciden antes/después. Métricas calculadas a partir de muestras de telemetría de aproximadamente 1 Hz, no medidas físicas de precisión.

- [Dos drones en vuelo GUIDED](20261127T125602Z/04-concurrent-guided-paths.png).
- [Ambas rutas completadas](20261127T125602Z/05-both-routes-completed.png).
- [Cierre bloqueado y enlaces conservados](20261127T125602Z/06-close-blocked-links-retained.png).
- [Desconexión individual](20261127T125602Z/07-individual-disconnect.png).
- [Estado final](20261127T125602Z/08-final-disarm.png).
- [Gráficas de trayectoria y altitud](20261127T125602Z/trajectories-and-altitude.png), también [SVG](20261127T125602Z/trajectories-and-altitude.svg).
- Dron 1: [eventos y telemetría](20261127T125602Z/drone_01-events.json), [métricas](20261127T125602Z/drone_01-metrics.json).
- Dron 2: [eventos y telemetría](20261127T125602Z/drone_02-events.json), [métricas](20261127T125602Z/drone_02-metrics.json).

Dron 1 confirmó desarmado antes de su desconexión; la lectura posterior de ese enlace es «desconectado», no una nueva confirmación de estado. Su muestra de DISARM y la de Dron 2 se conservan por separado en `final_disarm_evidence` del informe.

## Aislamiento y límites

[isolation.json](isolation.json) y la comprobación del runner acreditan contenedores propios, binario SITL conocido, redes independientes sin NAT saliente, puertos publicados exclusivamente en `127.0.0.1:15760/15761`, sin privilegios ni dispositivos serie/USB, sin MAVProxy y con un único contenedor por red. No se detectaron puertos serie ni procesos de vuelo ajenos antes de automatizar. La aplicación solo abrió esos destinos de control y comprobó identidad/peer/UUID de conexión. No hubo ninguna conexión al Cube Orange ni operaciones sobre hardware físico.

Los dos vídeos son simulados. No se valida vuelo físico, cámaras reales, N>2, evitación de colisiones, AUTO ni un router MAVLink arbitrario con destinos ocultos. El cierre probado es el evento nativo normal; terminar el proceso por fuerza o apagar Windows sigue fuera del control de la aplicación. La retención/revocación de sesiones Flet se comprueba además mediante regresión, sin otorgar autorizaciones nuevas.

## Tests y repetición

**346 pruebas correctas, una omitida** (servidor RTSP de pruebas no disponible en 18554): [resumen](regressions.txt), [JUnit](regressions.xml). Incluyen comandos cruzados, broadcast, SYSID duplicados, cambio de peer, reconexión con UUID nuevo, autorización por vehículo, rechazo físico y cierre con ambos armados.

[Guía y comando PowerShell exacto](../../operations/multidrone-windows.md). La prueba automática completa es `python tests/gui/desktop_fleet_windows_e2e.py` con las ventanas de flota cerradas y los dos SITL propios ya acreditados. `--prepare-only` solo conecta y asigna rutas, sin autorizar ni volar. Si falla una interacción con vehículos armados, el runner no termina silenciosamente el host: deja la ventana y conexiones para recuperación explícita y registra `completed=false`.
