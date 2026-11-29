# Estado externo del supervisor

`SupervisorFleetAdapter` consume un snapshot por archivo JSON. No importa Hermes
ni LangGraph, no planifica y no envía órdenes. Cargar un snapshot tampoco concede
permisos, cambia rutas locales ni modifica el estado MAVLink. La versión 1 se
conserva para visualización de posición y trayectorias; la versión 2 añade:

```json
{
  "schema": "safeflight.supervisor-view/2",
  "run_id": "laboratory-01",
  "timestamp": "2026-11-27T12:00:00Z",
  "vehicles": [{
    "vehicle_id": "drone_01",
    "state": "NAVIGATING",
    "plan": {"id": "route-a", "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    "progress": {"waypoint_index": 1, "waypoint_count": 3, "finished": false},
    "position": {"lat": 41.3877, "lon": 2.1689, "alt": 3.0},
    "horizontal_speed_mps": 1.0,
    "vertical_up_mps": 0.0,
    "relative_altitude_m": 3.0,
    "mode": "GUIDED",
    "armed": true,
    "errors": [],
    "trajectory": [{"lat": 41.3878, "lon": 2.1689, "alt": 3.0}]
  }]
}
```

Se admiten las identidades registradas y `rover`. `position`, `plan`, `progress`,
las medidas, `mode` y `armed` pueden ser `null`: desconocido no significa cero,
aterrizado ni desarmado. `armed: false` expresa DISARM **declarado por la fuente**.
LAND y RTL se expresan como modo; GUIDED no acredita una autorización local.
El hash es SHA-256 del artefacto de plan que conserve el productor; SafeFlight
comprueba su formato, no acredita la ejecución ni la autenticidad del plan.

Timestamps ISO 8601 con zona; un vehículo puede incluir su propio `timestamp`
anterior o igual al snapshot. Se rechazan datos no finitos, progreso incoherente,
identidades duplicadas, snapshots repetidos o anteriores y el regreso a una
ejecución reemplazada. El cambio de ejecución requiere un timestamp posterior.
La carga es atómica. No se proporciona autenticación criptográfica de la fuente.

`external_view()` devuelve `source=EXTERNAL_READ_ONLY`,
`authenticated_live_telemetry=false`, `age_s` y `stale` tras cinco segundos.
La UI identifica el estado como **TFG EXTERNO**, usa trazados grises y marca
estados antiguos. La telemetría real y la autorización local se mantienen
separadas en `view()`, que también expone posición, medidas, progreso, errores,
UUID de conexión y timestamp de exportación del estado local.

El productor y el consumidor deben acordar identidad, reloj, semántica de estado,
marco de altitudes y hashes antes de conectar repositorios. El contrato no
habilita ejecución remota; esa ampliación requiere revisar autorización de extremo
a extremo. No se ha modificado el repositorio del TFG.
