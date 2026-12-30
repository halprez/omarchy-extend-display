"""What Prepare and Remove say, in the languages Omarchy sets: English and Spanish."""

import os
from pathlib import Path


def language(environ=os.environ):
    """"es" or "en", read where `omarchy-i18n` reads it."""
    config = environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    chosen = environ.get("OMARCHY_LANGUAGE_FILE") or Path(config, "omarchy/language")
    try:
        code = Path(chosen).read_text().strip()
    except (OSError, UnicodeDecodeError):
        return "en"
    return "es" if code.split("-")[0] == "es" else "en"


def text(lang, key, *values):
    return TEXTS[key][lang == "es"].format(*values)


TEXTS = {
    "pair_request": (
        "{0} wants to use your screens. Click the Extend Display icon in the bar "
        "and answer within a minute.",
        "{0} quiere usar tus pantallas. Pulsa el icono de Extend Display en la barra "
        "y responde antes de un minuto.",
    ),
    "yes": ("Yes", "Sí"),
    "no": ("No", "No"),
    "checking": ("Checking what is missing. Nothing changes yet.",
                 "Comprobando qué falta. Todavía no cambia nada."),
    "ask_host": (
        "Which computer's screens do you want to use? (name or number; "
        "Enter if this computer only lends)",
        "¿Las pantallas de qué equipo quieres usar? (nombre o número; "
        "Intro si este equipo solo presta)",
    ),
    "ask_other_host": (
        "Which computer's screens do you want to use? (name or number; "
        "Enter to keep {0})",
        "¿Las pantallas de qué equipo quieres usar? (nombre o número; "
        "Intro para seguir con {0})",
    ),
    "disconnect_first": (
        "You are connected to {0}. Disconnect before choosing another computer.",
        "Hay una conexión con {0}. Desconecta antes de elegir otro equipo.",
    ),
    "bad_host": ("That is not a valid SSH destination.", "Ese destino SSH no es válido."),
    "plan": ("These are all the changes:", "Estos son todos los cambios:"),
    "here": ("On this computer:", "En este equipo:"),
    "there": ("On {0}:", "En {0}:"),
    "do_sunshine": (
        "Install Sunshine, to send the picture. Its general service stays off and "
        "your ~/.config/sunshine is not touched.",
        "Instalar Sunshine, para enviar la imagen. Su servicio general no se activa y "
        "no se toca tu ~/.config/sunshine.",
    ),
    "do_moonlight": ("Install Moonlight (moonlight-qt), to show the picture.",
                     "Instalar Moonlight (moonlight-qt), para mostrar la imagen."),
    "do_plugin": ("Add and enable this plugin, from {0}.",
                  "Añadir y activar este plugin, desde {0}."),
    "do_update": ("Update this plugin: its version does not match this computer's.",
                  "Actualizar este plugin: su versión no coincide con la de este equipo."),
    "do_firewall_open": (
        "Open ports in the firewall (ufw) only for {0} ({1}): 3 TCP and 3 UDP for each "
        "screen it lends. Old rules of this plugin are removed.",
        "Abrir puertos en el cortafuegos (ufw) solo para {0} ({1}): 3 TCP y 3 UDP por "
        "cada pantalla que preste. Se quitan las reglas antiguas de este plugin.",
    ),
    "do_firewall_close": ("Remove firewall rules of this plugin that are no longer needed.",
                          "Quitar reglas del cortafuegos de este plugin que ya no hacen falta."),
    "password": ("sudo may ask for your password here; this plugin never sees it.",
                 "sudo puede pedirte la contraseña aquí; el plugin no la ve."),
    "tailscale_bypass": (
        "No firewall rule is needed: traffic from {0} arrives over Tailscale, which "
        "accepts it before ufw looks at it.",
        "No hace falta ninguna regla de cortafuegos: el tráfico de {0} llega por "
        "Tailscale, que lo acepta antes de que ufw lo mire.",
    ),
    "no_address": (
        "The address of {0} could not be found, so no firewall rule can be made.",
        "No se ha podido averiguar la dirección de {0}: no se puede crear la regla del "
        "cortafuegos.",
    ),
    "confirm": ("Make these changes?", "¿Hacer estos cambios?"),
    "cancelled": ("Nothing was changed.", "No se ha cambiado nada."),
    "nothing": ("Nothing is missing.", "No falta nada."),
    "failed": ("That step did not work. Nothing else was done; you can run Prepare again.",
               "Ese paso no ha funcionado. No se ha hecho nada más; puedes repetir Preparar."),
    "not_enabled": (
        "The plugin was copied to {0} but not enabled. Enable it there with: "
        "omarchy plugin enable halprez.extend-display",
        "El plugin se ha copiado en {0} pero no se ha activado. Actívalo allí con: "
        "omarchy plugin enable halprez.extend-display",
    ),
    "still_outdated": (
        "The versions still do not match. Update the plugin on this computer: "
        "omarchy plugin update halprez.extend-display",
        "Las versiones siguen sin coincidir. Actualiza el plugin en este equipo: "
        "omarchy plugin update halprez.extend-display",
    ),
    "not_omarchy": ("{0} does not look like an Omarchy computer.",
                    "{0} no parece un equipo con Omarchy."),
    "ssh_trust": (
        "This computer does not know {0} yet. ssh will now show its fingerprint and ask. "
        "Answer yes only if it matches the one shown there by:\n"
        "  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub",
        "Este equipo todavía no conoce a {0}. Ahora ssh mostrará su huella y preguntará. "
        "Responde «yes» solo si coincide con la que muestra allí:\n"
        "  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub",
    ),
    "ssh_changed": (
        "The key of {0} has CHANGED since the last time. If you know why (for example, it "
        "was reinstalled), forget the old one with: ssh-keygen -R <name>",
        "La clave de {0} ha CAMBIADO desde la última vez. Si sabes por qué (por ejemplo, "
        "se reinstaló), olvida la anterior con: ssh-keygen -R <nombre>",
    ),
    "ssh_denied": (
        "{0} answers, but does not let you in without a password. On {0}, do one of:\n"
        "  Tailscale SSH:   sudo tailscale set --ssh\n"
        "  OpenSSH:         omarchy setup security sshd   (paste this computer's public key,\n"
        "                   shown here by: cat ~/.ssh/id_ed25519.pub ; "
        "if there is none: ssh-keygen -t ed25519)\n"
        "If your key has a passphrase, load it first with: ssh-add\n"
        "Then run Prepare again.",
        "{0} responde, pero no te deja entrar sin contraseña. En {0}, haz una de estas:\n"
        "  Tailscale SSH:   sudo tailscale set --ssh\n"
        "  OpenSSH:         omarchy setup security sshd   (pega la clave pública de este "
        "equipo,\n"
        "                   que aquí se ve con: cat ~/.ssh/id_ed25519.pub ; "
        "si no hay: ssh-keygen -t ed25519)\n"
        "Si tu clave tiene contraseña, cárgala antes con: ssh-add\n"
        "Después repite Preparar.",
    ),
    "ssh_unreachable": (
        "{0} cannot be reached by SSH. Check that it is on and the name is right. If it "
        "has no SSH service, on {0} do one of:\n"
        "  Tailscale SSH:   sudo tailscale set --ssh\n"
        "  OpenSSH:         omarchy setup security sshd\n"
        "Then run Prepare again.",
        "No se llega a {0} por SSH. Comprueba que está encendido y que el nombre es "
        "correcto. Si no tiene servicio SSH, en {0} haz una de estas:\n"
        "  Tailscale SSH:   sudo tailscale set --ssh\n"
        "  OpenSSH:         omarchy setup security sshd\n"
        "Después repite Preparar.",
    ),
    "ssh_said": ("ssh said: {0}", "ssh dijo: {0}"),
    "offer_failed": (
        "Everything is installed, but reading what {0} lends failed ({1}).",
        "Todo está instalado, pero no se ha podido leer lo que presta {0} ({1}).",
    ),
    "offer_no_graphical_session": (
        "Log in to the desktop on {0} (only one session) and run Prepare again.",
        "Inicia sesión en el escritorio de {0} (una sola sesión) y repite Preparar.",
    ),
    "ready": ("Ready: {0} answers and lends {1} screen(s).",
              "Listo: {0} responde y presta {1} pantalla(s)."),
    "next_connect": ("Open the panel, choose the screens in “Use” and press Connect.",
                     "Abre el panel, elige las pantallas en «Usar» y pulsa Conectar."),
    "next_lend": (
        "Now, on {0}: open the panel, tab “Lend”, and switch on a screen. Then connect "
        "here.",
        "Ahora, en {0}: abre el panel, pestaña «Prestar», y activa una pantalla. Después "
        "conecta aquí.",
    ),
    "next_firewall": (
        "The firewall is not open yet: after lending, run Prepare here once more.",
        "El cortafuegos aún no está abierto: después de prestar, repite Preparar aquí.",
    ),
    "next_lender": (
        "To lend a screen, open the panel, tab “Lend”. The other computer must be able "
        "to reach this one by SSH (Tailscale SSH, or: omarchy setup security sshd).",
        "Para prestar una pantalla, abre el panel, pestaña «Prestar». El otro equipo debe "
        "poder entrar aquí por SSH (Tailscale SSH, o: omarchy setup security sshd).",
    ),
    "remove_nothing": ("There is nothing to remove.", "No hay nada que quitar."),
    "remove_plan": ("This will be removed from this computer:",
                    "Se quitará de este equipo:"),
    "remove_rules": ("{0} firewall rule(s) added by this plugin.",
                     "{0} regla(s) del cortafuegos añadidas por este plugin."),
    "remove_state": (
        "Its settings, pairings and logs ({0}).",
        "Sus ajustes, emparejamientos y registros ({0}).",
    ),
    "remove_kept": (
        "Whatever was there before stays. Packages, and what was put on the other "
        "computer, are asked about one by one.",
        "Lo que ya existía se queda. Por los paquetes, y por lo que se puso en el otro "
        "equipo, se pregunta uno a uno.",
    ),
    "remove_cuts_own": (
        "The connection with {0} will be cut.",
        "Se cortará la conexión con {0}.",
    ),
    "remove_cuts_holder": (
        "{0} is using your screens: that connection will be cut.",
        "{0} está usando tus pantallas: se cortará esa conexión.",
    ),
    "remove_confirm": ("Remove it?", "¿Quitarlo?"),
    "remove_failed": (
        "That did not work. The record is kept, so you can run Remove again.",
        "Eso no ha funcionado. Se conserva el registro: puedes repetir Quitar.",
    ),
    "ask_drop": ("Prepare installed {0} here. Uninstall it?",
                 "Preparar instaló {0} aquí. ¿Desinstalarlo?"),
    "ask_peer_plugin": (
        "Prepare added this plugin on {0}. Remove it there, with its data and firewall "
        "rules? Any screen connection it has will be cut.",
        "Preparar añadió este plugin en {0}. ¿Quitarlo de allí, con sus datos y reglas "
        "del cortafuegos? Se cortarán las conexiones de pantallas que tenga.",
    ),
    "ask_peer_drop": ("Prepare installed {1} on {0}. Uninstall it there?",
                      "Preparar instaló {1} en {0}. ¿Desinstalarlo allí?"),
    "peer_manual": (
        "{0} could not be reached. What Prepare put there can be removed on it with:",
        "No se llega a {0}. Lo que Preparar puso allí se puede quitar en él con:",
    ),
    "peer_unclean": (
        "The cleanup on {0} did not finish, so the plugin stays there with its data and "
        "firewall rules. Finish it there with:\n  {1}",
        "La limpieza en {0} no ha terminado: el plugin se queda allí con sus datos y "
        "reglas del cortafuegos. Termínala allí con:\n  {1}",
    ),
    "peer_remains": ("Left on {0}: {1}.", "Queda en {0}: {1}."),
    "removed": (
        "Done. The plugin itself is still installed: omarchy plugin remove "
        "halprez.extend-display",
        "Hecho. El plugin sigue instalado: omarchy plugin remove halprez.extend-display",
    ),
}
