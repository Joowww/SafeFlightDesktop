# Prueba: MAVLink entre el MK32 y el PC (sin volar)

Objetivo: comprobar si el PC recibe del dron y también puede preguntarle, conectándose
directamente a la unidad de tierra del mando. **Sin hélices, sin armar.**

Camino: PC → Wi-Fi del mando → unidad de tierra (`192.168.144.12:19856`) → radio SIYI → dron

Es el método del manual del MK32 (v1.5, apartado 4.6, págs. 96-99). Según su registro de
cambios, el firmware **HD-Ground** tiene que ser **0.2.4** o superior para usar UDP por el
punto de acceso, y **0.2.6** o superior para Mission Planner.

## Resultado del 15/12 por la tarde: funciona en los dos sentidos
- QGC 5.1.5 en el PC, enlace UDP con puerto `19856` y servidor `192.168.144.12:19856`.
- Aparece el dron (ArduCopter 4.6.3, CubeOrange, QUAD/X) y se carga la lista de parámetros,
  así que el dron responde a las peticiones del PC.
- Versiones del mando: RC 0.1.6, AU 5.2.8, RC FPV 0.2.6, AU FPV 0.2.2.
- Esta prueba no armó ni cambió ningún parámetro; después se activó y calibró la lectura
  de batería. La subida de una misión queda por hacer.
- Lectura desde WSL con pymavlink (18:02): parámetros, 14,98 V y 1,92 A, desarmado, sin
  misión y con 5 elementos de valla. SafeFlight puede usar esta vía con `udp_connect`.

## Resultados del 15/12 de madrugada
- Con el reenvío del QGC del mando a `192.168.43.5:14550`, el PC recibe la telemetría pero
  no los parámetros ni la misión.
- El PC hace ping a `192.168.144.12` y a `192.168.144.11`.
- El enlace directo con QGC se abrió pero no apareció el dron. No se comprobó si la
  dirección del servidor quedó guardada ni la versión de HD-Ground.

## Preparación
1. Hélices quitadas. El XT60 que alimenta el módulo SIYI, enchufado.
2. Encender el dron y después el mando. Esperar al LED verde.
3. App SIYI TX: en DATALINK, `UDP` / `PIX` / `57600`. Apuntar la versión de HD-Ground.
4. QGC del mando: Application Settings → MAVLink → desmarcar «Enable MAVLink forwarding».
   Después cerrar QGC del todo.
5. Activar el punto de acceso del mando (2,4 GHz) y conectar el PC.

## Prueba 1: QGroundControl en el PC
1. Application Settings → Comm Links → SIYI → lápiz (o Add, tipo UDP).
2. Port: `19856`.
3. Server Addresses: escribir `192.168.144.12:19856` y pulsar **Add Server**. La dirección
   tiene que quedar en la lista, con un botón Remove al lado.
4. Guardar y Connect.

Correcto: aparece el dron y se cargan los parámetros sin error.

## Prueba 2: lectura de un parámetro
Cerrar antes el QGC del PC. Solo pregunta el valor de `BATT_MONITOR`; no cambia nada. Usa
el identificador 254 para no coincidir con el 255 de los QGC.

```bash
cd /home/joelm/TFG/SafeFlightApp && .venv/bin/python -c "
import sys,time
from pymavlink import mavutil
m=mavutil.mavlink_connection('udpout:'+sys.argv[1],source_system=254)
hb=pv=None;t=time.time()
while time.time()-t<15 and not pv:
    m.mav.heartbeat_send(6,8,0,0,0)
    m.mav.param_request_read_send(1,1,b'BATT_MONITOR',-1)
    e=time.time()+1
    while time.time()<e:
        try: r=m.recv_match(blocking=True,timeout=0.3)
        except OSError: r=None
        if r and r.get_type()=='HEARTBEAT' and r.get_srcSystem()==1: hb=r
        if r and r.get_type()=='PARAM_VALUE' and r.param_id=='BATT_MONITOR': pv=r
print('DRON -> PC:','SI' if hb else 'NO')
print('PC -> DRON:','SI, BATT_MONITOR =%g'%pv.param_value if pv else 'NO')
" 192.168.144.12:19856
```

| Resultado | Significado |
|---|---|
| SI / SI | Comunicación en los dos sentidos |
| SI / NO | Llega telemetría, pero no hay respuesta a la petición |
| NO / NO | La unidad de tierra no entrega el MAVLink al PC |

## Prueba 3: SafeFlight, solo lectura
Cerrar antes el QGC del PC.

1. Abrir la app:
   `cd /home/joelm/TFG/SafeFlightApp && .venv/bin/python scripts/fleet_ui.py --web`
   y entrar en `http://localhost:15980`.
2. ☰ → dron 1 → Tipo: **Dron real · mando MK32**. La dirección se rellena sola
   (`udpout:192.168.144.12:19856`). SYSID: 1.
3. **Conectar** (el botón del dron, no «Conectar todos»).
4. Mirar batería, voltaje, modo y GPS. **No autorizar ninguna sesión de control.**

Sin autorizar, la app solo envía su señal de presencia y peticiones de lectura. Medido el
15/12 con un dron simulado detrás de una radio falsa: HEARTBEAT, PARAM_REQUEST_LIST,
PARAM_REQUEST_READ, REQUEST_DATA_STREAM (4 Hz) y REQUEST_MESSAGE; armar y cambiar un
parámetro quedaron bloqueados.

**Resultado del 15/12 (18:39-18:41): funciona con el dron real.** 105 s conectado, último
heartbeat siempre por debajo de 1 s, desarmado, LOITER, sin GPS (interior) y sin autorizar
control. Batería: 14,8 V en la app y 14,85 V en el comprobador; ≈14-15 % por voltaje y 63 %
según el dron.

En el dron hay otro componente que también envía HEARTBEAT y DroneKit lo mezclaba con el del
autopiloto. Reproducido con un simulador armado: la app lo veía armado en 21 de 100 lecturas;
con la corrección (solo el componente 1), en 100 de 100. La corrección está por ver con el
dron real.

## Después
- Si la prueba 2 da SI / SI, repetirla con el QGC del mando abierto, para saber si admite
  los dos a la vez.
- Al acabar: desconectar la batería del dron y apagar el mando.
