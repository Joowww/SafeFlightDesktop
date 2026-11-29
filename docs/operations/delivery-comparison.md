# Comparación y procedencia de la entrega

La rama validada `feature/desktop-multidrone-stabilization` termina en
`5b7f442ee0aedf6bb5cbfa34a28058125740ed70`; su último cambio de aplicación es
`de954f0`. El candidato neutral inicial es `47099b08fc3f139018a060f0484ebbeffc389e2f`.

La comparación de árboles Git muestra 341 archivos comunes con **contenido
idéntico**, incluidos aplicación, modelos, UI, dependencias, build y tests.
No hay una arquitectura alternativa ni una nueva implementación multidrón.

Diferencias iniciales:

| Diferencia | Motivo y conservación |
|---|---|
| Cinco diagnósticos fuera del árbol neutral | Contienen metadatos del entorno; sus originales y hashes siguen en el archivo privado |
| `ARCHIVED-EVIDENCE.md` añadido | Explica el archivo separado de originales |
| `source-inventory.json` añadido | Inventario de procedencia y SHA-256 de la revisión original |
| `android/gradlew`: 100755 frente a 100644 | Mismo blob `23d15a9367071145e9c79bb4ddf879d1fbe78b5d`; se recupera el bit ejecutable en un commit posterior |

Diagnósticos archivados, sin editar:

- `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/console.txt`
- `docs/evaluation/multidrone-windows-e2e/attempts-summary.json`
- `docs/evaluation/multidrone-windows-e2e/regressions.xml`
- `docs/evaluation/multidrone/self-check.json`
- `docs/evaluation/multidrone/tests.xml`

El candidato tiene un historial independiente. Los hashes de los commits originales
no pasan a ser sus ancestros: se conservan como procedencia en el inventario y en
el bundle privado completo. No se ha reescrito ese historial ni se debe presentar
la nueva raíz como si fuera una continuación por ascendencia Git.

La consolidación conserva `47099b0` como ancestro y añade únicamente documentación,
restricciones de dependencias Windows, un smoke de GUI sin MAVLink, el permiso
anterior y organización de metadatos. El inventario original se mueve, con el mismo
contenido, a `provenance/initial-source-inventory.json`; los ZIP nuevos reciben un
inventario correspondiente a su propia revisión. Los archivos de aplicación y las
evidencias de vuelo no cambian.

Los informes de copia, comparación, instalación, tests, build, smokes y auditoría
se entregan fuera del repositorio en la carpeta de validación. El ZIP original,
el Git inicial y el historial privado se conservan aparte de los artefactos nuevos.
Publicar requiere escoger el destino y autorizarlo; el candidato no tiene remoto.
