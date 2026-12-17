# Dock Flotante

Lanzador de aplicaciones flotante y siempre visible. Es un orbe que se despliega en un menú y crece según la cantidad de aplicaciones que agregues. Cuando se llena una fila, sigue en la siguiente.

## Cómo usarlo

| Acción | Resultado |
|---|---|
| Clic en el orbe | Abre o cierra el menú |
| Arrastrar el orbe | Mueve el dock (la posición se guarda) |
| Soltar archivos sobre el dock | Los agrega (.exe, .lnk, carpetas, documentos) |
| Botón **+** | Agrega aplicaciones eligiendo el ejecutable |
| Clic en un icono | Abre la aplicación |
| Clic derecho en un icono | Abrir, ejecutar como administrador, ver ubicación (y ubicación del destino en accesos directos), renombrar, icono, reordenar, quitar y **Propiedades** de Windows |
| Clic derecho en el orbe | Iconos por fila, contraer al abrir, iniciar con Windows, salir |
| Esc | Contrae el menú |

El menú se abre hacia la derecha o la izquierda, y hacia arriba o abajo, según el espacio libre en la pantalla.

## Instalación (Windows)

1. Instala Python 3.9 o superior desde python.org y marca la opción **"Add python.exe to PATH"**.
2. Haz doble clic en **iniciar.bat**. La primera vez instala PySide6 automáticamente.

### Crear un .exe independiente
Haz doble clic en **crear_exe.bat**. Generará `dist\DockFlotante.exe`, que puedes copiar a cualquier lugar. Después activa "Iniciar con Windows" desde el menú del orbe.

## macOS / Linux
```
pip install -r requirements.txt
python3 dock_flotante.py
```

## Categorías
Todas las aplicaciones se guardan en categorías (Juegos, Trabajo, Diseño…). Al hacer clic en el orbe, las categorías aparecen en una columna **debajo del orbe**. Cada una tiene el mismo icono de cuatro cuadrados, pero con su propio color. Al final de la columna hay un botón **+** para crear una categoría nueva. Si no caben abajo, aparecen arriba.

Al hacer clic en una categoría, se abre a su costado un **sub-dock** con los iconos de sus apps, que crece según cuántas tenga.

- **Crear:** botón **+** de la columna, o clic derecho en el orbe > *Nueva categoría…*. Se abre una ventana para escribir el nombre y elegir el color.
- **Color:** clic derecho en la categoría > *Color* (paleta o *Personalizado…*), o *Editar nombre y color…*.
- **Agregar apps:**
  - suéltalas sobre una categoría (se ilumina con su color) o dentro de su sub-dock;
  - usa el **+** del sub-dock;
  - si las sueltas sobre el orbe, el dock te pregunta en qué categoría guardarlas (o puedes crear una nueva ahí mismo).
- **Mover una app:** clic derecho en la app > *Mover a categoría*.
- **Eliminar una categoría:** puedes mover sus apps a otra categoría o borrarlas junto con ella.
- Las apps que tenías sin categoría en versiones anteriores pasan a la categoría **General**.

Las ventanas del dock (nueva categoría, avisos, preguntas, selector de color) usan el tema de Windows: claro u oscuro, con tu color de énfasis. Además, siempre aparecen por encima de las demás aplicaciones.

## Dirección de los menús
Desde el **clic derecho en el orbe** puedes elegir:
- **Dirección de las categorías:** Automática (abajo, o arriba si no caben), Abajo, Arriba, Derecha o Izquierda.
- **Dirección de los sub-menús:** siempre perpendicular a las categorías, para no tapar a las demás. Si las categorías van hacia abajo o hacia arriba, el sub-menú se abre a la derecha o a la izquierda; si van hacia los lados, se abre hacia abajo o hacia arriba. En *Automática* elige el lado con espacio libre en la pantalla.

El primer icono del sub-menú siempre queda junto a la categoría. La elección se guarda y se aplica de inmediato.

## Animación
Al abrir el dock, las categorías salen del orbe una tras otra, deslizándose a su lugar mientras aparecen. Al abrir una categoría, sus iconos entran en cascada desde el lado por el que se abre el sub-menú. Al cerrar, las categorías vuelven al orbe.

## Iconos
Al agregar un archivo, su icono original se guarda como `.ico` multi-tamaño (16 a 256 px) en la carpeta `icons` de la configuración. Así se conserva aunque el programa se actualice o se mueva. Desde **clic derecho > Icono** puedes:
- cambiarlo por una imagen o por el icono de otro `.exe`, `.dll` o `.lnk`;
- restaurar el original;
- volver a leer el icono del archivo;
- exportar el `.ico` a donde quieras.

## Juegos de Steam
Los accesos directos de Steam son archivos `.url` y no `.exe`. El dock lee el icono indicado en el acceso directo. Si ese archivo no existe, lo busca en la caché de Steam (`appcache\librarycache`). También puedes arrastrar un juego directamente desde tu biblioteca de Steam: el dock crea el acceso directo con el nombre del juego.

## Importar juegos de Steam
**Clic derecho en el orbe > Importar juegos de Steam…** busca los juegos instalados en `C:\Program Files (x86)\Steam\steamapps\common` y en tus otras bibliotecas de Steam (otros discos).

- Toma el nombre real de cada juego desde los archivos de Steam (`appmanifest_*.acf`) e ignora herramientas como los *Steamworks Common Redistributables*.
- Muestra una lista con casillas para elegir qué juegos agregar y en qué categoría guardarlos. Por defecto crea la categoría **Steam**.
- Los juegos se abren a través de Steam (`steam://rungameid/…`), así que los logros, la nube y el overlay funcionan.
- El icono sale del `.exe` del juego, que es más nítido; si no lo encuentra, de la caché de Steam.
- Los juegos que ya están en el dock no se vuelven a ofrecer. Puedes repetir la importación cuando instales juegos nuevos.
- Si Steam no se encuentra automáticamente, te pide elegir la carpeta (sirve la de Steam, `steamapps` o `steamapps\common`).

## Pantalla completa (Windows)
El dock se oculta solo cuando la ventana activa está en pantalla completa en el mismo monitor (juegos, videos, presentaciones, F11 en el navegador). Vuelve a aparecer al salir de ella. También funciona con el modo **ventana sin bordes** de los juegos. Las ventanas maximizadas normales no lo ocultan. Puedes desactivarlo en **clic derecho en el orbe > Ocultar sobre apps en pantalla completa**.

Para detectarlo combina dos métodos:
- revisa cada medio segundo si la ventana activa cubre todo el monitor;
- escucha el aviso que Windows envía cuando se abre una app en pantalla completa (el mismo que usa la barra de tareas).

Si alguna app no lo oculta, usa **clic derecho en el orbe > Diagnóstico de pantalla completa (30 s)**, abre la app y envía el archivo de texto que aparece al terminar. Los errores internos se guardan en `errores.log`, en la carpeta de configuración.

## Configuración
La lista de apps y la posición se guardan en un archivo JSON:
- Windows: `%LOCALAPPDATA%\DockFlotante\DockFlotante\config.json`
- macOS: `~/Library/Preferences/DockFlotante/DockFlotante/config.json`
- Linux: `~/.config/DockFlotante/DockFlotante/config.json`
