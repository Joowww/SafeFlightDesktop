# Revisión del SafeFlight original de Joan

Revisión de código local e historial disponible realizada el 27/11/2026. No se ha ejecutado el código histórico ni conectado hardware.

Origen inspeccionado sin editar: `C:\Users\joelm\SafeFlightDesktop`. HEAD `748431e` (`main`) con modificaciones locales preexistentes. Las líneas siguientes de la columna «directorio» corresponden a los archivos locales; las de la rama corresponden al objeto Git `df94f96699f41b0202bb28c8332d8c77e255e560`.

| Capacidad | Directorio original actual | Rama original `origin/multiple_drones` |
|---|---|---|
| Dos conexiones MAVLink | AUSENTE: `App_flet.py:249`, `SafeFlightApp.__init__`: único `_g_drone_manager`. `models/DroneManager.py:30`, `setup_drone`: único `link` | IMPLEMENTADO EN CÓDIGO, NO EJECUTADO: `App_flet.py:1147` `_get_or_create_manager`, `2522` `_add_fleet_drone_action`, `2550` `_fleet_connection_worker`; gestor y enlace por puerto |
| Configuración independiente | AUSENTE como flota | PARCIAL: adicional configurado solo por puerto, `udpin:0.0.0.0:{port}` en `App_flet.py:2538` |
| Registro de varios vehículos | AUSENTE | PARCIAL: `drone_fleet` por puerto en `App_flet.py:199`; sin identidad estable ni registro SYSID |
| Separación por SYSID y detección de duplicados | AUSENTE como arquitectura de flota | AUSENTE: gestor por socket/puerto, sin comprobar que el emisor sea el autopiloto esperado |
| Posiciones simultáneas en mapa | AUSENTE | IMPLEMENTADO EN CÓDIGO, NO EJECUTADO: `App_flet.py:1546` `_update_ui_loop` recorre flota; `2569` `_update_fleet_marker_on_map` |
| Selector de vehículo | AUSENTE | PARCIAL/DESACTIVADO: propiedad `drone_manager` en `156` y `_set_active_drone_action` en `1175`; botón `SET ACTIVE` comentado en `_add_fleet_status_row`, línea `1171` |
| Vídeos independientes | AUSENTE: `_global_video_worker`, `App_flet.py:53`, una fuente `_g_stream_sdp` | AUSENTE: mismo patrón global en `App_flet.py:50` |
| Trayectoria por vehículo | AUSENTE: una `current_trajectory` en `App_flet.py:271` | PARCIAL: controlador por gestor, pero una `current_trajectory` en `230`; `_kb_control_worker:339` llama solo al `tick` activo en `351` |
| GUIDED sin AUTO | IMPLEMENTADO PARA UN VEHÍCULO: `models/TrajectoryController.py:_send_current_target` emite SET_POSITION_TARGET_GLOBAL_INT; `DroneManager.set_mode_trajectory` | Igual; falta supervisión concurrente y asignación independiente desde la UI |
| Aislamiento de comandos y autorización por conexión | AUSENTE | AUSENTE: `models/DroneConnection.py:connect` usa DroneKit sin prevenir múltiples destinos UDP |

Commits relevantes de Joan:

- `a8e63e333b317945f1786d13ec81514266adaea3`, 13/04/2026: `feat: Multiple drone visualization`.
- `f09d785dc554985c0b4494ebc1c4535f56f14123`, 13/04/2026: `fix: desactivar boto set active`; comenta el botón.
- `df94f96699f41b0202bb28c8332d8c77e255e560`, 20/04/2026: punta de `origin/multiple_drones`.

La rama multidrón no es antecesora del `main` local. Hay desarrollo real de conexión y visualización de varios drones, pero no una solución completa y operativa de control con selector, vídeos y trayectorias independientes.

Comparación adicional: `C:\Users\joelm\SafeFlightDesktop-GitHub`, HEAD `bdaec12` (`feature/mission-plan-import`), y `feature/desktop-sitl-authorization`, punta `1e6e9b7`. Ambos conservan el gestor y vídeo globales; los múltiples perfiles son configuraciones alternativas. La rama SITL aporta CommandGuard, pruebas de procedencia, ejecución GUIDED y retención de enlace al cerrar la página. Es la base utilizada para esta implementación. No se ha modificado el original, el checkout GitHub ni sus worktrees SITL/Android.

Reutilización efectiva: `DroneManager`, `CommandGuard`, `SimulationProvenance`, `HeartbeatMonitor`, `Trajectory`, `TrajectoryController`, `KeyboardController`, `MapView.vehicle_position`, `AppPaths` y el stack Flet/flet-map/PyAV. La idea de registro por vehículo y colores coincide con el prototipo de Joan; no se ha fusionado su rama ni trasladado sus controles desactivados.
