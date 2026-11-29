# Intercambio de estado con Agentic_Drone_Mission_Control

Alcance: supervisión y visualización. Hermes y LangGraph siguen perteneciendo al
productor; SafeFlight no duplica el planificador. Este contrato no otorga autoridad
para armar, despegar, navegar, cambiar modo, escribir parámetros o emitir MAVLink.

## Mensaje que admite SafeFlight actualmente

Un archivo JSON completo `safeflight.supervisor-view/2`, leído bajo petición por
`SupervisorFleetAdapter.ingest()`. El productor debe escribir a un archivo temporal
y renombrarlo atómicamente. No hay bus de eventos ni ejecución remota habilitados.

| Campo | Semántica acordada |
|---|---|
| `schema` | `safeflight.supervisor-view/2`; versión 1 solo para compatibilidad visual |
| `run_id` | Identificador inmutable de ejecución; distinto para cada nueva misión |
| `timestamp` | ISO 8601 con zona, preferiblemente UTC `Z`; posterior al snapshot anterior |
| `vehicles[].vehicle_id` | Identidad lógica registrada: `drone_01`, `drone_02`, o `rover` |
| `vehicles[].timestamp` | Opcional, fecha de la observación del vehículo; no posterior al snapshot |
| `state` | Estado declarado por el supervisor, separado de la autorización local |
| `plan.id`, `plan.sha256` | Identificador y SHA-256 hexadecimal minúsculo de los bytes del artefacto de plan, sin normalización implícita |
| `progress` | `waypoint_index` = puntos completados, de 0 a `waypoint_count`; `finished=true` exige igualdad |
| `position` | `lat`, `lon` WGS84 en grados; `alt`, si existe, en metros relativos a HOME |
| `relative_altitude_m` | Metros sobre HOME del vehículo; nunca intercambiar silenciosamente por altitud MSL o terreno |
| `horizontal_speed_mps` | Módulo horizontal en m/s, no velocidad 3D |
| `vertical_up_mps` | m/s positivos hacia arriba; convertir `vz` NED antes de publicar |
| `mode`, `armed` | GUIDED/LAND/RTL y armado declarados por la fuente; `false` expresa DISARM declarado |
| `errors` | Lista de mensajes de error; no contiene instrucciones ejecutables |
| `trajectory` | Puntos de visualización `lat`, `lon`, `alt`, en el mismo marco |

Las medidas desconocidas, plan, posición, progreso, modo y armado pueden ser
`null`; desconocido no significa cero ni DISARM. El vínculo MAVLink
SYSID/COMPID/transporte lo valida el registro local de SafeFlight. Una identidad
externa nunca sustituye ese vínculo ni renueva una autorización.

```json
{
  "schema": "safeflight.supervisor-view/2",
  "run_id": "laboratory-01",
  "timestamp": "2026-11-27T12:00:00Z",
  "vehicles": [{
    "vehicle_id": "drone_01", "state": "NAVIGATING",
    "plan": {"id": "route-a", "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    "progress": {"waypoint_index": 1, "waypoint_count": 3, "finished": false},
    "position": {"lat": 41.3877, "lon": 2.1689, "alt": 3.0},
    "relative_altitude_m": 3.0, "horizontal_speed_mps": 1.0,
    "vertical_up_mps": 0.0, "mode": "GUIDED", "armed": true,
    "errors": [], "trajectory": []
  }]
}
```

La carga es atómica y rechaza identidades duplicadas, medidas inválidas, progreso
incoherente, tiempos anteriores/repetidos y regreso a una ejecución reemplazada.
Los datos externos se muestran como `EXTERNAL_READ_ONLY`, con edad y estado
antiguo tras cinco segundos. No constituyen telemetría MAVLink autenticada.
El hash se comprueba en formato; no prueba por sí mismo ejecución ni procedencia.

## Eventos que debe conservar el productor

Para correlación proponemos `schema=safeflight.supervisor-event/1`, con
`event_id` único, `run_id`, `vehicle_id`, `sequence` monotónico por ejecución,
`timestamp` UTC, `type`, `plan` opcional y `payload`. Tipos iniciales:
`PLAN_ASSOCIATED`, `VEHICLE_STATE`, `WAYPOINT_REACHED`, `ROUTE_COMPLETED`,
`MODE_CHANGED`, `ARM_STATE_CHANGED`, `LINK_STATUS` y `ERROR`.
La recepción registra además su hora local, sin sustituir la hora del evento.

**Esta envoltura de eventos es una propuesta para acordar entre repositorios.**
El adaptador actual no la consume: el productor debe proyectar sus eventos al
snapshot versión 2 anterior. Deben acordarse retención, duplicados, orden y
reconexión antes de añadir un consumidor de eventos. No se han activado rutas de
comandos. El repositorio Agentic_Drone_Mission_Control no se modifica.
