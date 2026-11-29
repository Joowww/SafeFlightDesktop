# Demostración de fotografías virtuales — 29/11/2026

Código de ejecución: `92af0b11a95f9a501169b7531c0051674f132d39`, rama local `feature/virtual-nadir-camera`, basada en la main publicada `cd8278789fed2a91ad240af3ef6535a01f58d204`. El commit posterior incorpora documentación y estas evidencias; no altera el renderizador.

## Resultado

- Linux: **75/75 tests**, incluidos ocho con el motor externo original y WMS HTTP local (cuatro yaw cardinales, signos de roll/pitch, XML de error y deadline real). Otros 67 son referencias analíticas o pruebas unitarias con dobles explícitos de proceso; no se cuentan como renderizados reales.
- Windows: **451 correctos, cero fallos, nueve omitidos**, sobre el checkout del mismo runtime: un RTSP sin servidor y ocho pruebas del motor externo opcional, no instalado en ese entorno. Los ocho casos externos sí se ejecutaron en Linux.
- Motor original fijado por commit y SHA-256, sin copiar código del autor a este repositorio. El WMS real del IGN devolvió dos fotografías; los dos vehículos tienen poses, conexiones y SYSID distintos.
- Replay: dos capturas desde un archivo fijado por SHA-256, conservando timestamps originales y `recorded_source_kind=SYNTHETIC`. Verificar bytes no demuestra un vuelo ni autentica al autor del registro.

| Escenario | Vehículo | SYSID | Origen de pose | Imagen | Tiempo de proceso (s) |
| --- | --- | --- | --- | --- | --- |
| grid | drone_01 | 1 | SYNTHETIC | VIRTUAL_SYNTHETIC_GRID | 1.302 |
| grid | drone_02 | 2 | SYNTHETIC | VIRTUAL_SYNTHETIC_GRID | 1.370 |
| orthophoto | drone_01 | 1 | SYNTHETIC | VIRTUAL_ORTHOPHOTO | 1.277 |
| orthophoto | drone_02 | 2 | SYNTHETIC | VIRTUAL_ORTHOPHOTO | 1.130 |
| replay | drone_01 | 1 | REPLAY | VIRTUAL_SYNTHETIC_GRID | 1.134 |
| replay | drone_02 | 2 | REPLAY | VIRTUAL_SYNTHETIC_GRID | 1.113 |

Los tiempos son seis observaciones de extremo a extremo del proceso de captura, incluyen arranque/render/red según el escenario y no estiman rendimiento general ni separan coste WMS. No son métricas de vuelo.

## Abrir las capturas

- [Galería ortofoto IGN](orthophoto/gallery.html): dos imágenes virtuales con atribución visible y enlaces a metadatos.
- [Galería de cuadrícula sintética](grid/gallery.html).
- [Galería de replay de datos sintéticos](replay/gallery.html).
- [Informe estructurado y hashes por captura](evaluation.json).
- [Comprobación GetCapabilities del IGN](ign-capabilities-check.json), con hash del XML original conservado fuera de Git.
- [Entorno aislado usado](renderer-environment.txt).
- [Instalación y reproducción](../../VIRTUAL_NADIR_CAMERA.md).

Cada PNG mantiene sus bytes y tiene un sidecar JSON con identidad, pose, tiempo observado, tiempo de petición/render, parámetros ópticos, huella EPSG:4326/EPSG:3857, escala Mercator, altura AGL original y parámetro de compatibilidad del motor, procedencia, hash y atribución. No es un GeoTIFF ni una fotografía de cámara física.

### drone_01 — imagen virtual de ortofoto

![Imagen virtual drone_01](orthophoto/drone_01/d546b69236b44d2a8b9dcaeb2101ccf4/image.png)

Obra derivada del servicio PNOA máxima actualidad — CC BY 4.0 scne.es; fecha de adquisición no consultada. [Condiciones IGN](https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf). Pose del vehículo sintética.

[Metadatos de esta captura](orthophoto/drone_01/d546b69236b44d2a8b9dcaeb2101ccf4/metadata.json) · SHA-256 `4f3ecea1d9c6e25b1754be3f22c60c55f90c999d7e83a35de54535caa49e40a2`.

### drone_02 — imagen virtual de ortofoto

![Imagen virtual drone_02](orthophoto/drone_02/66e5c1df520840c38231ceae2522fb95/image.png)

Obra derivada del servicio PNOA máxima actualidad — CC BY 4.0 scne.es; fecha de adquisición no consultada. [Condiciones IGN](https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf). Pose del vehículo sintética.

[Metadatos de esta captura](orthophoto/drone_02/66e5c1df520840c38231ceae2522fb95/metadata.json) · SHA-256 `937bf39742e036518c7cd9dfe48224ffc45c40e596edab71b0db5b895d18da61`.

## Límites y pendientes

Suelo plano y montaje fijo nadir. No hay DEM, oclusión, calibración de lente, validación fotogramétrica, medidas de cultivo ni generación de misiones agrícolas. La escala local de Mercator es una aproximación esférica explícita para una huella acotada, no una calibración geodésica. Los TODO de orientación del autor no se modifican ni se declaran resueltos globalmente por estos controles.

La galería es HTML local. No se añadió un panel de fotografías a la vista Flet de flota ni se recompiló un EXE con cámaras: el EXE publicado corresponde a cd82787. No se conecta SITL ni hardware, no hay comandos MAVLink y esta rama no se ha publicado ni fusionado. Para conexión futura se necesita productor de snapshots de solo lectura, UUID de conexión, reloj, montaje/pose y una fuente AGL verificable; relativa HOME no basta.

La primera ejecución de preparación falló al resolver el symlink del Python del venv, que eliminaba su contexto aislado. Se corrigió preservando la ruta del intérprete y se añadió regresión. Se conservan los resultados fallidos fuera de Git. Las evidencias históricas de vuelos y de la consolidación anterior permanecen intactas.

