---
codename: omarchy-extend-display
title: "Extend Display: usar los monitores de otro Omarchy como pantallas propias"
type: task
status: draft
priority: P1
size: L
issue: null
prs: []
related_issues: []
depends_on: []
supersedes: []
related_specs: []
created: 2026-12-30
updated: 2026-12-30
---

# Extend Display: usar los monitores de otro Omarchy como pantallas propias

## Contexto / problema

Un portátil con Omarchy no puede usar los monitores de otro equipo como
pantallas adicionales. Pontella lo resuelve en KDE, GNOME, Windows y macOS,
pero no en Hyprland. `omarchy-virtual-display` crea una sola pantalla y la
envía por VNC.

Un prototipo entre dos equipos con Omarchy (2026-12-30) mostró que se puede hacer
con piezas que ya están en Omarchy: una salida *headless* de Hyprland, una
instancia de Sunshine dedicada a ella y Moonlight en el otro equipo. Fue a
1080p60, con 1 ms de latencia media de red y 8,3 ms de proceso medio, sin
interrumpir la sesión de Sunshine que ya estaba abierta.

También mostró el fallo que hay que evitar: una ventana arrastrada a la
pantalla virtual se pierde de vista si nadie la está mostrando.

### Vocabulario

| Término | Qué es |
|---|---|
| **Servidor** | Presta sus monitores. Ejecuta Moonlight. |
| **Cliente** | Los usa como pantallas propias. Ejecuta Sunshine. |
| **Pantalla prestada** | Monitor físico del servidor que el cliente está usando |
| **Pantalla virtual** | Salida *headless* del cliente, una por pantalla prestada |

Los papeles van al revés que en Sunshine, donde el *host* es quien envía la
imagen. La interfaz solo usa «presta» y «usa».

## Scope

**Entra:**
- Un único plugin, instalado en los dos equipos, que puede prestar y usar.
- **En el servidor:** elegir qué monitores presta y, para cada uno,
  resolución, giro, escala y fps por defecto, y si el cliente puede cambiarlos.
- **En el cliente:** ver los monitores que ofrece el servidor, elegir uno o
  varios, ajustar esos valores si se le permite y colocarlos respecto a su
  pantalla (izquierda, derecha, arriba o abajo).
- Varias pantallas prestadas a la vez, de un solo servidor.
- Conectar y desconectar con un clic o con un atajo, repitiendo la última
  configuración usada con ese servidor.
- Emparejamiento desde el plugin, sin abrir la web de Sunshine, y opción de
  olvidar un equipo emparejado.
- Documentación con capturas reales, al estilo de los otros plugins del autor.
- Instalación de todo lo necesario desde el propio plugin, en los dos equipos
  (ver Instalación).
- Rescate de ventanas al desconectar o si se corta la conexión.
- Interfaz en español e inglés.

**No entra:**
- Servidores o clientes que no sean Omarchy (para macOS, Pontella).
- Usar monitores de varios servidores a la vez.
- Audio, cámara, micrófono y portapapeles.
- Conexión por internet sin Tailscale u otra VPN.

## Configuración

Precedencia de cada valor, de mayor a menor:

1. Lo que fija el servidor, si ese monitor no admite cambios.
2. Lo que elige el cliente en el plugin.
3. El valor por defecto del servidor.
4. El modo actual del monitor físico.

| Ajuste | Valores | Quién lo decide |
|---|---|---|
| Prestar | sí / no | Servidor. Por defecto, **no** |
| Admite cambios | sí / no | Servidor. Por defecto, sí |
| Resolución | Modos del monitor, o `ANCHOxALTO` entre 640×480 y 3840×2160 | Servidor o cliente |
| Giro | 0°, 90°, 180°, 270° | Servidor o cliente |
| Escala | 1 / 1,25 / 1,5 / 2 | Servidor o cliente |
| Fps | 30 / 60, o más si el monitor lo admite | Servidor o cliente |
| Posición | izquierda / derecha / arriba / abajo, y orden entre pantallas | Cliente |

La resolución se elige siempre sin girar. Con 90° o 270° se intercambian ancho
y alto: un 1920×1080 a 270° crea una pantalla virtual de 1080×1920.

Los monitores se identifican por su descripción (marca, modelo y número de
serie), no por el conector, que cambia al mover el cable.

## Instalación

El usuario solo ejecuta `omarchy plugin add … --enable` en un equipo. Al abrir
el panel por primera vez, el plugin comprueba qué falta y ofrece **Preparar**.

| Qué | Dónde | Cómo |
|---|---|---|
| Sunshine | Cliente | `omarchy-pkg-add sunshine`, sin activar su servicio general |
| Moonlight | Servidor | `omarchy-pkg-add moonlight-qt` |
| El plugin | El otro equipo | `omarchy plugin add` por SSH |
| Acceso SSH del cliente al servidor | Servidor | Si no existe, guía para activarlo con Tailscale SSH o `sshd` |
| Cortafuegos | Cliente | Si `ufw` bloquea la conexión, reglas solo para la IP del servidor y los puertos en uso |

- Preparar abre una terminal flotante, enseña la lista completa de cambios y
  pide confirmación antes de empezar. La contraseña de `sudo` se escribe ahí;
  el plugin nunca la ve ni la guarda.
- Solo instala paquetes de los repositorios ya configurados en Omarchy.
- Se puede repetir: hace únicamente lo que falte.
- **Quitar** deshace lo que creó el plugin (reglas, unidades, estado) y
  pregunta antes de desinstalar paquetes. No toca lo que ya existía.

## Interfaz

**Barra:** un icono con tres estados: inactivo, conectando y activo. Clic
izquierdo abre el panel; clic derecho conecta o desconecta con la última
configuración.

**Panel, pestaña «Usar»** (cliente): servidor, un dibujo a escala con la
pantalla propia y las ofrecidas, casillas para elegirlas, ajustes de la
seleccionada y botón Conectar/Desconectar. Los ajustes fijados por el servidor
se ven, pero desactivados y con el motivo.

**Panel, pestaña «Prestar»** (servidor): lista de monitores con su interruptor,
sus valores por defecto y «Permitir cambios». Si alguno está en uso, dice quién
lo usa y ofrece Recuperar.

## Criterios de aceptación

### Scenario: elegir en el servidor qué se presta
- **Given** un servidor con dos monitores y ninguno prestado
- **When** activa solo el horizontal en «Prestar» y el cliente abre «Usar»
- **Then** el cliente ve únicamente ese monitor, con los valores del servidor

### Scenario: nada prestado por defecto
- **Given** el plugin recién instalado en el servidor
- **When** un cliente consulta sus monitores
- **Then** recibe una lista vacía y el panel explica cómo activar uno

### Scenario: conectar una pantalla
- **Given** un servidor emparejado que presta un monitor
- **When** el cliente lo selecciona a su derecha y pulsa Conectar
- **Then** ese monitor muestra a pantalla completa una pantalla nueva del cliente, situada a la derecha de la suya
- **And** la sesión de Sunshine que ya hubiera en el cliente sigue abierta

### Scenario: conectar dos pantallas a la vez
- **Given** un servidor que presta un monitor horizontal y otro vertical
- **When** el cliente selecciona los dos y conecta
- **Then** cada pantalla virtual aparece en su monitor, con la resolución y el giro que le corresponden

### Scenario: el cliente cambia la resolución
- **Given** un monitor de 1920x1080 que admite cambios
- **When** el cliente elige 1600x900 y conecta
- **Then** la pantalla virtual mide 1600x900 y ocupa el monitor sin deformarse

### Scenario: el servidor no admite cambios
- **Given** un monitor prestado a 1920x1080 sin permitir cambios
- **When** el cliente pide 1280x720, también si lo pide sin usar el panel
- **Then** la petición se rechaza con un mensaje y no se crea ninguna pantalla

### Scenario: monitor ya girado
- **Given** un monitor de 1920x1080 montado en vertical y configurado a 270 grados en el servidor
- **When** el cliente lo usa sin cambiar el giro
- **Then** la pantalla virtual mide 1080x1920 y la imagen se ve derecha

### Scenario: giro distinto elegido por el cliente
- **Given** un monitor horizontal que admite cambios
- **When** el cliente elige 90 grados y conecta
- **Then** el monitor del servidor gira mientras dura la conexión
- **And** recupera su giro original al desconectar

### Scenario: la pantalla solo existe si se está mostrando
- **Given** un servidor en el que Moonlight no llega a abrirse
- **When** el cliente pulsa Conectar
- **Then** en 15 segundos como máximo se elimina la pantalla virtual y el panel dice qué ha fallado

### Scenario: desconectar con ventanas abiertas
- **Given** una pantalla prestada con tres ventanas
- **When** el cliente pulsa Desconectar
- **Then** las tres ventanas vuelven a la pantalla principal del cliente antes de eliminar la virtual
- **And** el servidor recupera su monitor tal como estaba

### Scenario: corte de red
- **Given** una pantalla prestada con ventanas
- **When** se pierde la conexión durante más de 10 segundos
- **Then** las ventanas vuelven a la pantalla principal del cliente y se elimina la virtual
- **And** el servidor cierra Moonlight sin intervención

### Scenario: el vídeo se para pero la conexión sigue
- **Given** una pantalla prestada con ventanas y el canal SSH respondiendo
- **When** deja de llegar vídeo durante más de 10 segundos
- **Then** las ventanas vuelven a la pantalla principal del cliente, se elimina la virtual y el panel lo explica

### Scenario: monitor ya reservado por otro cliente
- **Given** un monitor en uso por un cliente
- **When** otro cliente intenta conectarse a ese mismo monitor
- **Then** la petición se rechaza diciendo quién lo usa y la primera conexión no se altera

### Scenario: el servidor recupera su monitor
- **Given** un monitor en uso por un cliente
- **When** en el servidor se pulsa Recuperar
- **Then** Moonlight se cierra en ese monitor y el cliente rescata sus ventanas

### Scenario: el shell se reinicia con una sesión activa
- **Given** una pantalla prestada en uso
- **When** se reinicia omarchy-shell en el cliente
- **Then** la pantalla sigue funcionando y el plugin vuelve a mostrarla como activa

### Scenario: primera conexión
- **Given** dos equipos con SSH entre ellos y sin emparejar
- **When** el cliente conecta por primera vez
- **Then** el servidor pide confirmación en pantalla con el nombre del cliente
- **And** al aceptar, quedan emparejados sin escribir ningún PIN
- **And** si nadie acepta en 60 segundos, se cancela sin haber creado ninguna pantalla

### Scenario: olvidar un equipo
- **Given** dos equipos emparejados
- **When** se olvida la pareja en cualquiera de los dos
- **Then** la siguiente conexión vuelve a pedir confirmación en el servidor

### Scenario: preparar un equipo recién instalado
- **Given** un cliente sin Sunshine y un servidor accesible por SSH sin Moonlight ni el plugin
- **When** el usuario pulsa Preparar, revisa la lista y confirma
- **Then** quedan instalados los tres y Conectar pasa a estar disponible
- **And** no se ha activado ni modificado el servicio general de Sunshine

### Scenario: cancelar la preparación
- **Given** un equipo al que le faltan dependencias
- **When** el usuario pulsa Preparar y no confirma
- **Then** no cambia nada y el panel sigue indicando qué falta

### Scenario: preparar dos veces
- **Given** un equipo ya preparado
- **When** se vuelve a ejecutar la preparación
- **Then** termina sin cambios y sin pedir contraseña

### Scenario: quitar el plugin
- **Given** un equipo preparado que ya tenía Moonlight antes de instalarlo
- **When** el usuario ejecuta Quitar
- **Then** desaparecen las reglas, unidades y datos del plugin, y Moonlight sigue instalado

### Scenario: datos hostiles
- **Given** un equipo remoto que anuncia un monitor llamado `<img src=x>"; touch /tmp/x`
- **When** el cliente abre el panel e intenta conectarse
- **Then** el nombre se muestra como texto y no se ejecuta ni se carga nada

## Notas técnicas / riesgos

### Diseño

- **`bin/extend-display` (CLI)** contiene toda la lógica; el QML solo muestra su
  estado (`status --json`) y lanza sus órdenes. Se puede usar sin panel, desde
  un atajo o en los tests.
- **Reglas puras y con test unitario:** precedencia de ajustes, validación,
  tamaño según giro, posición de las pantallas y reparto de puertos.
- **Un supervisor por equipo y conexión**, como unidad de usuario de systemd. La
  distribución y el rescate de ventanas afectan a todas las pantallas a la vez.
  Sobrevive a un reinicio del shell, y su limpieza se ejecuta aunque muera de
  golpe.
- **Un canal SSH de control por conexión.** Si calla 10 segundos, cada equipo
  limpia por su cuenta.
- **La salud del vídeo se vigila aparte del SSH:** que el canal responda no
  demuestra que haya imagen.
- **Una instancia de Sunshine por pantalla**, con configuración, identidad y
  credenciales propias en `~/.local/state/extend-display/`. No lee ni escribe en
  `~/.config/sunshine`. Cada una usa una base de puertos libre elegida al azar,
  de 100 en 100 desde 48089: Moonlight recuerda qué Sunshine vio en cada puerto
  y no acepta otro en él.
- **`capture = wlr`:** con la captura por portal, Sunshine se queda esperando un
  diálogo que nadie ve.
- **Monitores con `hyprctl eval 'hl.monitor({...})'`**, la sintaxis Lua.

### Seguridad

- El canal entre los equipos es SSH. Si ya funciona, el plugin no lo toca; si no,
  solo lo activa durante la preparación y con confirmación expresa.
- Todo lo que pide `sudo` ocurre en la terminal de preparación, a la vista.
- **«Prestar» y «Permitir cambios» no son una barrera de seguridad:** quien
  entra por SSH con tu usuario ya puede hacer cualquier cosa en el servidor.
  Evitan errores, no ataques. El README debe decirlo.
- Los datos del otro equipo se validan contra un esquema cerrado. Nunca se
  interpolan en un comando de shell ni en Lua, y se muestran como texto plano.
- La contraseña de cada instancia se genera al azar y se guarda con permisos
  0600. Su web solo admite conexiones del propio equipo.
- La implementación requiere `reviewer --mode security`.

### Riesgos comprobados con el prototipo (2026-12-30)

Entre dos equipos con Omarchy 4.6.3, uno con GPU integrada Intel Iris Xe.

| Riesgo | Resultado | Qué obliga a hacer |
|---|---|---|
| Dos pantallas a la vez | Funciona: 57 fps en cada una, 0 % de pérdidas y 1 ms de red, con texto en movimiento | Ver «Ancho de banda» |
| Cada Moonlight en su monitor | Funciona, también en vertical | Mover la ventana cuyo título acaba en ` - Moonlight`. Antes aparece otra provisional que no sirve |
| Puntero del servidor | Cae en el punto exacto al entrar en cada pantalla | El escritorio del cliente debe empezar en `0x0` mientras dura la conexión. Si no, Sunshine y Hyprland calculan posiciones distintas |
| Recarga de Hyprland | La imagen no se corta y las ventanas siguen en su sitio, pero se pierden tamaño, giro y posición | Escuchar `configreloaded` y volver a aplicar la distribución |

También se vio que la identidad de cada pantalla (id, clave y certificado) debe
ser persistente: si cambia, Moonlight no la reconoce ni pide emparejarse.

**Ancho de banda.** Con ruido aleatorio en las dos pantallas y un enlace de
100 Mb/s se perdió el 98 % de los fotogramas. Sunshine avisa de que el
codificador de Intel trabaja a calidad constante (CQP), así que es probable que
no respete el límite de tasa. Hay que confirmarlo y, si es así, limitarla. El
panel avisará si el enlace es de 100 Mb/s o menos.

### Riesgos pendientes

1. **Teclado y movimiento real del ratón** del servidor. El prototipo solo movió
   el puntero por software, y dentro de una misma pantalla no se propagaba.
2. **Suspensión.** Otro proyecto describe salidas *headless* en negro al
   reanudar.
3. **Vídeo a pantalla completa** en las dos pantallas a la vez.

### Publicación

Repositorio público `halprez/omarchy-extend-display`, licencia MIT, id
`halprez.extend-display`. El README cita los proyectos que inspiraron la idea;
no se copia código de ninguno.

## Preguntas abiertas

1. **Teclado y ratón del servidor:** propuesta, que controlen la pantalla
   prestada, con un ajuste para desactivarlo.

## Referencias

- [Sunshine](https://github.com/LizardByte/Sunshine) y [Moonlight](https://github.com/moonlight-stream/moonlight-qt)
- [sunshine-hyprland-virtual-display](https://github.com/jhonsnake/sunshine-hyprland-virtual-display): sin licencia; solo como referencia de la idea
- [omarchy-virtual-display](https://github.com/Adamya-Gupta/omarchy-virtual-display): MIT, por VNC
- [Pontella](https://github.com/paell0/pontella): GPL-3.0; referencia de experiencia de uso
