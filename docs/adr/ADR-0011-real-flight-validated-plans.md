# ADR-0011: Vuelo real solo con planes validados en SITL

**Estado:** Propuesta (diseño, sin implementar) · **Fecha:** 2026-12-14

> 15/12/2026: la subida, la relectura (`mission_upload.py`) y el arranque en AUTO están hechos **solo para
> el simulador**: `CommandGuard` la rechaza en una sesión con hardware. El resto de esta
> propuesta, incluida la sesión real, sigue sin implementar.
>
> Después, el mismo día, se permitió **guardar** la misión en el dron real (no arrancarla). Solo con
> los motores parados, si esos mismos ítems y ese fichero ya volaron enteros en AUTO en el
> simulador (`flown_plans.py`) y si la ruta cabe en la valla guardada en el dron con 2 m de
> margen (`fence.py`). La misión que había se copia antes en `replaced_missions`. El registro
> del vuelo es un fichero local **sin firma**: evita errores, no una falsificación. Es más
> sencillo que el recibo HMAC que pide esta propuesta. Una vez guardada, el piloto puede
> lanzarla desde el mando poniendo AUTO.
>
> 29/12/2026: SafeFlight también puede **arrancarla** con «Volar la misión». Justo antes repite
> las comprobaciones de la subida, las del dron (`physical_checks.py`), que la misión guardada sea
> la misma y que el dron esté a menos de 5 m de donde despega el plan, y pide la confirmación del
> piloto cada vez. `CommandGuard` solo deja salir AUTO mientras dura ese arranque. Probado en
> SITL conectado como si fuera el dron real; con el dron real todavía no.

## Contexto
SafeFlight Desktop importa y valida `.plan` de QGroundControl, pero con el dron real solo
puede monitorizar:

* `CommandGuard.authorize_simulation()` solo abre sesión con un simulador verificado
  (`simulation_provenance`) y exige `FS_GCS_ENABLE` activo.
* `CommandGuard` solo deja pasar `MISSION_COUNT` / `MISSION_ITEM_INT` hacia un simulador
  verificado; con hardware quedan bloqueados en el enlace.
* En SITL el vuelo se hace por puntos GUIDED desde el PC: si cae el PC, se para la ruta.

Ya existe la pieza que liga una misión a su ejecución simulada:

* El ejecutor SITL de Agentic_Drone_Mission_Control escribe `result.json`
  (`safeflight.sitl-result` v1) con `source_plan_sha256` y `result.receipt.json`
  (HMAC-SHA256, solo para REAL_SITL).
* `mission/sitl_result.py` comprueba plan, vehículo y evidencias, y `safety/sitl_trust.py`
  verifica el recibo. Hoy el resultado es solo informativo y no llega a `CommandGuard`.

Dron de la EETAC (parámetros exportados el 14/12, ArduCopter 4.6.3): SYSID 1, quad X,
`FS_THR_ENABLE=1` (RTL), `FS_GCS_ENABLE=0`, `RTL_ALT=700`, `WPNAV_SPEED=1000`,
`FENCE_ENABLE=1` (10 m / 300 m), `BATT_MONITOR=0`.

Vías del MAVLink entre el dron y el PC, con el PC en el punto de acceso del MK32
(prueba en tierra del 15/12, sin hélices y sin armar):

| Vía | Dron → PC | PC → dron |
|---|---|---|
| Reenvío del QGC del mando a `IP_del_PC:14550` | Sí | No: el PC no recibe parámetros ni misión |
| Directa a la unidad de tierra, UDP `192.168.144.12:19856` (manual del MK32, 4.6) | Sí | Sí: el dron devuelve sus parámetros |

En el QGC 4.2.3 original el reenvío solo copia lo que llega del vehículo; lo que entra por
ese enlace no se envía al dron. El QGC del mando es una versión de SIYI (4.2.3.3).

## Problema
Permitir que SafeFlight Desktop ejecute en el dron real un `.plan` importado sin abrir la
puerta a planes no probados ni depender del PC durante el vuelo.

## Alternativas
1. Mantener solo monitorización (no se puede usar en real el `.plan` generado).
2. Sesión real con cualquier `.plan` que pase la validación estática.
3. Sesión real solo con planes cuyo resultado SITL completado y verificado coincida con
   el SHA-256 del `.plan`, subidos como misión AUTO.

## Decisión propuesta
Alternativa 3.

### Requisito de validación
* El `.plan` importado debe tener un `result.json` con:
  * `source_plan_sha256` igual al SHA-256 del fichero importado;
  * ejecución `completed`, veredicto `pass`;
  * recibo HMAC válido (`sitl_trust`), no sintético;
  * tipo de vehículo compatible (copter).
* Cualquier cambio en el `.plan`, aunque sea de un byte, invalida el resultado y obliga a
  repetir el SITL.
* La carpeta `planes_validados/` es solo comodidad para encontrar plan y resultado
  juntos; **no** es la prueba. La prueba es el hash más el recibo.

### Sesión real
Nuevo `CommandGuard.authorize_real_mission()`, separado de `authorize_simulation()`:
* Lista de comprobación física firmada en el diálogo (sin hélices en pruebas en tierra,
  zona despejada, red del DroneLab por encima de `RTL_ALT`, piloto con el mando en mano).
* SYSID escrito por el operador igual al del vehículo conectado.
* Telemetría vigente, GPS con fijo 3D, EKF sano, pre-arm correcto, desarmado.
* Parámetros mínimos leídos del vehículo antes de autorizar:
  * `FS_THR_ENABLE` ≠ 0 (pérdida de radio → RTL);
  * `FENCE_ENABLE` = 1;
  * `BATT_MONITOR` ≠ 0 y failsafe de batería configurado;
  * altitud máxima del plan ≤ `FENCE_ALT_MAX`.
* `FS_GCS_ENABLE` **no** se exige en real: si cae solo el PC el dron sigue la ruta (ver
  política de enlace).
* Duración limitada y revocable; una sola misión por sesión, ligada a su SHA-256.

### Subida como misión AUTO
* Nuevo permiso `MISSION_UPLOAD` en `CommandGuard`: solo deja pasar `MISSION_COUNT`,
  `MISSION_ITEM_INT` y `MISSION_CLEAR_ALL` de la misión autorizada (mismo número de
  ítems, mismas coordenadas, mismo destino SYSID/COMPID).
* Tras subir, se relee la misión del autopiloto (`MISSION_REQUEST_LIST`) y se compara
  ítem a ítem con el plan. Si no coincide, no se permite arrancar.
* Arranque: ARM + modo AUTO (+ `MISSION_START`). El resto lo vuela el autopiloto.

### Política de pérdida de enlace
| Situación | Quién actúa | Resultado |
|---|---|---|
| Se pierde la radio del mando | Autopiloto (`FS_THR`) | RTL |
| Cae solo el PC / SafeFlight | Nadie | El dron sigue la misión AUTO |
| El piloto quiere tomar el control | Piloto | Interruptor de modo a Loiter |
| Batería baja / crítica | Autopiloto (`BATT_FS_*`) | RTL / Land |

SafeFlight sigue sin enviar órdenes automáticas (sin LAND/RTL propios), como ya dice
`command_guard.py`.

## Justificación
* Reutiliza el contrato `safeflight.sitl-result` y el recibo HMAC que ya existen: no se
  inventa otra prueba.
* Atar la autorización al hash impide volar un plan editado después del SITL.
* La misión AUTO no depende del PC; el mando y los failsafes del autopiloto quedan como
  red de seguridad.

## Consecuencias
* Cambia una política de seguridad (hasta ahora "solo simulador verificado"): necesita
  aprobación explícita antes de implementar.
* Código nuevo: `authorize_real_mission`, permiso `MISSION_UPLOAD`, uploader con
  relectura, lectura de parámetros previa a la sesión, diálogo de lista física.
* Pruebas: unitarias del guard (plan sin resultado, hash distinto, recibo inválido,
  sintético, parámetros que faltan) y prueba completa en SITL antes de cualquier uso real.
* Orden de puesta en marcha con el dron real:
  1. Comunicación en los dos sentidos por el MK32, leyendo un parámetro sin cambiar nada.
  2. `BATT_MONITOR` y failsafe de batería configurados y comprobados con multímetro.
  3. Subida y relectura de misión sin armar.
  4. Primer vuelo en el DroneLab con piloto y misión corta.

## Limitaciones
* Un recibo HMAC prueba quién firmó el resultado, no que Gazebo/ArduPilot volaran la
  misión; cualquiera con la clave puede firmar.
* SITL no reproduce viento, vibraciones ni el GPS real: un plan validado en SITL no queda
  validado para vuelo físico.
* La misión no se puede subir por el reenvío del QGC del mando. Hace falta una vía en los dos
  sentidos: la conexión directa a la unidad de tierra, comprobada con la lectura de
  parámetros. Falta comprobar la subida y relectura de una misión.
