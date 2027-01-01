# BrainOrder

**BrainOrder by @BRAINWASHERDJ** · © 2026 @BRAINWASHERDJ. Todos los derechos reservados ([LICENSE](LICENSE)).

App de escritorio para **macOS y Windows** que mantiene sincronizadas tus playlists (Spotify, Deezer, Apple Music, SoundCloud, Tidal…) con tu música descargada y con tus programas de DJ (Rekordbox, Traktor, Serato, Engine DJ y cualquiera que lea M3U).

- Compara tus playlists de Spotify (y tus Me gusta) con los archivos de tu computador y te dice qué te falta y a qué carpeta va.
- **Organizar** mueve las descargas a la carpeta de su playlist, sin duplicar archivos, y replica las playlists en Rekordbox con el mismo orden de Spotify.
- **Unificar repetidos** limpia la carpeta: junta carpetas repetidas, aparta canciones repetidas en `_duplicados` y corrige las rutas en Rekordbox. Solo junta carpetas con música propia y sin subcarpetas (una carpeta que agrupa playlists, como «Brainwasher» con «Hard» y «Soft», no es una copia de «Brainwasher🚀»), y «X» y «X ADC» son carpetas distintas. Las carpetas con solo accesos directos salen como vacías (se borran los enlaces, nunca la música a la que apuntan). Una canción solo se aparta si es la MISMA grabación (duración ±4 s, la misma regla que «Recuperar»): dos versiones distintas, como un radio edit y la versión de álbum, se quedan las dos.
- **Vaciar _duplicados** (en el menú de la izquierda): revisa todas tus carpetas `_duplicados` y manda a la Papelera (se puede recuperar) solo lo que tiene otra copia en tu música y que ningún programa de DJ usa. Las que son única copia van a «Recuperar» y las que usa Rekordbox/Traktor/Serato/Engine se reparan antes en «Perdidas en Rekordbox»; esas nunca se borran.
- **🎯 Cues sobre la grilla** (en Grillas dudosas): cuando todos los hot cues de una canción caen corridos igual respecto a la grilla (pasa con los cues de Mixed In Key en MP3: cada programa cuenta distinto el arranque del archivo), BrainOrder los pone justo sobre su tiempo en Rekordbox (solo `djmdCue` y `contentCue`; la grilla no se toca), con Rekordbox cerrado, respaldo y **deshacer**. Si la canción tiene un solo cue a más de 25 ms de su tiempo («Un cue fuera»), también lo pone encima. Los cues que pasa desde Mixed In Key ya entran alineados.
- **BPM al doble o a la mitad** (en el menú de la izquierda): las canciones donde Rekordbox tiene el BPM al doble o a la mitad (comparado con Mixed In Key o con lo normal de su género) se corrigen **directo en Rekordbox con un botón**: con Rekordbox cerrado y respaldo de la librería y de los archivos de análisis, la grilla queda a la mitad (÷2, un tiempo sí y uno no desde el 1 del compás) o al doble (×2, un tiempo nuevo entre cada par) en el `.DAT` (PQTZ) y el `.EXT` (PQT2), y el BPM y el md5 de esos archivos en `master.db`. Tus cues, tags y key no cambian, y se puede **deshacer**.
- Links de **Spotify y Deezer** para cada canción que falta. Botones para copiarlos todos de una, por playlist. Si lo que baja el link de Deezer ya está en tu música (otra versión u otra duración que la de Spotify), la canción cuenta como tenida y no se te vuelve a dar el link (antes la bajabas y Organizar la mandaba a `_duplicados` una y otra vez).
- Informes en **Excel** por playlist o de todo lo que falta, `.txt` de faltantes dentro de cada carpeta y estadísticas.

📘 **[Manual de usuario y novedades por versión](docs/BrainOrder%20-%20Manual%20de%20usuario.docx)** (Word): todas las funciones explicadas paso a paso.

---

## Instalación

### Con el instalador (recomendado, no necesitas Python)
Descarga el instalador de la última versión en **[Releases](https://github.com/Brainwasher77/BrainOrder/releases/latest)**:

| Tu computador | Archivo |
|---|---|
| Mac con chip Apple (M1, M2, M3, M4…) | `BrainOrder-<versión>-Mac-AppleSilicon.dmg` |
| Mac con Intel | `BrainOrder-<versión>-Mac-Intel.dmg` |
| Windows 10 / 11 | `BrainOrder-<versión>-Windows.exe` |

Traen su propio Python y todos los componentes. Durante la instalación te pregunta **tus carpetas** (música organizada y descargas) y te guía paso a paso para crear la **app de Spotify** y pegar el **Client ID**; al final abre Spotify en el navegador para autorizar y queda todo listo.

- **Mac:** abre el `.dmg` y arrastra **BrainOrder** a **Aplicaciones**. La primera vez macOS dice que no puede verificarla (no está firmada con una cuenta de Apple de pago): toca **Listo**, ve a **Configuración del Sistema → Privacidad y seguridad** y toca **Abrir igualmente** (en macOS 14 o anterior también sirve clic derecho → Abrir). Al abrirse, el asistente de instalación te lleva por carpetas → programas de DJ → fuentes → Spotify (con botón **Conectar y probar**).
- **Windows:** abre el `.exe`. Si aparece «Windows protegió tu PC»: **Más información → Ejecutar de todas formas**. El instalador pregunta tus carpetas y el Client ID de Spotify (con botón para abrir el panel de Spotify y el Redirect URI listo para copiar). Al abrir BrainOrder ya está todo puesto: solo revisas y autorizas Spotify. Se instala solo para tu usuario (no pide administrador) con accesos en el Escritorio y el Menú Inicio.
- Si ya tenías BrainOrder instalada con el script, el instalador conserva tu configuración, historial y cachés.
- Los instaladores los arma GitHub Actions solo (`.github/workflows/instaladores.yml`, scripts en `empaquetar/`) cada vez que cambia `version.json` en `main`, y quedan en Releases.

### Con el script (si ya tienes Python 3.9+)
- **macOS:** `brew install python` si no lo tienes, y doble clic en **`Instalar BrainOrder.command`** (si macOS lo bloquea: clic derecho → Abrir).
- **Windows:** instala Python desde [python.org](https://www.python.org/downloads/) marcando **"Add python.exe to PATH"** (o `winget install Python.Python.3.12`) y doble clic en **`Instalar BrainOrder (Windows).bat`**.

El script copia la app a tu carpeta de datos y crea un entorno de Python propio (no toca tu Python del sistema). Después de instalar puedes borrar la carpeta descargada.

## Actualizaciones automáticas
- Cada vez que abres BrainOrder revisa si hay una versión nueva en este repositorio (`version.json`). Si la hay, la descarga en segundo plano y te ofrece **Reiniciar ahora**; si dices "Después", se instala sola la próxima vez que la abras.
- Para revisar en cualquier momento: **Configuración → General → Buscar actualizaciones**. Te dice si ya tienes la última o te ofrece reiniciar con la nueva.
- Si Python cambia en tu computador (por ejemplo después de `brew upgrade`), el lanzador rehace el entorno solo al abrir la app (solo en la instalación con script: la del instalador trae su propio Python).
- Si una versión nueva no llegara a arrancar, BrainOrder vuelve sola a la anterior y no reintenta esa versión.
- Si una versión nueva necesita componentes nuevos, se instalan solos al abrirla (con el instalador quedan en `componentes/` de la carpeta de datos). Si instalas un `.dmg`/`.exe` más nuevo que tu versión, su código reemplaza al anterior; si es más viejo, se sigue usando el actualizado.
- Solo hace falta volver a correr el instalador si cambias de computador.
- Antes de instalar una versión descargada se comprueba que el paquete viene de GitHub por HTTPS, que es BrainOrder completo, que es la versión anunciada (o más nueva) y que todo su código compila. Una descarga a medias, mezclada o dañada se descarta y se reintenta después.
- **Desde 2.60.0 solo se instalan versiones firmadas por @BRAINWASHERDJ** (`firma.json`, Ed25519): la lista de todos los archivos con su huella, firmada con una llave secreta que no está en GitHub. Si alguien lograra subir algo a este repositorio sin esa llave, BrainOrder no lo instala.

Para publicar una versión nueva: cambia `version` y `build` en `version.json` → `git add -A` → `python3 empaquetar/firmar.py <ruta a brainorder-firma-principal.key>` → `git add firma.json` → commit → push a `main`. `python3 empaquetar/firmar.py --revisar` comprueba que la firma cubre exactamente lo que se va a publicar. La llave secreta nunca se sube (`*.key` está en `.gitignore` y el script se niega a firmar si encuentra una).

## Conectar Spotify (una vez)
1. Entra a <https://developer.spotify.com/dashboard> con tu cuenta (Spotify exige que el dueño de la app sea **Premium**).
2. **Create app** → API: **Web API** → Redirect URI: `http://127.0.0.1:8888/callback` (exacto).
3. Copia el **Client ID** (no hace falta el Client Secret) y pégalo en BrainOrder → **Configuración → Conexiones** (Spotify → App de Spotify).
4. **Conectar Spotify** y autoriza en el navegador.

## Uso
La barra de la izquierda tiene siete secciones; dentro de cada una, sus pantallas son pestañas:

| Sección | Qué hay |
|---|---|
| **Inicio** | Cómo va tu música (una barra por playlist) y la lista de lo que sigue |
| **Música nueva** | Por descargar · Por organizar · Playlists nuevas · Sin playlist · Sugerencias · De otros |
| **Biblioteca** | Estadísticas · Datos incompletos · Sin Mixed In Key · Duplicados · Unificar repetidos · Juntar tu música · Vaciar _duplicados |
| **Rekordbox** | Cambios · Perdidas · Grillas dudosas · BPM por corregir |
| **USB** | Tus playlists en una memoria |
| **Actividad** | Notificaciones · Historial |
| **Configuración** | General (carpetas, links, actualizaciones) · Celular (código QR y cambios que llegaron) · Conexiones (Spotify, Deezer, programas de DJ) · Reglas |

Debajo están siempre tus playlists. Con **⌘K** (Ctrl K en Windows) vas a cualquier playlist, sección o acción escribiendo su nombre. En cada playlist, lo que se usa de vez en cuando está en **Más**.

| Botón | Qué hace |
|---|---|
| **⟳ (Tus playlists)** | Trae solo la lista de tus playlists, sin canciones (rápido). Las que cambiaron en Spotify desde que las analizaste se marcan con ●. |
| **Analizar** (en cada playlist) | Lee de Spotify solo esa playlist y la cruza con tus archivos. |
| **Analizar todo** | Lee todas tus playlists de una vez. Verde = la tienes, naranja = está en descargas, rojo = falta. |
| **Organizar** (general o en cada playlist) | Muestra cuántos archivos hay en descargas y se ilumina en cuanto llega uno. Lo que no coincide con ninguna playlist analizada lo puedes mover por subcarpeta (como carpeta de playlist) o a la carpeta que elijas. Mueve las descargas a su carpeta (una sola copia por canción), aparta las repetidas en `_duplicados` y actualiza Rekordbox. **Rekordbox debe estar cerrado.** |
| **Más → Reorganizar** (en cada playlist) | Muestra las canciones que ya tienes en otras carpetas, agrupadas por carpeta, y eliges para cada una: dejarla donde está, moverla a su carpeta o a la de esta playlist. Te las propone siempre (recordar lo que dejas es opcional). Si el archivo está en Rekordbox, se corrige su ruta (con respaldo). |
| **Links** (en una playlist) / **Copiar links** (en Por descargar) | Copia al portapapeles los links de lo que falta de Deezer u originales, uno por línea. |
| **Más → Informe en Excel** | Informe de una playlist: estado de cada canción, dónde está y links. |
| **Por descargar → Más → Exportar a Excel** | Todas las canciones que faltan, con links de Spotify y Deezer. |
| **Unificar repetidos** | Revisa (sin mover nada) y luego unifica carpetas y canciones repetidas. |

Carpetas por defecto en instalaciones nuevas (se cambian en el asistente o en Configuración → General):
- Música por playlist: `Música/Playlists BrainOrder/<playlist>`
- Descargas por organizar: `Música/Descargas BrainOrder`

## Descargas reconocidas aunque el nombre cambie
Lo que bajas con los links de BrainOrder (Deezer) a veces trae el nombre escrito distinto que en Spotify («Can’t» / «Can't», «Alexis & Fido» / «Alexis y Fido», «Part 1» / «Pt. I», «Altın» / «Altin»…). BrainOrder empareja cada archivo por su **ISRC**, el código de la grabación que traen dentro las descargas, y compara los nombres con tolerancia a esas diferencias. También reconoce así canciones que ya tenías con otro nombre. La primera vez el análisis tarda unos segundos más porque lee esos códigos; después quedan guardados.

## Descargas que ya usas en Rekordbox
Si pones descargas en una playlist que armas en Rekordbox (u otro programa), al organizar aparecen en «Ya están en tus playlists de tu programa de DJ» con esa playlist y el botón **Importarla…**. Organizar corrige la ruta en Rekordbox (y Traktor, Serato, Engine) de toda descarga que ya esté en tu librería, para que nada quede perdido.

## Descargas en otra versión
Una descarga se reconoce solo si es la misma grabación que la de la playlist. Los links de Deezer buscan esa misma versión (título y duración); si Deezer no la tiene, el link dice «Deezer (otra versión)». Si bajas otra versión (remix, Dream Version, corte largo…), al organizar aparece en «Parecen de tus playlists» con ▶ y **Usar esta versión** para que cuente como esa canción.

## Vista previa
Cada canción tiene **▶** (playlists, faltantes, Comparar y clic derecho → Escuchar). Si tienes el archivo suena tu archivo (desde el 25 %, sin la intro); si te falta, 30 s de Deezer. Reproductor abajo con pausa (barra espaciadora), adelantar, −15/+15 s y ½ (ir a la mitad). Tus archivos se sirven solo dentro del computador (127.0.0.1, con clave de sesión) y solo los de tus carpetas de música.

## Ordenar playlists, clic derecho y Reorganizar
- Debajo de «Tus playlists» eliges el orden: de Spotify, más o menos faltantes primero, completas o menos completas primero, con descargas por organizar, por nombre o por cantidad de canciones. Se recuerda.
- **Clic derecho en una canción → ➡️ Mover a otra playlist… / ➖ Quitar de esta playlist**: la canción sale de la playlist donde estás y (al mover) entra al final de la que elijas, escribiendo su nombre o grupo, o en una **playlist nueva** que creas ahí mismo con «➕ Crear una playlist nueva…» (en Spotify y BrainOrder, o solo en BrainOrder como playlist de carpeta; si ya tienes una con ese nombre, va a esa). Pasa en BrainOrder, su carpeta, Spotify (también «Me gusta») y, si dejas marcada la casilla, en tus programas de DJ. Su archivo, si vivía en la carpeta de esa playlist, se va con ella (al mover) o a la carpeta de otra playlist que la tenga o a `_Sin Playlist` (al quitar); si la de destino ya tiene su propia copia de la misma grabación, la otra va a `_duplicados`. Nunca se borra música y se puede deshacer en Historial. Si Spotify está en pausa, allá queda en Pendientes y aquí ya se ve el cambio. Los **archivos locales de Spotify** (mp3 tuyos que subiste a una playlist de Spotify) también se quitan allá: Spotify no los deja quitar como a las demás, así que BrainOrder los quita por su posición en la playlist y luego la relee para comprobarlo; si la canción está dos veces, sale solo la que elegiste. Si Spotify igual no lo permite, el aviso te dice cuáles quitar a mano. Lo mismo al «Quitar las que ya están en otra».
- **Playlists que agregaste desde Rekordbox, Traktor, Serato o Engine DJ**: lo que haces en BrainOrder con ellas (mover o quitar canciones, fusionar, quitar las comunes, renombrar, eliminar) también se hace en esa misma playlist del programa, esté donde esté, con respaldo y el programa cerrado. Antes quedaban fuera de «Fusionar con…» y «Mover a otra playlist…» y la original no cambiaba; ahora BrainOrder, Spotify y tus programas quedan iguales. En Serato solo entran canciones del disco donde está tu carpeta `_Serato_`; al renombrar un crate, sus subcrates van con él.
- **Canciones repetidas dentro de una playlist** (la misma canción dos o más veces, casi siempre dos versiones de Spotify —sencillo y álbum— con tu mismo archivo; *Duplicados* no las ve porque no hay dos archivos): en la lista de playlists sale ⧉ con cuántas sobran; dentro de la playlist, un aviso arriba, el filtro **⧉ Repetidas** y la marca «repetida / 2ª vez» en cada una. **Quitar las de más…** te deja elegir cuál se queda de cada una (por defecto la que está en la carpeta de la playlist) y saca las demás en BrainOrder, Spotify y tus programas de DJ. Se reconocen por el mismo id, ISRC, archivo o artista + título (sin tildes, mayúsculas ni «feat.»). Si comparten el archivo, el archivo se queda (y en las playlists de carpeta se olvida la que sale aunque se vea con el archivo de la otra, para que no vuelva a aparecer); si es exactamente la misma canción de Spotify dos veces, se reescribe la playlist sin la de más (Spotify no deja quitar solo una).
- **Clic derecho en una canción**: mover su archivo a su carpeta, a la de esta playlist, a la de otra playlist que también la tenga o a cualquier carpeta de tu biblioteca; fijarla donde está; mostrarla en Finder; abrirla en Spotify/Deezer o copiar su nombre. Cada movimiento corrige Rekordbox y demás programas y se puede deshacer en Historial.
- **Buscador y grupos**: arriba de la lista escribes y se filtra al instante por nombre o grupo (sin importar tildes ni mayúsculas; Enter abre la primera, Esc limpia). Con **🏷 Grupos** (o clic derecho → *Poner en un grupo…*) clasificas tus playlists (género, evento, lo que quieras): en la lista quedan juntas bajo su grupo, que se abre o cierra con un clic (se recuerda) y se renombra o deshace con clic derecho. En la vista Grupos marcas varias y las pones en un grupo de una. Al **Fusionar** y **Comparar** ya no hay una lista larga: escribes el nombre o el grupo, ↑ ↓ para moverte y Enter. **Grupos como carpetas (2.49.0):** al abrir BrainOrder te pregunta una vez si tus grupos son solo para ordenar la lista o **carpetas de verdad** (se cambia cuando quieras en 🏷 Grupos). Si eliges carpetas, el grupo *Techno* es la subcarpeta «Techno» dentro de la carpeta de BrainOrder en Rekordbox y la carpeta `<tu carpeta de playlists>/Techno/<playlist>/` en el disco; con «/» haces una carpeta dentro de otra (*Crossover / MGNO*). Al cambiarle el grupo a una playlist se muda allá y en el disco (Rekordbox cerrado y respaldado; si está abierto, se hace solo al cerrarlo; los archivos quedan en Historial para deshacer) y las subcarpetas que quedan vacías se quitan. Lo que muevas de subcarpeta en Rekordbox cambia el grupo aquí. Al activarlo, las playlists que ya están en subcarpetas de Rekordbox toman esa subcarpeta como grupo, y si alguna tiene un grupo distinto eliges quién manda (Rekordbox o el grupo). Las playlists nuevas nacen en la carpeta de su grupo al Organizar. Spotify no cambia: su API no deja manejar carpetas de playlists. Si eliges solo ordenar, los grupos no cambian carpetas, Spotify ni tus programas de DJ.

**Juntar toda tu música (2.50.0):** en el menú, **Juntar toda tu música** revisa tus *otras carpetas de música* (por ejemplo «Playlists rekordbox» o «DJ Library»), que hasta ahora se usaban donde estaban y nunca se movían. Eliges cuáles y cada canción pasa a tu carpeta de playlists: a la carpeta de su playlist (también las de subcarpetas, como *Brainwasher › Soft* o *Crossover › ADC*), a `_Sin Playlist` si no está en ninguna playlist, a `_duplicados` si ya tienes esa misma grabación (anotando cuál se queda; con el mismo nombre y otra duración te pregunta). Rekordbox (cerrado y respaldado) y tus otros programas quedan apuntando al archivo nuevo, sin perder cues. Los accesos directos van a la Papelera, las subcarpetas que quedan vacías se borran y la carpeta, si queda sin música, va a la Papelera y sale de tus carpetas de música. Lo que esa carpeta tenía en su propio `_duplicados` pasa al `_duplicados` de tu carpeta. Las playlists que importaste desde esa carpeta se quedan donde están. Todo se deshace desde Historial.

**2.50.2:** al mover muchas canciones (por ejemplo al pasar los grupos a carpetas), «Corrigiendo rutas en Rekordbox» ya no tarda horas: la colección se lee una sola vez y se ve el avance (N/total).

**2.50.3:** los botones de acomodar salen solo cuando hace falta: «📂 Acomodar ya» en 🏷 Grupos dice qué falta (playlists por mover en Rekordbox o por mudar en el disco) o «✅ Todo está acomodado»; «📥 Mover a … las que ya agregué» sale solo si hay alguna fuera de la carpeta (con cuántas); «Juntar toda tu música» dice «✅ Toda tu música ya está en …» si no hay nada por juntar.

**2.51.0:** con grupos como carpetas, las playlists **sin grupo** quedan juntas en la carpeta **«Organizar»** (en Rekordbox, en el disco y en tus otros programas); quitarle el grupo a una playlist la pasa a «Organizar» y, si en Rekordbox la sacas a la carpeta principal, vuelve a «Organizar». «Organizar» se puede renombrar como cualquier grupo. Los grupos ahora también son carpetas en **Traktor, Serato (subcrates), Engine DJ y las listas M3U**: al acomodar u Organizar, cada playlist pasa a la carpeta de su grupo, la de la carpeta vieja se quita y las carpetas vacías también. Al mudar archivos a la carpeta de su playlist, si ya hay uno con ese nombre es la misma canción: el que llega va a `_duplicados` y en Rekordbox y tus programas se une al que se queda (con sus cues), en vez de quedar saltado.

**2.51.1:** tu carpeta de playlists queda como `<carpeta>/<grupo>/<playlist>` sin restos: al acomodar (y al Organizar) se quitan las carpetas que quedaron vacías o solo con accesos directos rotos de la estructura vieja. Nunca las «_…» (_duplicados, _Sin Playlist…) ni las playlists de carpeta. «Acomodar ya» también avisa si hay carpetas vacías por quitar.

**2.51.2:** en Mac, al acomodar, las carpetas de grupo (y subgrupo) de tu carpeta de playlists quedan con la **etiqueta verde** de Finder y «Organizar» con la **morada**; se conservan tus otras etiquetas. Rekordbox y Windows no tienen colores de carpeta.

**2.53.0:** en *Playlists nuevas → Tus playlists de Rekordbox* hay **«➕ Agregar las N a BrainOrder»**: agrega de una vez todas las playlists de Rekordbox que faltan; su carpeta de Rekordbox pasa a ser su grupo (opcional) y las originales se mueven juntas a la carpeta de BrainOrder al final (Rekordbox cerrado). Una playlist de Rekordbox **sin música nueva** ya no se marca «agregada» sin crearla (desaparecía de todas partes): queda como playlist de BrainOrder leyendo sus canciones de Rekordbox, sin copiar archivos; las que se perdieron así vuelven a salir en la lista. En 🏷 Grupos y en la lista de la izquierda los grupos se cuentan igual («Organizar» incluido).

**2.54.0:** «Corrigiendo rutas en Rekordbox» ya no tarda horas: la ruta guardada en los archivos de análisis (ANLZ) se cambia tocando solo esos bytes (antes se leía cada análisis entero con su forma de onda, ~0,5 s por canción). Canciones de una playlist **por artista** (clic en «Artista» en el encabezado). En **Datos incompletos**: «Ordenar por» (artista, título, género, archivo) y el **género se sugiere mientras escribes**, como en Apple Music, con los géneros que ya usas (Tab, Enter o → para aceptar). **Usar esta versión** cuenta el archivo aunque tus Reglas lo dejen fuera por duración y, si no lo puede ubicar, dice el motivo real.

**2.55.0:** la lista de canciones de cada playlist tiene **☰ Columnas** (como las Opciones de visualización de Apple Music / iTunes): Duración, Álbum, Año, Género, Key, Energía, BPM, Agregada a la playlist, Llegó al computador, Bitrate, Frecuencia, Formato, Tamaño, Compositor, Comentarios, Estado y Archivo. Se ordena por cualquiera con «Ordenar por» o con clic en el título de la columna (otro clic invierte); lo vacío queda al final. Género, año, bitrate y demás se leen de las etiquetas de tus archivos (solo lectura, con caché). Tus columnas se recuerdan.

**2.55.1:** en **Comparar** (con un orden que no sea «Como en la lista») y en **Fusionar**, las playlists salen en una sola lista ordenada (por ejemplo, por canciones en común, de más a menos) en vez de separadas por grupo; el grupo se ve al lado del nombre.

**2.56.0:** en la lista de canciones de una playlist, el **ancho de cada columna** se cambia arrastrando el borde derecho de su título y se recuerda; doble clic en el borde la deja como venía, y en «☰ Columnas» está «Anchos como venían».

**2.57.0:** los links de **Deezer y Spotify** (canción, álbum, playlist) te preguntan si abrirlos en **deemix** o en el navegador. Si deemix está abierto, el link va directo a su cola; si no, BrainOrder lo abre y te deja el link copiado para pegarlo. Con «Recordar mi elección» deja de preguntar; se cambia en **Ajustes → Links de Deezer y Spotify**. Las búsquedas de Deezer (cuando no hay link exacto) se abren en el navegador.

**2.57.1:** si deemix está abierto pero sin sesión de Deezer, BrainOrder te lo dice (y te deja el link copiado) en vez de decir que lo mandó.

**2.57.2:** «Abrir en deemix» copia el link y pone deemix al frente para que lo pegues en su buscador. Ya no se manda por detrás: deemix guarda la sesión de Deezer por ventana y ese envío llegaba «sin sesión» aunque la tuvieras iniciada.

**2.57.3:** al quitar una canción que estaba **dos veces** en la misma playlist ya no sale el aviso naranja de «sigue porque su archivo no se pudo sacar» (sigue a propósito, en la otra copia), y en la playlist original de Rekordbox también se quita una sola copia.

**2.57.4:** «Buscar actualizaciones» ve al instante una versión recién publicada (antes GitHub podía mostrar la anterior hasta 5 minutos).

**2.57.5:** en la lista de canciones los títulos de las columnas ya no tapan los filtros (Todas, En otra carpeta, Aquí, Repetidas…) y vuelven a quedarse fijos arriba al bajar.

**2.57.6:** cuando **Spotify falla por su lado** (error 500, 502, 503 o 504, «An unexpected error occurred»), BrainOrder ya no te suelta el error crudo: reemplazar, reordenar o quitar canciones se reintenta solo unas veces y, si Spotify sigue caído, el cambio queda en los pendientes de Spotify y se hace solo a los pocos minutos (aquí ya se ve). Agregar canciones no se repite a ciegas (podría duplicarlas): queda pendiente y al hacerse se vuelve a leer la playlist.

**2.57.7:** **Quitar las de más** / quitar una canción repetida. En playlists de Spotify con archivos locales o canciones que esperan para entrar ya no sale «quita la repetida a mano en Spotify»: la copia sobrante sale por su posición y, si Spotify no lo acepta, se quita la canción y se vuelve a poner en su sitio una sola vez (nunca se pierde: si se corta, se agrega al final; la que se vuelve a poner queda con fecha de hoy en Spotify). En playlists de carpeta con el mismo archivo dos veces (el archivo y un nombre viejo que la playlist recordaba), quitar cualquiera de las dos olvida el nombre viejo: el contador de repetidas ya no se queda en 1.

**2.57.8:** en playlists de carpeta, «Quitar las de más» también quita la repetida cuando el archivo está en la carpeta pero la playlist no lo tenía en su memoria (y deja en el registro qué nombre viejo se olvidó).

**2.57.9:** quitar **archivos locales de Spotify** de una playlist: desde febrero de 2026 Spotify ya no quita por posición, solo por la canción. Ahora los locales que salen del todo se quitan así (antes se probaba primero por posición y, si en el grupo había un local repetido, ninguno salía). Si un local está dos veces y quitas solo una copia, esa sí hay que quitarla a mano en Spotify (por la canción se irían las dos y Spotify no deja volver a poner un archivo local); BrainOrder te dice cuál. Ya no se gastan consultas probando formas que Spotify no acepta.

**2.58.0 (revisión completa):**
- **Analizar es mucho más rápido** (en una biblioteca de prueba de 20.000 canciones y 120 playlists: de 40 s a 6 s la segunda vez, de 51 s a 19 s la primera). Lo mismo al reanalizar después de quitar o mover canciones. El resultado es idéntico.
- **Respaldos de Rekordbox y Traktor**: si la librería no cambió desde el último respaldo, se usa ese mismo. Antes cada «Quitar» copiaba toda la librería otra vez y en pocos minutos los respaldos idénticos sacaban a los de antes de empezar.
- **Pendientes de Spotify**: varias quitadas de la misma playlist mientras Spotify está en pausa ahora se suman (antes la segunda reemplazaba a la primera y lo quitado primero volvía a aparecer en Spotify); lo mismo con las canciones nuevas de una carpeta vinculada. La lista de pendientes dice «Quitar N canciones» en vez de «Agregar». Un pendiente que viene fallando ya no se reintenta cada minuto: espera cada vez más (hasta 6 h) para no gastar la cuota; «Hacerlos ya» lo intenta igual.
- **Reorganizar** te propone las canciones siempre. Solo si marcas «No volver a proponer las que dejo» se dejan de mostrar las que dejas donde están (esa elección se recuerda, y las fijadas se pueden soltar cuando quieras).

**2.58.1:** **Perdidas en Rekordbox**: las marcadas «Otra versión» (mismo título y artista, otra duración) ya no se quedan para siempre en la lista. En su fila eliges «🔀 Es la misma: unir con la otra» (la versión que tienes toma su lugar en sus playlists) o «🗑 Sacarla de la colección» (si el archivo ya no existe). Siguen sin tocarse solas. Rekordbox cerrado, con respaldo y Deshacer.

**2.70.0 (celular completo):** preescucha, grupos, Pendientes (repetidas, por descargar y playlists nuevas), Spotify al instante (opcional) y carátulas que llegan por partes (ver «BrainOrder en el celular»).

**2.69.0 (celular):** Configuración → Celular muestra un código QR para abrir BrainOrder en tu celular (ver «BrainOrder en el celular»).

**2.68.1 (teclado):** en los vinilos, ← → pasa, espacio (o Enter) abre y escribir va directo al buscador. En una playlist, ↑ ↓ escoge la canción y la pone a sonar (con la flecha hundida suena donde pares), Enter pausa o sigue y espacio vuelve al cajón, en el disco de esa playlist. En las demás pantallas el espacio sigue pausando. Reemplaza las teclas de 2.67.0 y 2.67.1.

**2.68.0 (Liquid Glass):** segundo tema, se elige en Configuración → General → Apariencia (`theme`: `grafito` o `glass`). El fondo es la carátula del disco del frente, o de la playlist abierta, muy desenfocada; su brillo se ajusta para que el texto siempre se lea. El cajón de vinilos se dibuja en un lienzo con la perspectiva calculada por la app, porque WebKit en Mac pintaba planos los giros 3D. Inicio usa todo el ancho.

**2.67.1 (volver a los vinilos):** en una playlist abierta desde el cajón, ↓ vuelve a Inicio en el mismo disco, con el mismo grupo y orden.

**2.67.0 (cajón de vinilos):** Inicio cambia las barras por un cajón de discos: arrastrar, trackpad, flechas (← →), Inicio/Fin o la barra para pasar; ↑, Enter o clic en el del frente para abrir; espacio para buscar; arriba, los grupos; abajo, orden y buscador. Cada carátula es un collage de 9 (4 o 1 si no hay tantas distintas) con las imágenes que traen dentro tus archivos, que solo se leen (`caratulas.py`). Lo dibuja la ventana y se guarda en la carpeta de soporte; se rehace solo si cambian las canciones. Mismo estilo en todo el programa y respeta «Reducir movimiento» de macOS. En Configuración → General se elige desde dónde suena una canción al escucharla: más adelante (salta la intro) o desde el inicio.

**2.66.6 (Sin Mixed In Key):** una canción sale de esa lista cuando Mixed In Key escribe sus datos en el archivo. Las que no marca (duran más de 15 minutos, o ya se las mandaste y unos 10 minutos después el archivo sigue igual) pasan a un grupo aparte, dicen por qué y dejan de contar. Desde ahí las puedes mandar otra vez.

**2.66.5 (Deezer junto con Spotify):** en una playlist tuya de Spotify donde juntaste una de Deezer, la misma grabación (mismo código ISRC, o misma canción y duración) sale una sola vez. Las que vinieron de Deezer se pueden quitar, no se pierden al volver a analizar y, con **Pasarlas a Spotify**, se buscan y se agregan allá; las que Spotify no tiene se quedan en la playlist. Dos versiones de distinta duración siguen como repetidas para que tú decidas.

**2.66.4 (repetida que no se quitaba):** en una playlist que se lee de Rekordbox, dos versiones de la misma canción se pueden ver con el mismo archivo. «Quitar las de más» no quitaba nada allá y el aviso volvía. Ahora sale de la playlist la versión que no se está usando (su archivo no se borra) y, si no se puede, te lo dice.

**2.66.3 (importante, canciones que solo tienes como archivo):** las que Spotify no encontró se quedan en su playlist en BrainOrder y en tus programas de DJ aunque la vuelvas a analizar (antes se perdían). Si un Organizar fuera a quitar más de 20 canciones de Rekordbox, no quita ninguna y te pregunta: **Conservarlas** o **Quitarlas de Rekordbox**.

**2.66.3 (varias canciones a la vez):** en una playlist y en «Por descargar», marca con **Seleccionar**, con ⌘ (Ctrl en Windows) + clic o, seguidas, con ⇧ + clic; ⌘A marca todas las que se ven y Esc desmarca. Abajo sale la barra con lo que puedes hacer con ellas. En las demás listas con casillas, ⇧ + clic marca todas las del medio.

**2.66.3 (playlist repetida):** Spotify a veces manda la misma playlist dos veces y salía repetida en la lista; ahora sale una.

**2.66.3 (escuchar antes de decidir):** en Biblioteca → Duplicados, las canciones que esperan tu decisión tienen ▶ en cada versión. Al pasar de una a la otra sigue en el mismo segundo.

**2.66.3 (avisos que se ocultan solos):** los avisos de la esquina se van a los 5 segundos (10 si son errores o traen botones). Con el mouse encima, o abiertos con un clic, se quedan. Todos siguen completos en Notificaciones.

**2.66.2 (descargas que esperan tu decisión):** una descarga que se parece a una canción que ya tienes, pero dura distinto, ya no cuenta como «por organizar». Antes la ventana prometía moverla, Organizar no la tocaba y volvía a salir siempre. Ahora sale aparte en Organizar, con las dos duraciones y el botón **Decidir ahora**.

**2.66.0 (arrastrar, ordenar y Configuración en un solo lugar):** ya no hay ventana de Ajustes: las carpetas, los links y las actualizaciones están en Configuración → General, y lo de Spotify en Conexiones, cada cosa una sola vez. Arrastra una playlist a otra carpeta en la lista de la izquierda (o varias marcadas desde Grupos); mientras arrastras se ven solo tus carpetas y «Carpeta nueva…». Con grupos como carpetas, unos segundos después se mudan su música, Rekordbox (cerrado; si está abierto, al cerrarlo) y tus otros programas. Se deshace desde el aviso; Esc cancela. Todas las tablas con títulos se ordenan tocando el título: una vez, al revés y como venía. Corregido: después de Organizar con el orden de Rekordbox, quitar una repetida decía «cambió en Spotify: vuelve a analizarla»; ahora, si de verdad cambió, se vuelve a leer sola y lo que agregaste en Spotify no se pierde.

**2.66.0 (importante, orden en Spotify):** en versiones anteriores, al Organizar con el orden de Rekordbox, una playlist de Spotify de más de 100 canciones podía quedar recortada (en 100, 200, 300…) si Spotify rechazaba una tanda. Ahora se comprueba todo antes de tocar nada y, si algo se corta, se completa sola antes de volver a leerla. Las colaborativas de otra persona ya no se reordenan (Spotify respondía 502).

**2.65.0 (playlists nuevas de Spotify y pantalla nueva):** aviso cuando creas una playlist en Spotify, con lo que falta por descargar. La interfaz se rehízo: Inicio, siete secciones con pestañas, buscador general (⌘K / Ctrl K), cinco tamaños de texto, íconos de un solo trazo y el verde solo para la acción principal.

**2.64.0 (ajustes del equipo en la USB):** «USB para tocar» copia lo que elegiste en Rekordbox → Preferencias → DJ System: reproductores (`MYSETTING.DAT`, `MYSETTING2.DAT`), mezcladoras (`DJMMYSETTING.DAT`), la memoria (`DEVSETTING.DAT`), tu perfil y tu imagen para los platos (`rekordbox_customimage.jpeg`, en la raíz). El equipo no los aplica solo: hay que darle My Settings → LOAD, y cada modelo usa los que tiene. Los que guardó un equipo en la USB no se pisan sin preguntar. Tu imagen también puede ir como carátula (en las canciones sin carátula o en todas), solo en la USB. El mapeo MIDI y las preferencias de un controlador conectado al computador no van en una USB: viven en Rekordbox.

**2.63.2:** una canción con «\\» en el nombre del archivo (como «Axwell /\\ Ingrosso») ya no hace fallar a Rekordbox. Organizar cambia esa barra por «_» en el archivo y corrige la ruta en tus programas de DJ (con Deshacer en el Historial). Si una canción no se puede agregar a Rekordbox, se avisa cuál es y las demás sí se guardan.

**2.63.1:** en la USB, el análisis de cada canción va en la carpeta que el equipo calcula a partir de su ruta. En la 2.63.0 quedaba en otra y no salían onda, grilla ni cues. Las USB ya hechas se corrigen con «Pasar a la USB», sin volver a copiar la música.

**2.63.0 (USB para tocar, en prueba):** elige carpetas o playlists de Rekordbox y BrainOrder las pasa a una memoria: música una sola vez (`Contents/`, con las carpetas de tu biblioteca), base para equipos Pioneer DJ (`export.pdb` + ANLZ con grilla, ondas y cues), carátulas, crates de Serato y listas `.m3u8`. Las siguientes veces solo pasa lo que cambió. Tu música y Rekordbox solo se leen; en la USB solo se borra lo que BrainOrder puso y sigue en tu computador; los cues cambiados en el equipo no se pisan. Los equipos que solo leen OneLibrary (CDJ-3000X, XDJ-AZ, OPUS-QUAD, OMNIS-DUO) necesitan que conectes la USB una vez a Rekordbox 7.3 o superior. El formato se portó de [cdj-export](https://github.com/faboweb/cdj-export) (MIT; aviso en `usb_pioneer.py`).

**2.62.0 (Notificaciones):** los avisos de la esquina se quedan hasta que los cierras con la × (o «Cerrar todos»); con un clic se abren completos. Se ven los 3 más nuevos y todos quedan en «Notificaciones» (los últimos 300, también al volver a abrir la app; se guardan como texto en `avisos.json`). Un aviso de algo en curso («Moviendo…») lo reemplaza el siguiente.

**2.61.2:** en Reglas, un botón pasa todas las «Solo lista» a «Organizar», y el menú de cada playlist ya no se cierra solo si la app se redibuja. Además, las canciones que solo están en una playlist «Solo lista» se quedan en su carpeta (la 2.61.0 las mandaba a `_Sin Playlist`; al Organizar vuelven a su sitio). Las playlists que son una carpeta tuya también recuperan su música, y la Revisión ya no propone como «Solo lista» una playlist cuya música no está en otra.

**2.61.0 (un archivo, un hogar):**
- **Organizar ya no lleva y trae archivos.** La carpeta de una canción se decidía por su código en cada plataforma: la misma canción en una playlist de Spotify y en una de Rekordbox tenía dos carpetas, y cada Organizar la mudaba a la otra (miles de archivos en cada vuelta). Ahora se decide por **archivo**: la carpeta de la playlist con más prioridad que lo usa, venga de donde venga. Después de la primera mudanza, Organizar otra vez no mueve nada.
- **Las mudanzas grandes se ven antes.** La ventana de Organizar dice cuántos archivos que ya tienes cambiarían de carpeta; con más de 50 no se mueven si no lo marcas, tampoco al cerrar Rekordbox.
- **«Solo lista»** (Reglas → Prioridad): la playlist se sincroniza igual, pero va de última al elegir carpeta: solo guarda las canciones que no están en ninguna otra. «BrainOrder · Grillas por revisar» y la lista de análisis de cues de Rekordbox nunca son carpeta (salvo que elijas «Organizar») y ya no entran con «Agregar todas».
- **Mismo nombre, otra duración:** ni «Canción (2)» ni a `_duplicados`: no se mueve ninguna y en **Duplicados** eliges con las dos duraciones a la vista. Si te quedas con las dos, la que llega lleva su duración en el nombre: «Canción (6m45s)».
- **Los emojis cuentan también en el disco:** «Tech House» y «Tech House ☀️» tienen cada una su carpeta (compartían una y se borraban la lista `.m3u8`).
- **Carpetas vinculadas a Spotify:** al mudar canciones desde la carpeta de otra playlist, el vínculo de esa otra quedaba apuntando a la carpeta equivocada. Ya no pasa, y los vínculos dañados se corrigen solos.
- **🔤 Títulos y artistas sin tildes, con ñ** (en Datos incompletos): el buscador de Rekordbox distingue «Héctor» de «Hector». Un botón quita las tildes en Rekordbox, Traktor, Serato, Engine DJ y las etiquetas de los archivos (los nombres de archivo no cambian), arregla las letras guardadas en dos piezas y junta los artistas escritos de dos formas. Con la casilla marcada, Organizar lo hace también con la música nueva. Se puede deshacer en Historial.
- **📅 Año en Rekordbox** (en Datos incompletos): copia el año que ya traen tus archivos a las canciones que lo tienen vacío en Rekordbox. No cambia los que ya tienen.
- **🩺 Revisión de tu configuración** (en Reglas): formatos, playlists en «dejar así», ajustes de playlists que ya no existen… Eliges qué corregir; no mueve archivos.

**2.60.1:** **El aviso «🎵 Canciones nuevas en «…»» ya no se repite.** Salía una y otra vez (le dieras Agregar o no) por dos razones: una canción que ya está en la playlist de Spotify pero vive en la carpeta de otra playlist con más prioridad (como «Martin Garrix - Animals», que está en Tropipop y en Electronica ADC) pasaba un momento por la carpeta y contaba como «nueva»; y BrainOrder solo recordaba lo que había en la carpeta en el momento en que respondías, así que si la canción salía y volvía, preguntaba otra vez. Ahora no pregunta por canciones que ya están en esa playlist de Spotify y lo que ya respondiste no se vuelve a preguntar. Además, cuando sacas una canción de una playlist de carpeta en Rekordbox, su archivo va directo a la carpeta de la playlist con más prioridad (la misma que elige Organizar) en vez de pasar por otra.

**2.60.0 (fallas, redundancias y seguridad):**
- **«Agregar todas» de Rekordbox ya no se queda colgada.** Si una playlist se llamaba igual que una de BrainOrder y traía canciones nuevas, la tarea se esperaba a sí misma 10 minutos por playlist y fallaba con «Hay otra tarea moviendo archivos». Ahora la tarea que ya tiene el turno de mover archivos puede seguir sin esperar.
- **El vigilante de Rekordbox pide su turno** antes de mover tus playlists a la carpeta de BrainOrder o mudar archivos al cerrar Rekordbox (antes solo miraba que estuviera libre y podía escribir la librería al mismo tiempo que Organizar).
- **Actualizaciones firmadas:** solo se instala lo firmado por @BRAINWASHERDJ (ver «Actualizaciones automáticas»).
- **Informes Excel seguros:** un título, artista o nombre de playlist que empieza con «=» queda como texto, nunca como fórmula, y solo se guardan links `https`.
- **Vista previa:** entrega exactamente el archivo que revisó (un enlace que salga de tus carpetas no se entrega).
- **Tildes en las rutas:** macOS guarda «Canción» de dos maneras; ahora BrainOrder compara las rutas siempre igual en todas partes (antes algunas partes las veían distintas: una canción podía verse como libre o como faltante).
- **Ajustes:** los cambios que hacen a la vez una tarea y un vigilante ya no se pisan.
- Limpieza de código sin uso y una sola forma de mudar archivos al agregar playlists.

**2.59.1:** **Canciones repetidas en Rekordbox:** el aviso ⧉ (arriba de «Tus playlists») ahora también cuenta las canciones repetidas DENTRO de tus playlists de Rekordbox (como «Champeta», que tenía 17 dos veces) y «Arreglar todo» las quita: se queda la primera y su lugar, y sale la fila que repite la misma pista o la misma canción en otro archivo (mismo artista y título, ±2 s; un remix o una versión de otra duración no cuenta). Solo sale de la playlist: el archivo y la pista en tu colección no se tocan (Rekordbox cerrado, con respaldo). Además Organizar ya no agrega una pista que la playlist ya tiene (pasaba cuando dos rutas o dos canciones de la plataforma caían en el mismo archivo). **Error 404 de Spotify:** si borraste en Spotify una playlist que BrainOrder había creado desde una carpeta (como «Cumbia»), BrainOrder ya no intenta agregarle canciones: desvincula la carpeta (sigue como playlist de carpeta, con su música) y quita los pendientes que iban para ella.

**2.59.0:** **⧉ Playlists repetidas** (arriba de «Tus playlists», solo sale si hay): la misma playlist estaba dos veces en BrainOrder (tu playlist de Spotify y la copia que agregaste desde Rekordbox o Deezer, con el mismo nombre) y por eso Organizar creaba otra en Rekordbox (Pop, Merengue, Reggae, TECH-HOUSE…). «Juntar todas» deja UNA: la de Spotify, con **todas** las canciones de las dos (las que solo tenía la copia entran a Spotify; si está en pausa, quedan en Pendientes), en el grupo donde tenías la copia. En Rekordbox (cerrado, con respaldo) se queda la playlist original de tu subcarpeta, recibe las canciones que solo tenían las otras y las repetidas se quitan; también se juntan las repetidas solo de nombre (mayúsculas, tildes: «Acid Techno 2026» y «Acid techno 2026») y las copias vacías. Si dos playlists distintas de BrainOrder se llaman igual, no se tocan. Nunca se borra música. Además, Organizar ya no crea una playlist nueva en Rekordbox si en tu carpeta ya hay una con ese nombre que no es de otra playlist de BrainOrder: usa esa y conserva lo que tiene.

**2.58.3:** La barra ya no se queda en «Cruzando canciones: 39760/39772». Ese número salía cada 20 canciones, y lo que viene después (revisar las playlists de carpeta en el disco, poner el orden de Rekordbox, guardar el análisis, ver qué hay que mudar, buscar repetidas por nombre) no decía nada. Ahora cada paso muestra qué hace y cuántas lleva («Revisando playlists de carpeta: 120/310», «Revisando qué hay que mudar: …», «Buscando repetidas por nombre: …»), y el cruce termina en el total.

**2.58.2:** **Cambios en Rekordbox** ya no se queda con la misma lista: las playlists que ya son de BrainOrder (las que agregaste desde Rekordbox y pasaron a la carpeta de su grupo, o las que tienen el mismo nombre que una de BrainOrder) entran solas a la foto y dejan de salir como «Creaste la playlist». Solo quedan las de verdad nuevas y las vacías repetidas. Y «Aplicar» aplica lo que se ve en cada lista (sin tocarla = «Dejar solo en Rekordbox»); antes, si no la cambiabas, no se mandaba nada.

**Clic derecho en una playlist** (lista de la izquierda): **⚖️ Comparar con…** (canciones en común, solo en cada una, % de parecido, artistas compartidos, fechas, BPM/keys; las playlists para elegir se ordenan por nombre, fecha de creación, canciones agregadas hace poco, cantidad o más en común; con pestañas, buscador, Copiar y atajo para fusionar; no cambia nada), **Renombrar**, **🔁 Quitar las que ya están en otra** (marcas una o varias playlists —salen ordenadas por cuántas canciones tienen en común, con número y %—. Con una eliges en cuál de las dos se quedan las comunes. Con varias se desmantela la playlist en la que hiciste clic derecho: sus canciones que estén en alguna de las marcadas salen de ella, también en Spotify, y se quedan en esas; lo demás no se toca. Enter marca la resaltada y Cmd/Ctrl+Enter lo hace; sus archivos pasan a la carpeta de la que se las queda (con varias, la primera según tu prioridad en Reglas) y una copia repetida de la misma grabación va a `_duplicados`; sirve para ir disolviendo playlists de a poco; también desde Comparar con «Dejar las comunes en una sola»), **Fusionar con otra** (con las mismas opciones: 🔀 Todo o 🔁 Solo las que tienen en común), **🙈 Ocultar de mis estadísticas** (no cuenta en tus números ni en faltantes, pero se sigue organizando; se vuelve a mostrar igual o desde Estadísticas) o **Eliminar**, en todas partes: BrainOrder, su carpeta, Spotify, Rekordbox, Traktor, Serato, Engine DJ y M3U (los programas deben estar cerrados; se respaldan antes). Renombrar pasa sus archivos a la carpeta con el nombre nuevo. Fusionar agrega las canciones que falten a la otra playlist (también en Spotify), pasa sus archivos a esa carpeta (las repetidas a `_duplicados`) y elimina la primera. Eliminar la quita en todas partes y ordena sus archivos (los que están en otras playlists van a la carpeta de esas; el resto a `_Playlists eliminadas/<nombre>`) o los deja donde están: la música nunca se borra y todo se puede deshacer en Historial. La carpeta vieja no queda rezagada: lo que choca por nombre va a `_duplicados` y la basura del sistema se limpia; si algo no se puede mover, te avisa y esa carpeta no se toma como «playlist nueva». Si Spotify está en pausa, allá queda en la cola; al fusionar, mientras tanto las canciones ya se ven en la otra playlist con sus archivos (no parece que se hubieran borrado), y varias fusiones hacia la misma playlist se suman en la cola en vez de reemplazarse. Deezer y los archivos exportados no dejan cambiarse desde una app: el cambio queda en BrainOrder y tus programas.

## BrainOrder en el celular
En **Configuración → Celular → Vincular mi celular** sale un código QR. Apúntale la cámara, abre el link y agrégalo a tu pantalla de inicio. El celular guarda una copia de tu catálogo y funciona sin internet y con el computador apagado:
- **Clasificar:** desliza a la derecha para mandar una canción sin playlist a la sugerida, a la izquierda para saltarla.
- **Playlists:** tus vinilos; dentro de cada una puedes mover, quitar o cambiar de puesto canciones.
- **Escuchar:** ▶ suena 30 segundos de Deezer o Apple Music (con internet). Arrastra la barra, o tócala, para ir a otra parte. En Clasificar las tres próximas se cargan antes (medio mega cada una, más si viene de Apple Music) y, si vienes escuchando, al clasificar o saltar suena la siguiente. Si no tienen esa canción, no suena otra.
- **Grupos:** dentro de una playlist, «Poner en un grupo»: uno que ya tienes o uno nuevo.
- **Pendientes:** repetidas (escoges cuál se queda; las demás van a `_duplicados`), lo que falta por descargar y las playlists nuevas de Spotify.
- **Cambios:** lo que falta por aplicar, con Deshacer.
- **Spotify al instante (opcional):** agrega `https://brainorder.aurora773.workers.dev/` a los Redirect URIs de tu app de Spotify y dale Conectar en Cambios. Mover y quitar canciones se ve en Spotify de una vez; el computador hace el resto después.

Los cambios se hacen cuando abras BrainOrder en el computador, con tus programas de DJ cerrados, y quedan en el Historial. Nunca se borra música. Si quitas más de 20 canciones de una vez, se confirma en el computador; si algo ya había cambiado, se avisa que no se pudo.

A la nube solo sube información cifrada (nombres de playlists y canciones, BPM, key, energía, género y carátulas), nunca tu música ni sus carpetas. Al tocar ▶, el título y el artista van sin cifrar a Deezer o Apple Music. Cada computador tiene su propio buzón; los que nadie usa en 120 días se borran y se crean de nuevo solos. La llave está en el código QR: no lo compartas. **Desvincular** borra el buzón de la nube.

## Playlists nuevas en Spotify
Cuando creas una playlist en Spotify, BrainOrder la encuentra sola, lee sus canciones, las cruza con tu música y te avisa cuántas te faltan por descargar: en la esquina de la app, en Inicio y con una notificación de macOS o Windows si la ventana no está al frente. Revisa al abrir y cada 30 minutos (Música nueva → Playlists nuevas: 15 min, 30 min, 1 h o 3 h, o apagarlo) y también al recargar la lista o Analizar todo.
- Funciona mientras BrainOrder está abierta; lo que crees con la app cerrada te lo dice al abrirla.
- Una playlist vacía espera: se avisa cuando ya tenga canciones. Las playlists de otros no avisan.
- Cada revisión pide solo la lista de playlists (una consulta por cada 50), para cuidar la cuota de Spotify. En pausa no revisa y no se pierde ninguna.

## Playlists nuevas (carpetas y programas de DJ)
BrainOrder te pregunta si quieres importar como playlist:
- **Una carpeta nueva** que creas en tu carpeta de playlists o en cualquiera de tus carpetas de música (Configuración → General), aunque esté vacía. Espera a que termines de copiar.
- **Una playlist nueva** que creas en Rekordbox, Engine DJ o Serato (al momento) o en Traktor (cuando lo cierras, que es cuando Traktor guarda), en cuanto tiene canciones.

**Antes de preguntarte, revisa qué es nuevo de verdad** (en playlists de Rekordbox y tus otros programas): canción por canción mira si el archivo ya es de una de tus playlists de BrainOrder, si es una **copia exacta** de uno que ya tienes o si es **la misma canción** (artista + título + versión + duración). Solo te pregunta cuando hay **música nueva**, y te dice cuántas son nuevas y cuántas ya tienes. Lo que ya tienes **no se copia otra vez**: la playlist usa tu archivo de siempre (y la copia no se borra ni se mueve; si quieres limpiarla, usa *Duplicados*). Si ya existe una playlist de BrainOrder con **el mismo nombre** (aunque cambien tildes, emojis o mayúsculas), **no se crea otra**: el botón dice **Sumar lo nuevo** y solo agrega las canciones nuevas a esa playlist (también en Spotify si es de Spotify).

Al importar eliges la plataforma:
- **Spotify**: crea la playlist buscando cada canción (por ISRC o artista + título) y te dice cuáles no encontró.
- **Deezer, Apple Music, Tidal, SoundCloud u otra**: esas plataformas no dejan que una app personal cree playlists; BrainOrder deja un `… (para importar).csv` en `_Informes` para subirlo en TuneMyMusic o Soundiiz.
- **Ninguna**: solo en BrainOrder. Una carpeta importada así se llena sola con lo que pongas en ella; una playlist de un programa de DJ se relee de ese programa.

**Borrar un archivo repetido no vacía la playlist**: si borras o mueves un archivo de una carpeta-playlist porque esa canción ya está en otra, la canción sigue en la playlist usando la otra copia (como en Rekordbox); Spotify nunca se toca por borrar archivos. Solo sale si borras la única copia, o con clic derecho → *Quitar de esta playlist*.

También te pregunta si **pasa sus archivos a tu carpeta de playlists** (`<carpeta de playlists>/<nombre>`): se mueven con rutas corregidas en Rekordbox y tus otros programas, queda en Historial para deshacer y, si era una carpeta, la vieja se elimina si queda vacía. Lo importado sale de «Playlists nuevas» y la carpeta que crea BrainOrder al mover no se toma como nueva. **En Spotify nunca se duplica**: si ya tienes una playlist con ese nombre se usa esa (solo se agregan las canciones que falten), y si después agregas canciones a una carpeta importada a Spotify, te pregunta si las agrega a esa misma playlist. Opcionalmente la pasa enseguida a tus otros programas de DJ. Una playlist que nació en un programa no se vuelve a copiar a ese mismo programa. «Ahora no» vuelve a preguntar la próxima vez que abras BrainOrder; «No preguntar por esta» no. Lo que ya existía cuando instalaste esta función no genera preguntas, pero aparece en **Playlists nuevas** para importarlo cuando quieras.

**Tus playlists de Rekordbox** (al final de «Playlists nuevas», botón *Ver todas*): lista **todas** las playlists de Rekordbox que están fuera de la carpeta de BrainOrder y todavía no son de BrainOrder, también las que ya tenías antes de instalar BrainOrder, con la carpeta de Rekordbox donde están y cuánta música nueva traen. En cada una eliges **Agregar…** o **No agregar** (las no agregadas quedan abajo y se pueden volver a mostrar). Al agregar eliges **dónde dejarla**: como playlist nueva con el nombre que quieras, o **sumada a una playlist que ya tienes** (solo entra lo que esa no tenga, también en Spotify), y en qué **grupo**. **La original no queda dos veces**: si la agregas como playlist nueva, la playlist de Rekordbox **se mueve a la carpeta de BrainOrder** (con el nombre que le diste; si ahí ya había una con ese nombre, se juntan); si la sumaste a otra, la original **se quita** (sus canciones siguen en tu colección con sus cues; si alguna no está en Spotify, la original se queda para no perderla). Con Rekordbox abierto se hace sola al cerrarlo; siempre con respaldo. Las que agregaste antes de esta opción se mueven con **📥 Mover a «BrainOrder» las que ya agregué**.

## Conexiones: fuentes y programas de DJ
En la barra lateral, **Conexiones**:
- **Fuentes de playlists** (se pueden usar varias a la vez; la misma canción en dos fuentes se une por ISRC):
  - **Spotify**: tus playlists y Me gusta (Client ID de tu app de desarrollador).
  - **Deezer**: playlists públicas de tu perfil y links sueltos, sin login.
  - **Archivos exportados**: una carpeta donde cada `.m3u`, `.csv` o `.txt` es una playlist. Sirve para Apple Music (Archivo → Biblioteca → Exportar playlist), SoundCloud, Tidal o YouTube Music (exporta con TuneMyMusic o Soundiiz) y Exportify.
- **Programas de DJ** (se actualizan al Organizar; cada uno con respaldo y cerrado):
  - **Rekordbox** (master.db), **Traktor Pro** (collection.nml), **Serato DJ** (crates en `_Serato_/Subcrates`) y **Engine DJ** (`Engine Library/Database2/m.db`). Al Reorganizar o Unificar también se corrigen sus rutas.
  - **Playlists M3U** para VirtualDJ, djay, Mixxx o cualquier otro.

## Primer uso
La primera vez se abre el **asistente de instalación**: tus carpetas (sugiere las que tienen música), programas de DJ (detecta los instalados), de dónde vienen tus playlists, **Conectar Spotify** (guía paso a paso para crear tu app de desarrollador, Redirect URI para copiar, revisa que el Client ID esté completo y botón **Conectar y probar**) y listo. Al terminar trae tus playlists solo. Si instalaste con el `.exe`, las carpetas y el Client ID ya vienen puestos. Se puede volver a abrir desde **Ajustes → Asistente de configuración**.

## Historial y Deshacer
Todo lo que BrainOrder mueve (Organizar, Reorganizar, Unificar) queda en **Historial**. **Deshacer** devuelve cada archivo a donde estaba y corrige las rutas en Rekordbox, Traktor, Serato y Engine DJ (con respaldo). Nunca pisa un archivo: si algo cambió desde entonces, ese archivo se salta y te lo dice.

## Key y energía (Mixed In Key)
Cada playlist muestra **Key** (Camelot), **Energía** (1–10) y **BPM** de tus archivos, leídos de las etiquetas que deja **Mixed In Key 10 u 11** (los datos de **Mixed In Key siempre tienen prioridad**; solo si una canción no tiene nada de MIK se usa la key de otros programas —«Am», «C#m», Open Key «1m»…—, marcada con *). Se ordena por cualquiera de esas columnas, el filtro **Sin Mixed In Key** muestra lo que falta analizar y escribir **8A** en el buscador deja solo esa key. BrainOrder solo lee: nunca cambia las etiquetas.

## Sin Mixed In Key
Sección del menú con las canciones que tienes y que Mixed In Key todavía no analizó (una por archivo, con sus playlists). Marca y dale **Mandar a Mixed In Key**: se abren en tu Mixed In Key; cuando las analiza, BrainOrder lo nota y salen de la lista. También con clic derecho en una canción. Sin Mixed In Key instalado, te abre las carpetas en Finder para arrastrarlas. En Windows lo busca en los programas instalados, sus carpetas y el Menú Inicio; si no lo encuentra, **Buscar Mixed In Key…** te deja elegir su programa.

**Canciones que en Mixed In Key salen analizadas pero aquí no:** BrainOrder sabe que una canción está analizada porque Mixed In Key escribe la key y la energía dentro del archivo. Si Mixed In Key ya tenía esa canción en su colección (otra copia), la muestra como analizada pero no vuelve a escribir en el archivo nuevo. Cuando la copia analizada quedó en `_duplicados`, el botón **Recuperar** la pone en el lugar de la otra (mismo nombre y carpeta; se puede deshacer). Para las demás, quítalas de la colección de Mixed In Key y vuelve a mandarlas. **Unificar repetidos** y **Duplicados** conservan siempre la copia analizada con Mixed In Key (salvo que otra tenga cues en Rekordbox). Si tienes varias copias de una canción, BrainOrder usa la analizada con Mixed In Key.

**Ocultar:** marca canciones que no quieres analizar y dale **🙈 Ocultar**: salen de la lista y del contador (no se toca ningún archivo). **Ver ocultas** las muestra y **Mostrar otra vez** las devuelve.

BrainOrder no cuenta los accesos directos rotos (alias que apuntan a un archivo que ya no existe): esas canciones salen en «Faltan por descargar», no como si las tuvieras. Los WAV y AIFF con un bloque interno raro (por ejemplo un LIST vacío) se leen igual, así no salen como sin analizar si Mixed In Key ya los analizó.

## Mixed In Key → tus programas de DJ (automático)
Lo que analizó Mixed In Key pasa a **Rekordbox, Traktor, Serato y Engine DJ** (los que tengas activos en Conexiones):
- **Key** en la columna Key de cada programa (MIK siempre gana sobre la que tuviera).
- **Energía** en el comentario («8A - Energy 6»), solo si el comentario está vacío o ya era de MIK.
- **Hot cues de MIK** (A, B, C… con su energía), **solo en canciones que todavía no tienen hot cues** en ese programa: los tuyos nunca se pisan. En Rekordbox también FLAC (se calcula la posición como lo hace Rekordbox); las MP3 VBR se saltan. En Engine DJ, cuando la pista ya está analizada. **Serato** lee los cues del propio archivo: los ve si MIK tiene activada su opción de escribir cue points para Serato (BrainOrder avisa cuántas canciones no los tienen).
Pasa al **Organizar** y **cada 5 minutos** en cada programa que esté cerrado (con respaldo de su librería). En Conexiones → Mixed In Key hay **Ver qué falta** y **Actualizar ahora**. No toca BPM, grid ni memory cues.

## Nombre de la carpeta de BrainOrder en tus programas
Se cambia en Conexiones. Al cambiarlo, BrainOrder **renombra la carpeta** en Rekordbox, Traktor, Serato, Engine DJ y M3U: son las mismas playlists, no se duplican, no aparecen en «Playlists nuevas» ni como borradas en «Cambios en Rekordbox». Un programa abierto se renombra al cerrarlo (Organizar no le crea otra carpeta mientras tanto). Si la renombras dentro de Rekordbox, BrainOrder usa ese nombre y lo pasa a los demás; si la cambiaste en una versión anterior, encuentra la carpeta vieja por sus playlists y la arregla.

## Playlists que se tragaron una carpeta de Rekordbox
Versiones anteriores importaban una carpeta de Rekordbox con subcarpetas (por ejemplo «Crossover» con MGNO / ADC, o «Brainwasher» con Hard / Soft) como **una sola playlist**: sus archivos terminaban en la carpeta de esa playlist y las de adentro quedaban vacías. «Cambios en Rekordbox» las detecta (🧩) y con **Desarmar** (Rekordbox cerrado):
- En Rekordbox la carpeta pasa **tal cual** (subcarpetas, playlists y orden) dentro de la carpeta de BrainOrder y se quita la playlist global (sus canciones siguen en la colección).
- En BrainOrder sale la global (en Spotify se queda como está, y se cancelan sus pendientes) y cada playlist de la carpeta queda con su música: las que ya tenías (por ejemplo pasadas a Spotify) se usan; las demás entran leídas de Rekordbox, sin gastar cuota.
- Los archivos vuelven a la carpeta de su playlist, como en Rekordbox (`…/Crossover/MGNO/Salsa`); lo que solo estaba en la global va a `_Sin Playlist`. Antes se corrigen las rutas de Rekordbox si cambiaste el nombre de tu carpeta. Con respaldo y Deshacer en Historial; nunca se borra música.

## Recuperar playlists de Rekordbox desde un respaldo
Rekordbox se respalda antes de cada cambio de BrainOrder. En «Cambios en Rekordbox» → **🛟 Recuperar playlists de un respaldo…** eliges un respaldo (se recomienda el indicado), ves qué playlists cambiaron desde entonces (antes → ahora, con lo agregado y lo quitado) y dejas las marcadas como estaban: canciones y orden. Después cada canción vuelve a su carpeta. Rekordbox cerrado; antes se hace otro respaldo de cómo está ahora.

**Arreglo de la 2.33.1:** la 2.33.0 casaba por el nombre una playlist de tus subcarpetas con otra de BrainOrder que se llamaba igual (por ejemplo MGNO/Pop latino con tu «Pop latino» de Spotify) y las juntaba en Rekordbox. Ya no: una playlist de tus subcarpetas solo se reconoce por su id, nunca por el nombre, y las playlists de tus subcarpetas tienen prioridad para quedarse con su música en su carpeta. Lo que se juntó se deshace con «Recuperar playlists de un respaldo». **2.33.2:** ahí también salen las playlists de tus subcarpetas que en BrainOrder aparecían vacías (📁 0/0) porque había una carpeta vacía con su nombre: al recuperarlas, la de Rekordbox la reemplaza con su música (se conservan grupos y orden). Las que pasaste de Rekordbox a Spotify se reconocen como la misma y no se duplican.

## Un solo orden para todo
Al actualizar (o al terminar de instalar) BrainOrder te pregunta **qué orden manda**; cada quien lo decide una vez y se mantiene. Se cambia cuando quieras en «Cambios en Rekordbox» → **🎚️ ¿Qué orden manda?**:
- **👑 Rekordbox**: el orden de cada playlist en Rekordbox es el de todo. BrainOrder muestra las canciones en ese orden, cada carpeta lleva la lista `_<nombre>.m3u8` en ese orden y tus playlists de Spotify se reordenan igual (nunca se agrega ni se quita nada; lo que Spotify tenga y Rekordbox no queda al final). Si cambias el orden, agregas, quitas o pasas una canción de una playlist a otra en Rekordbox, se hace solo en BrainOrder, en la lista de la carpeta, en Spotify y el archivo se muda a su carpeta nueva (con Rekordbox cerrado). Si Spotify está en pausa, queda en Pendientes.
- **La plataforma** (Spotify, Deezer o el archivo de cada playlist): al Organizar, Rekordbox, tus programas y las listas quedan en el orden de la plataforma.
La lista `_<nombre>.m3u8` la abre cualquier programa (Música, VLC, Rekordbox, Traktor…) y usa rutas relativas, así sirve aunque muevas la carpeta. Una canción que vive en la carpeta de otra playlist aparece igual en la lista, en su lugar.

## Carpetas de accesos directos
Si una de tus carpetas de música es de accesos directos (por ejemplo `Playlists rekordbox`), «Playlists nuevas» lo avisa y ya no muestra sus carpetas como playlists repetidas. Con **Quitar accesos directos** (Rekordbox cerrado): lo que en Rekordbox y tus programas apuntaba a un acceso directo pasa a apuntar al archivo real (si ya estaba en la colección se unen, con sus cues), la música de verdad que hubiera ahí se muda a `_Sin Playlist`, los accesos directos van a la **Papelera** y la carpeta sale de tus carpetas de música. Las playlists que hayas importado desde esa carpeta se dejan.

## Tu carpeta de música igual que en Rekordbox (subcarpetas)
Si dentro de la carpeta de BrainOrder en Rekordbox organizas tus playlists en **subcarpetas** (por ejemplo *Techno › Hard Techno*, *Latino › Salsa*), con **📂 Mis carpetas igual que en Rekordbox** (activado por defecto, en «Cambios en Rekordbox») tu carpeta de playlists queda igual: `…/Techno/Hard Techno/<canciones>`.
- Se hace al **Organizar** (o con **Ordenar ya**), con Rekordbox cerrado: las canciones se mudan a su subcarpeta, se corrigen sus rutas en Rekordbox y tus otros programas, y queda en Historial con Deshacer. Si después cambias una playlist de subcarpeta en Rekordbox, en el siguiente Organizar se muda sola; las subcarpetas que quedan vacías se quitan.
- Las subcarpetas son **solo para agrupar**: no cuentan como una playlist grande con todo lo de adentro, ni salen en «Playlists nuevas». Las que tengan música sin playlist sí salen, cada una por separado.
- Las playlists que tienes en subcarpetas de Rekordbox **ya no se vuelven a crear sueltas** al Organizar. Si un Organizar anterior ya las había repetido, se queda la de tu subcarpeta (con lo que solo tenía la suelta) y la suelta se quita.
- Cada canción vive en una sola carpeta (la de su primera playlist según tu prioridad): no se hacen copias. Nunca se pisa un archivo: si en la carpeta nueva ya hay uno con ese nombre, no se mueve y te lo digo.

## Le cambiaste el nombre a tu carpeta de playlists
Si renombras la carpeta de playlists en Finder / Explorador (por ejemplo «Spotify playlists» → «BRAIN LIBRARY»), BrainOrder la reconoce sola (al abrir o en segundos) porque tiene tus mismas carpetas, toma el nombre nuevo y corrige **todas** las rutas guardadas: tus playlists siguen siendo las mismas y nada sale como «nuevo». Las rutas de las canciones en Rekordbox (y tus otros programas) se corrigen solas cuando estén cerrados, con respaldo antes. Si ya habías puesto el nombre nuevo en Ajustes, también se arregla.

## Cancelar
Lo que está **en cola** (esperando a que termine otra tarea) se cancela con su ✕ en la barra de tareas o con clic derecho. Una tarea que ya empezó no se corta a mitad, para no dejar archivos ni programas a medio cambiar. Los pendientes para Spotify se cancelan igual (✕ o clic derecho) desde «· N pendientes» arriba o desde «Playlists nuevas».

## Rekordbox manda (orden y cambios de canciones)
Con **👑 Rekordbox manda** (activado por defecto, en «Cambios en Rekordbox») lo que haces en las playlists de la carpeta de BrainOrder en Rekordbox pasa **solo** a BrainOrder, aunque Rekordbox siga abierto (se revisa cada pocos segundos y antes de cada Organizar):
- **Mueves una canción de una playlist a otra, o la quitas / agregas**: en playlists de Spotify se hace lo mismo en Spotify (si está en pausa, queda en Pendientes y mientras tanto ya se ve en BrainOrder); en playlists de carpeta, la playlist la recuerda o la olvida y, si su archivo estaba en la carpeta de la que la sacaste, **se muda** a la carpeta de la playlist donde la pusiste (o a `_Sin Playlist`) cuando cierres Rekordbox, con rutas corregidas y Deshacer en Historial. Nunca se borra música.
- **Orden**: al Organizar se respeta el orden de Rekordbox. Lo nuevo de la plataforma entra al final, sale lo que la plataforma quitó y **no vuelve a entrar** lo que quitaste en Rekordbox.
- Lo que no se puede pasar (Deezer, archivos exportados, playlists de Spotify que no son tuyas, una playlist importada desde otra de Rekordbox) se queda como está en Rekordbox.
- **Quitar más de 20 canciones de una vez** (y más de la mitad de la playlist) no se hace solo: te lo pregunta en «Cambios en Rekordbox». Crear, borrar o renombrar playlists también se pregunta, como siempre.
Si lo apagas, vuelve el comportamiento de antes: cada cambio se pregunta y al Organizar manda la plataforma.

## Cambios en Rekordbox → Spotify
Si dentro de la carpeta de BrainOrder en Rekordbox **creas, borras o renombras una playlist, o le agregas o quitas canciones**, BrainOrder lo detecta (aunque Rekordbox siga abierto) y pregunta qué hacer con cada cambio:
- **Hacer lo mismo en Spotify** (busca cada canción por tus playlists, por ISRC o por artista + título con la misma duración; lo que no encuentre te lo dice).
- **Solo en Rekordbox**: esa playlist pasa a mandar en Rekordbox y BrainOrder no la vuelve a sobrescribir (se puede volver atrás).
- **Deshacer en Rekordbox**: la deja como está en su plataforma.
Mientras no decidas, Organizar no toca esas playlists. Para escribir en Spotify hay que **reconectar Spotify** una vez (permiso de editar playlists). Deezer y los archivos exportados solo se pueden leer.

## Sin playlist
Sección del menú con las canciones que no son de ninguna playlist: descargas que no coinciden con nada y las de tu carpeta `_Sin Playlist`. Elige a qué playlist va cada una (sale ★ sugerida la playlist donde más tienes de ese artista; también puedes marcar varias y ponerles la misma). **Llevar a su playlist** mueve el archivo a la carpeta de la playlist y agrega la canción a la playlist: en Spotify al momento o, si Spotify está en pausa, queda en los pendientes y mientras tanto ya la ves en BrainOrder con su archivo. En las playlists de carpeta queda como suya. Se corrigen tus programas de DJ y se puede deshacer en Historial. Desde **Organizar** también llegas con «Elegir a qué playlist va cada una».

**De qué carpeta lee:** arriba en «Sin playlist» ves de qué carpeta saca las canciones sin playlist (sola encuentra la carpeta sin playlist dentro de tus carpetas de música). Cuando la elige BrainOrder (no elegiste ninguna) se llama **`_Sin Playlist`**: si la tuya se llama distinto (por ejemplo `_SIn Playlist`) se renombra, corrigiendo las rutas en tus programas de DJ (tienen que estar cerrados; queda en el Historial), y si no tienes ninguna se crea en tu carpeta de playlists. Con «📁 Cambiar carpeta…» eliges otra, con «➕ Agregar otra carpeta» lees de varias a la vez (también sus subcarpetas, sin `_duplicados`) y con ✕ quitas una; «Que la detecte sola» vuelve a lo automático. Tus descargas se revisan siempre. No se puede elegir una carpeta de música entera, la de descargas, `_duplicados` ni la carpeta de una playlist.

**Playlist nueva:** si ninguna te sirve, elige «➕ Crear playlist nueva…» en la lista de la canción (o el botón «➕ Playlist nueva» para las marcadas). Le pones nombre, eliges **la carpeta donde van a quedar sus canciones** (por defecto `<tu carpeta de playlists>/<nombre>`; con «📁 Elegir otra…» puedes poner cualquier otra, por ejemplo dentro de `DJ Library`) y si se crea también en Spotify. La playlist se crea al darle a Llevar: si Spotify está en pausa se crea en BrainOrder ya y pasa a Spotify sola después; si Spotify no encuentra ninguna de sus canciones queda solo en BrainOrder y te avisa. Si ya tienes una playlist con ese nombre, las canciones van a esa (nunca dos con el mismo nombre). No se puede usar como carpeta tu carpeta de playlists entera, la de descargas, `_Sin Playlist`, `_duplicados` ni la carpeta de otra playlist.

## Cuándo algo va a _duplicados (una sola regla)
Una canción solo se aparta a `_duplicados` si la que se queda es **la misma grabación**: el mismo archivo, una copia exacta o la misma duración (±4 s). Con el mismo nombre pero otra duración no es repetida: Organizar guarda las dos («Canción (2).mp3») y te lo dice. Al apartar, BrainOrder anota cuál es la copia que se queda (en el Historial), y Rekordbox pasa a usar esa copia. Organizar, Unificar, «Recuperar» y «Perdidas en Rekordbox» usan esa misma regla y esa anotación, así lo que una aparta con razón la otra no lo muestra como «única copia» (antes se armaba un bucle Organizar → _duplicados → Perdidas → Recuperar → Organizar…). Si Rekordbox aún no analizó la canción (sin duración), Perdidas usa la duración del archivo.

## Sugerencias
Sección del menú con ideas de playlists para ordenar tu música **según tus criterios**: por **género** (la etiqueta «género» de cada archivo), por **energía** (la de Mixed In Key, 1 a 10), por **BPM** o combinados (**Género + energía**, **Género + BPM**). Eliges si mira toda tu música o solo las canciones sin playlist y el mínimo de canciones por playlist. Cada sugerencia muestra cuántas canciones tiene, sus artistas, energía y BPM; puedes ver sus canciones, cambiarle el nombre y crearla (también en Spotify si quieres). Si ya tienes una playlist con ese nombre, se le suman las que le faltan.

Crear una playlist sugerida **no mueve ningún archivo**: cada canción se queda en su carpeta y la playlist la usa desde ahí (como en Rekordbox). Las nuevas quedan al final de tu prioridad (Reglas), así ninguna canción cambia de carpeta; solo las que no tienen otra playlist se ordenan ahí al Organizar.

**✏️ Mis criterios** (se guardan para cada usuario, en su computadora):
- **Grupos de géneros:** cada grupo es una playlist con las palabras que lo reconocen en la etiqueta género (sin importar mayúsculas ni tildes): «Reggaetón» ← reggaeton, reguetón, urbano, dembow… Si un género coincide con varios grupos gana la palabra más específica («tech house» le gana a «house»); si empatan, el grupo de más arriba. Abajo ves los géneros que tienen tus canciones, cuántas tiene cada uno y a qué grupo van; cambias el grupo de un género con un clic. Los que no entran en ningún grupo pueden ir cada uno a su playlist, todos juntos o no sugerirse.
- **Rangos de energía y de BPM** con el nombre que quieras («Calentando 1–4», «Pico 7–8»…).
- **Nombres** de las combinadas con `{genero}`, `{energia}` y `{bpm}` («{genero} · {energia}») y prefijo opcional.
- «Volver a los de fábrica» deja los criterios como venían.

## Datos incompletos
Sección del menú que encuentra las canciones con **artista desconocido** («Desconocido», «Unknown Artist»…), **sin título**, **sin género** o con un **nombre de archivo que no es «Artista - Título»** (así BrainOrder no las reconoce bien). Para cada una propone los datos: de la canción de Spotify con la que ya se cruzó, del título (muchas descargas traen «Artista - Título» en el título con artista «Desconocido») o del nombre del archivo, limpiando basura típica («(WWW.ELGENERO.COM)», «on iTunes», «- from YouTube», «(1)»). Puedes corregir cada dato, ponerle género a varias a la vez o buscar en Spotify 🔎 cómo se llama de verdad (con la duración para comparar). **Arreglar** escribe artista, título y género en el archivo (sin tocar cues, key ni energía de Mixed In Key; ID3 2.3 se mantiene) y, si lo marcas, renombra el archivo a «Artista - Título», corrigiendo las rutas en tus programas de DJ (Rekordbox cerrado). Todo queda en el Historial: Deshacer devuelve nombres y etiquetas. En Rekordbox, los datos nuevos se ven con clic derecho → «Volver a cargar etiqueta».

**🌐 Buscar datos en internet:** para las canciones marcadas (o todas las de la lista) busca artista, título y género en **Deezer** y, si no aparece, en **Apple Music**: gratis, sin cuenta y sin gastar consultas de Spotify (los géneros de Deezer son los mismos que ya traen tus descargas, en español). Cada resultado se compara con la **duración** de tu archivo: si dura igual (±3 s) y el nombre se parece, la propuesta es segura y se pone sola (✅, revísala antes de Arreglar); si no, quedan las posibles para que elijas. Solo se llena lo que falta, y si tu archivo es un remix o un edit se conserva en el título («Oye Como Va (K&F Edit)»). Lo buscado queda guardado y la búsqueda se puede parar. El 🔎 de cada canción busca a mano en Deezer, Apple Music y Spotify (si está conectado).

## Pendientes de Spotify primero
Lo que quedó pendiente para Spotify (fusiones, canciones agregadas, playlists importadas, nombres) se hace **antes** de volver a leer tus playlists: Analizar todo, Analizar una playlist y Cargar playlists primero pasan los pendientes y, si Spotify se vuelve a pausar a mitad, no gastan más consultas leyendo. Lo barato va primero (renombrar, eliminar), después agregar y crear. Lo que ya se buscó en Spotify queda guardado (en el pendiente y entre sesiones), así que si se corta a la mitad no se vuelve a buscar, y una pausa nunca se toma como «canción no encontrada». Las playlists a las que se agregan canciones no se vuelven a leer enteras. En la lista de pendientes (arriba, «N pendientes») ves por qué no avanzan si algo lo impide (pausa, Spotify desconectado o sin permiso de editar) y puedes darle «Hacerlos ya».

## Perdidas en Rekordbox
Canciones de tu colección de Rekordbox cuyo archivo ya no está donde Rekordbox lo busca, y las que apuntan a una carpeta `_duplicados` (se pierden en cuanto la vacías). Para cada una BrainOrder busca **dónde está ahora**: primero lo que movió BrainOrder (Historial, el archivo exacto), después otra entrada de tu colección (copia exacta, mismo ISRC o mismo título y artista con la misma duración ±4 s) y por último cualquier archivo de tus carpetas que no esté en la colección. Y las repara **dentro de Rekordbox** (no se mueve ningún archivo):
- 🔗 **Reconectar**: la pista pasa a apuntar al archivo encontrado. Conserva cues, playlists, historial y análisis (lo mismo que «Reubicar» de Rekordbox, pero automático).
- 🔀 **Unir con la copia**: la copia que ya está en tu colección toma su lugar en cada playlist (misma posición), se queda con sus cues si no tenía, y la perdida sale de la colección (con todo lo que cuelga de ella, sin dejar restos).
- **Otra versión** (otra duración) no se toca sola. Las **sin copia** en ninguna parte se pueden sacar de la colección marcando la casilla.

Rekordbox tiene que estar cerrado; antes se respalda la librería y todo se puede deshacer en Historial (vuelve exactamente como estaba: rutas, cues, playlists y su orden). Las canciones de un disco externo desconectado no cuentan como perdidas.

**Descargas en otra carpeta:** «Faltan por descargar» muestra en qué carpeta reviso tus descargas. Si bajaste canciones en otra, **🔎 Buscar en otras carpetas** revisa Descargas, Escritorio y las carpetas de tu Música que no están en Ajustes, te muestra las que te faltan y las mueve a la carpeta de su playlist; si casi todas están en una misma carpeta, te ofrece usarla como carpeta de descargas.

**Buscar en la papelera** (en Perdidas en Rekordbox y en Faltan por descargar): revisa la papelera (Mac: la tuya y la de cada disco externo; Windows: la Papelera de reciclaje de cada disco) y te muestra las canciones que están ahí y que son perdidas de Rekordbox o te faltan en tus playlists. **Recuperar** las saca de la papelera: las perdidas vuelven a su ruta (Rekordbox las encuentra con sus cues y playlists) y las que faltan van a la carpeta de su playlist. Queda en el Historial. En el Mac, macOS solo deja leer la papelera si BrainOrder tiene **Acceso total al disco** (Ajustes del Sistema → Privacidad y seguridad); si no, BrainOrder te lo dice.

**Canciones que solo están en `_duplicados`:** si una canción no tiene otra copia en tu música, el aviso de arriba lo dice y **Recuperar** la devuelve a su lugar: donde la espera un acceso directo roto (así vuelve a funcionar), donde estaba antes (Historial), la carpeta de su playlist o `_Recuperadas`. Se corrige Rekordbox y se puede deshacer.

## Grillas dudosas en Rekordbox
Rekordbox no siempre acierta con el primer kick ni con el BPM. **Grillas dudosas** lee las grillas de toda tu colección (sin cambiar nada) y te muestra las que probablemente están mal:
- **Sin grilla**: Rekordbox no la ha analizado.
- **BPM al doble o a la mitad**: comparado con Mixed In Key o, si no hay, con lo normal del género o de la playlist (reguetón 84–106, dembow 108–135, house 112–132, techno 120–152, DnB 158–182…).
- **Distinto a Mixed In Key**: los dos no están de acuerdo en el BPM.
- **Cues fuera de la grilla**: tus cues (casi siempre los pones en el kick) caen todos corridos igual respecto a la grilla, o sea que la grilla está corrida.
- **Grilla variable o BPM con decimales** en estilos hechos en computador (house, techno, reguetón, dembow…): casi siempre es un análisis en modo Dinámico o un BPM que debería ser redondo. En salsa, cumbia y música en vivo no se marca.

**🎧 Medir en el audio** (las marcadas o toda la colección, de a 250 por vuelta): decodifica la canción (en Mac con el decodificador del sistema; en Windows hace falta ffmpeg) y mide dónde cae el kick respecto a la grilla: **grilla corrida** (el kick cae X ms antes o después), **se va corriendo** (al final se descuadra: el BPM no es exacto), **el 1 no está en el primer kick** y **grilla en el contratiempo**. Si no hay un kick claro (o el bajo pesa igual), no se juzga. El pequeño desfase propio de cada decodificador (sobre todo en MP3) se calcula con todas las canciones medidas y se descuenta solo; con pocas medidas solo marca lo evidente (≥35 ms). Lo medido queda guardado y se vuelve a medir solo si cambias la grilla.

**Pasar a Rekordbox** arma la playlist «BrainOrder · Grillas por revisar» (en la raíz de tu colección, con Rekordbox cerrado y respaldo) para que las arregles una por una: cabezal en el primer kick → fijar el 1 → ajustar el BPM si al final se corre → bloquear la pista. **✓ Está bien** oculta las que ya revisaste; vuelven a salir si cambias su grilla.

## Duplicados
Busca archivos repetidos en **toda** tu música: copias idénticas (aunque tengan otro nombre) y la misma canción en otro formato o calidad. Sugiere cuál conservar (cues o playlists en Rekordbox, Mixed In Key, uso en tus playlists, calidad) y tú eliges. Lo apartado va a `_duplicados`, se corrigen las rutas en tus programas de DJ y se puede deshacer en Historial.

## Reglas (a tu gusto)
En la barra lateral, **Reglas**:
- **Exclusiones**: carpetas y patrones (`Samples`, `*stem*`, `*.wav`, `*/Sets grabados/*`) que BrainOrder nunca lee, mueve ni cuenta. También puedes ignorar audios muy cortos (one-shots). El botón **Probar** muestra qué quedaría fuera antes de guardar.
- **Prioridad de playlists**: si una canción está en varias playlists, su archivo vive en la carpeta de la primera de la lista. Arrastra para ordenar. Cada playlist puede **Organizar** o **Ignorar**.
- **Comparación**: tolerancia de duración para decidir si es la misma grabación, y qué formato se queda cuando hay repetidos.

## Seguridad de tus archivos
- Nunca se borra música: lo repetido se aparta en carpetas `_duplicados` para que lo revises tú.
- Solo se aparta algo a `_duplicados` si **de verdad** hay otra copia: que exista ahora, que no esté en `_duplicados` y que no sea el mismo archivo visto por otro camino (acceso directo, mayúsculas o tildes distintas). Dos archivos con el mismo nombre y distinta duración nunca se apartan solos: tú eliges (en Duplicados), y al juntar carpetas repetidas se conservan los dos, con la duración en el nombre.
- Al apartar una repetida, su pista de Rekordbox se **une** a la que se conserva (no queda apuntando a `_duplicados`), y las pistas que apuntan a un acceso directo se corrigen cuando su archivo se mueve.
- Se guardan los 5 respaldos más recientes de Rekordbox y además el primero de cada uno de los últimos 7 días.
- Mover entre discos es a prueba de cortes: se copia a un temporal oculto, se verifica y recién entonces se borra el original. Si se llena el disco o se desconecta, el original queda intacto y no queda ninguna copia a medias.
- Antes de escribir en Rekordbox se respalda `master.db` en un solo archivo consistente (incluye lo que Rekordbox aún tenía en su diario `-wal`); se guardan los últimos 5 `master.backup.brainorder-…db`. Si no hay espacio para el respaldo, no se escribe nada. El paso automático de Mixed In Key hace como mucho un respaldo por hora.
- Para revisar cambios en Rekordbox se lee la librería en modo solo lectura, sin copiarla (antes se copiaban ~200 MB en cada revisión).
- Si Unificar, Reorganizar o Deshacer fallan a mitad de camino, se deshacen los movimientos.
- Los ajustes se guardan de forma atómica con copia anterior (`config.json.bak`): si el archivo se daña, se recupera solo.
- Rekordbox a veces guarda rutas con barras de más (`//Users/...`). BrainOrder las trata como la misma ruta: al mover un archivo corrige su ruta en Rekordbox (antes esas pistas quedaban perdidas) y al sincronizar no la agrega dos veces. En Windows las rutas se comparan sin distinguir mayúsculas.
- Los accesos directos (alias / symlinks) se mueven como accesos directos y siguen apuntando al mismo archivo; los rotos no cuentan como canciones que tienes, y un acceso directo a un archivo que ya está en tu biblioteca no cuenta como otra copia.
- **Una sola BrainOrder abierta a la vez:** si la abres dos veces, la segunda te avisa y no se abre (dos copias a la vez moverían los mismos archivos cada una por su lado).
- **No se cierra ni se reinicia a mitad de un movimiento:** si cierras la ventana mientras se mueven archivos o se escribe en un programa de DJ, BrainOrder te pide esperar. Si insistes tres veces seguidas se cierra igual (por si algo se quedó colgado).
- La sesión de Spotify solo viaja a `api.spotify.com`; el inicio de sesión solo escucha en tu computador; la vista previa solo entrega audio de tus carpetas, a la propia app.
- El Historial (lo que permite Deshacer) se guarda forzando la escritura al disco: un corte de luz no lo deja a medias.

Para restaurar Rekordbox: ciérralo y reemplaza `master.db` por uno de los respaldos.
- macOS: `~/Library/Pioneer/rekordbox/`
- Windows: `%APPDATA%\Pioneer\rekordbox\`

## Dónde guarda sus datos
Ajustes, sesión de Spotify, cachés y el log (`brainorder.log`, se rota al pasar de 5 MB):
- macOS: `~/Library/Application Support/BrainOrder/`
- Windows: `%APPDATA%\BrainOrder\`

Tu Client ID y tu sesión de Spotify viven solo ahí, nunca en el repositorio.

## Límite de consultas de Spotify
**Pendientes para Spotify:** se hacen solos cada minuto en cuanto Spotify lo permite, o con **Hacerlos ya**. Van primero los baratos (renombrar, eliminar y las playlists con menos canciones por buscar; las enormes al final). Un corte de red no cuenta como intento fallido. Un pendiente con error no frena a los demás (el error queda anotado en ese pendiente) y cada intento deja un informe en `_Informes/Pendientes de Spotify.txt` de tu carpeta de playlists: qué se hizo, por qué se detuvo, cada pendiente con lo que le falta y lo último del registro sobre Spotify.

**Conexiones → 🩺 Probar Spotify** hace una sola consulta y te dice exactamente qué pasa: funciona, **cuota agotada** (desde 2026 las apps en modo desarrollo tienen una cuota de consultas por cuenta de desarrollador; se recupera sola con el tiempo), pausa por exceso de consultas, falta **Premium** en la cuenta dueña de la app, tu cuenta no está en **User Management** de la app, o la sesión venció. Con **Reintentar ahora** vuelve a preguntar sin esperar la pausa.

Mientras Spotify no responda, BrainOrder sigue con lo último que leyó. Para no depender de la cuota: exporta tus playlists a CSV con Exportify o TuneMyMusic y ponlas en **Conexiones → Archivos exportados**. BrainOrder ya no intenta leer las canciones de playlists de otros (Spotify dejó de darlas en febrero de 2026), así gasta menos consultas.

Las apps personales de Spotify tienen un límite de consultas. Si se excede, Spotify pone a la app en pausa (a veces varias horas).
- BrainOrder recuerda la pausa (aunque cierres la app) y no le pregunta nada a Spotify hasta que termine: cada consulta extra puede alargarla. Arriba se ve «Spotify en pausa hasta las HH:MM».
- Mientras tanto usa lo último que leyó de Spotify; Deezer, archivos, organizar, Rekordbox y lo demás siguen funcionando.
- Puedes importar a Spotify igual durante la pausa: la playlist queda lista en BrainOrder y tus programas de DJ y entra a una **cola**; BrainOrder la crea en Spotify sola en cuanto Spotify lo permite (revisa cada minuto). Lo mismo con las canciones nuevas de una carpeta vinculada. Los pendientes se ven (y se pueden cancelar o «Pasar ya») en «Playlists nuevas», y arriba dice cuántos hay.
- Para no llegar al límite: «Analizar todo» solo vuelve a leer las playlists que cambiaron en Spotify (y Me gusta solo si cambió), y las consultas van espaciadas.

## Limitaciones
- Spotify no deja que apps personales lean canciones de playlists de otras personas. Quedan en la sección **Playlists de otros** (BrainOrder ya no te las pregunta en una ventana al abrir): ahí eliges si las integras; para hacerlo, cópialas en Spotify a una playlist tuya (Seleccionar todo → Añadir a playlist → Nueva playlist).
- Las pistas nuevas entran a Rekordbox sin analizar: al abrirlo, selecciónalas y analízalas (BPM, waveform).

## Estructura
| Archivo | Para qué |
|---|---|
| `arranque.py` | Instala actualizaciones pendientes y componentes que falten, y abre la app |
| `actualizador.py` | Revisa y descarga versiones nuevas desde GitHub |
| `mac/lanzador.sh`, `windows/abrir.*` | Lanzadores (instalación con script) que reparan el entorno de Python si se daña |
| `empaquetar/` | Arma los instaladores `.dmg` y `.exe` con su propio Python (lo corre GitHub Actions) |
| `app.py` | Ventana (pywebview) y puente con la interfaz |
| `ui.html` | Interfaz |
| `spotify_api.py` | Login PKCE y lectura de playlists |
| `biblioteca.py` | Escaneo de archivos y cruce con Spotify (título, versión y duración) |
| `organizador.py` | Mover descargas a su carpeta |
| `rekordbox_sync.py` | Playlists de Rekordbox |
| `unificar.py` | Carpetas y canciones repetidas |
| `deezer.py` | Links de Deezer (ISRC o búsqueda) |
| `reportes.py`, `excel.py` | `.txt` por carpeta e informes Excel |
| `plataforma.py` | Diferencias entre macOS y Windows |
| `rb_perdidas.py` | Canciones perdidas en Rekordbox: dónde está cada una ahora |
| `rb_coleccion.py` | Reconectar, unir y sacar pistas de la colección de Rekordbox, con Deshacer |
| `rescate.py` | Canciones que solo quedaron en `_duplicados` |
| `papelera.py` | Buscar en la papelera las canciones perdidas o que faltan |
| `novedades.py` | Qué es nuevo en una playlist de tu programa de DJ (sin duplicar archivos ni playlists) |
| `vigia_spotify.py` | Aviso de playlists nuevas en Spotify y notificaciones del sistema |
| `grillas.py` | Grillas dudosas de Rekordbox: lee las grillas (ANLZ) y mide en el audio dónde cae el kick |

---

## Autor y derechos
**BrainOrder es de @BRAINWASHERDJ.** © 2026 @BRAINWASHERDJ. Todos los derechos reservados: ver [LICENSE](LICENSE). La firma *BrainOrder by @BRAINWASHERDJ* aparece en la app, en los informes (Excel y `.txt`), en las listas M3U, en la descripción de las playlists que BrainOrder crea en Spotify y en los instaladores. BrainOrder nunca escribe nada dentro de tus archivos de música.
