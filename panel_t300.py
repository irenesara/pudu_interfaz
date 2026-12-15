"""
panel_t300.py — Abre el Panel T300 conectado al broker por MQTT normal (puerto 1883).

Una página web no puede hablar MQTT «normal» (TCP) por sí sola, así que este programa
hace de intermediario: se conecta al broker con paho-mqtt y le pasa los mensajes al
panel que se abre en el navegador (http://localhost:8050).

Uso (en la carpeta donde está «Panel T300.html»):
    pip install paho-mqtt
    python panel_t300.py --broker 10.10.70.180
Opciones: --puerto 1883  --usuario pd  --clave pd  --web 8050
Para pararlo: Ctrl + C en esta ventana.
"""
import argparse, json, os, queue, re, shutil, subprocess, threading, time, uuid, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

import paho.mqtt.client as mqtt

CARPETA = os.path.dirname(os.path.abspath(__file__))
PAGINA = os.path.join(CARPETA, "Panel T300.html")

oyentes, oyentes_lock = [], threading.Lock()
estado = {"conectado": False, "broker": "", "error": "", "temas": set()}
cliente = {"c": None}


def emitir(evento):
    """Manda un evento a todos los paneles abiertos."""
    with oyentes_lock:
        for q in list(oyentes):
            try:
                q.put_nowait(evento)
            except queue.Full:
                pass


def estado_evento():
    return {"type": "status", "connected": estado["conectado"], "broker": estado["broker"], "error": estado["error"]}


def parar(c):
    """Para del todo un cliente MQTT (sin reintentos)."""
    def _p():
        try:
            c.disconnect()
        except Exception:
            pass
        try:
            c.loop_stop()
        except Exception:
            pass
    threading.Thread(target=_p, daemon=True).start()


def conectar(host, puerto, usuario, clave):
    viejo = cliente["c"]
    cliente["c"] = None
    if viejo:
        parar(viejo)
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="panel-" + uuid.uuid4().hex[:6])
    if usuario:
        c.username_pw_set(usuario, clave or None)

    def al_conectar(cl, ud, flags, rc, props=None):
        if cl is not cliente["c"]:          # cliente antiguo: que no siga intentando
            parar(cl)
            return
        ok = not rc.is_failure if hasattr(rc, "is_failure") else rc == 0
        estado["conectado"] = ok
        if ok:
            estado["error"] = ""
            print(f"Conectado al broker {host}:{puerto}")
            for t in estado["temas"]:
                cl.subscribe(t)
        else:
            txt = str(rc)
            clave_mal = any(k in txt.lower() for k in ("password", "authori", "not author", "bad user")) or getattr(rc, "value", 0) in (4, 5, 134, 135)
            if clave_mal:
                estado["error"] = (f"El broker {host} ha rechazado el usuario o la contraseña ('{usuario}'). "
                                   "NO se vuelve a intentar. Pide los datos correctos y ponlos en Conexión.")
            else:
                estado["error"] = f"El broker rechazó la conexión ({txt}). No se vuelve a intentar."
            print(estado["error"])
            cliente["c"] = None
            parar(cl)                        # no insistir: así no llenamos el broker de intentos
        emitir(estado_evento())

    def al_desconectar(cl, ud, flags, rc, props=None):
        if cl is not cliente["c"]:
            return
        estado["conectado"] = False
        estado["error"] = "" if rc == 0 else "Conexión perdida; reintentando…"
        emitir(estado_evento())

    def al_recibir(cl, ud, msg):
        if cl is not cliente["c"]:
            return
        emitir({"type": "msg", "topic": msg.topic, "payload": msg.payload.decode("utf-8", "replace")})

    c.on_connect, c.on_disconnect, c.on_message = al_conectar, al_desconectar, al_recibir
    c.reconnect_delay_set(2, 30)
    estado.update(broker=f"{host}:{puerto}", conectado=False, error="")
    cliente["c"] = c
    try:
        c.connect_async(host, int(puerto), 15)
        c.loop_start()
        print(f"Conectando a {host}:{puerto} …")
    except Exception as e:
        estado["error"] = f"No se pudo conectar: {e}"
        print(estado["error"])
    emitir(estado_evento())


def comprobar_broker(host, puerto, usuario, clave, espera=2.5):
    """Comprueba brevemente si hay un broker MQTT en host:puerto y si publica algún robot VDA."""
    res = {"broker_ok": False, "error": "", "topics": set(), "robots": {}}
    listo = threading.Event()
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="probe-" + uuid.uuid4().hex[:6])
    if usuario:
        c.username_pw_set(usuario, clave or None)

    def _conn(cl, ud, flags, rc, props=None):
        ok = not rc.is_failure if hasattr(rc, "is_failure") else rc == 0
        res["broker_ok"] = ok
        if ok:
            cl.subscribe([("VDA/#", 0), ("+/+/+/+/robot/connection", 0), ("+/+/+/+/connection", 0)])
        else:
            res["error"] = f"Conexión rechazada ({rc})"
            listo.set()

    def _msg(cl, ud, msg):
        res["topics"].add(msg.topic)
        partes = msg.topic.split("/")
        if len(partes) >= 5:
            rid = "/".join(partes[:4])
            if partes[-1] == "connection":
                try:
                    st = json.loads(msg.payload.decode("utf-8", "replace")).get("connectionState", "?")
                except Exception:
                    st = "?"
                res["robots"][rid] = st
            elif rid not in res["robots"]:
                res["robots"][rid] = "activo"

    c.on_connect, c.on_message = _conn, _msg
    try:
        c.connect_async(host, int(puerto), 10)
        c.loop_start()
        listo.wait(timeout=espera)
        if not res["broker_ok"] and not res["error"]:
            res["error"] = "Sin respuesta (tiempo agotado)"
    except Exception as e:
        res["error"] = str(e)
    finally:
        try:
            c.disconnect()
        except Exception:
            pass
        try:
            c.loop_stop()
        except Exception:
            pass
    return {"ok": True, "host": f"{host}:{puerto}", "broker_ok": res["broker_ok"], "error": res["error"],
            "topics": sorted(res["topics"])[:30], "robots": res["robots"]}


def buscar_adb():
    """Busca adb.exe en PATH, en la carpeta del panel (platform-tools) o en Android SDK."""
    encontrado = shutil.which("adb")
    if encontrado:
        return encontrado
    candidatos = [
        os.path.join(CARPETA, "platform-tools", "adb.exe"),
        os.path.join(CARPETA, "adb.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe"),
        r"C:\Program Files (x86)\PuduInstaller\adb\windows\adb.exe",
        r"C:\Program Files\PuduInstaller\adb\windows\adb.exe",
    ]
    for p in candidatos:
        if p and os.path.isfile(p):
            return p
    return None


def _run_adb(adb, args, timeout=5):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run([adb, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=flags)


def consultar_robot_adb(destino="10.10.70.240:5555"):
    """Consulta por ADB la Wi-Fi, IP del robot y mqtt_host de /sdcard/pudu/vda/config.ini."""
    destino = (destino or "").strip() or "10.10.70.240:5555"
    if ":" not in destino:
        destino += ":5555"
    if not re.fullmatch(r"[A-Za-z0-9.\-]+:\d{1,5}", destino):
        return {"ok": False, "error": "Destino ADB no válido (usa IP:5555)."}
    adb = buscar_adb()
    if not adb:
        return {"ok": False, "error": "No encuentro adb.exe. Instala platform-tools (o descomprímelo en esta carpeta)."}
    try:
        conn = _run_adb(adb, ["connect", destino], timeout=6)
        salida_conn = (conn.stdout + "\n" + conn.stderr).strip()
        if conn.returncode != 0 or any(k in salida_conn.lower() for k in ("cannot connect", "unable to connect", "failed", "refused")):
            return {"ok": False, "destino": destino, "error": f"No se pudo conectar por ADB a {destino}: {salida_conn}"}

        cfg_r = _run_adb(adb, ["-s", destino, "shell", "cat", "/sdcard/pudu/vda/config.ini"], timeout=5)
        cfg_txt = cfg_r.stdout if cfg_r.returncode == 0 else ""
        datos = {}
        for linea in cfg_txt.splitlines():
            m = re.match(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.+?)\s*$", linea)
            if m:
                datos[m.group(1)] = m.group(2)

        ip_r = _run_adb(adb, ["-s", destino, "shell", "ip", "-4", "addr", "show", "wlan0"], timeout=5)
        ip_m = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", ip_r.stdout or "")
        robot_ip = ip_m.group(1) if ip_m else ""

        wifi_r = _run_adb(adb, ["-s", destino, "shell", "dumpsys", "wifi"], timeout=6)
        wifi_txt = wifi_r.stdout or ""
        ssid = ""
        for pat in (r'mWifiInfo\s+SSID:\s*"?([^",\r\n]+)"?', r'WifiInfo\s+SSID:\s*"?([^",\r\n]+)"?', r'\bSSID:\s*"?([^",\r\n]+)"?'):
            for mm in re.finditer(pat, wifi_txt):
                val = mm.group(1).strip()
                if val and val.lower() not in ("<unknown ssid>", "none", "null"):
                    ssid = val
                    break
            if ssid:
                break

        return {
            "ok": True,
            "destino": destino,
            "adb": adb,
            "robot_ip": robot_ip,
            "wifi_ssid": ssid,
            "mqtt_host": datos.get("mqtt_host", ""),
            "mqtt_port": datos.get("mqtt_port", ""),
            "serial": datos.get("serialNumber", ""),
            "config_ok": bool(cfg_txt.strip()),
            "config_err": "" if cfg_txt.strip() else (cfg_r.stderr or cfg_r.stdout or "").strip(),
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "destino": destino, "error": f"Tiempo agotado al hablar por ADB con {destino} (¿está activado «Wifi Debug model»?)."}
    except Exception as e:
        return {"ok": False, "destino": destino, "error": str(e)}


# ---------------------------------------------------------------------------
#  Pestaña «Robot por ADB»: solo órdenes de una lista cerrada (nada de shell libre)
# ---------------------------------------------------------------------------
CFG_ROBOT = "/sdcard/pudu/vda/config.ini"
PKG_VDA = "com.pudutech.adapter.vd5050"
COPIAS = os.path.join(CARPETA, "copias_config_robot")


def _destino(d):
    t = (d.get("target") or "10.10.70.240:5555").strip()
    if ":" not in t:
        t += ":5555"
    if not re.fullmatch(r"[A-Za-z0-9.\-]+:\d{1,5}", t):
        raise ValueError("Destino ADB no válido (usa IP:5555).")
    return t


def _sh(adb, t, *args, timeout=8):
    r = _run_adb(adb, ["-s", t, "shell", *args], timeout=timeout)
    return (r.stdout or "").strip(), (r.stderr or "").strip(), r.returncode


def _conectado(adb, t):
    r = _run_adb(adb, ["devices"], timeout=5)
    for linea in (r.stdout or "").splitlines():
        partes = linea.split()
        if len(partes) >= 2 and partes[0] == t:
            return partes[1] == "device"
    return False


def _asegurar(adb, t):
    if _conectado(adb, t):
        return
    r = _run_adb(adb, ["connect", t], timeout=8)
    txt = ((r.stdout or "") + (r.stderr or "")).strip()
    if not _conectado(adb, t):
        if "10061" in txt or "refused" in txt.lower() or "deneg" in txt.lower():
            raise RuntimeError(f"El robot ({t}) rechaza la conexión: activa «Wifi Debug model» en su pantalla de depuración.")
        raise RuntimeError(f"No se pudo conectar por ADB a {t}: {txt or 'sin respuesta'}")


def _parse_cfg(txt):
    datos = {}
    for linea in txt.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$", linea)
        if m:
            datos[m.group(1)] = m.group(2)
    return datos


def _copia_config(adb, t):
    os.makedirs(COPIAS, exist_ok=True)
    nombre = time.strftime("config_%Y%m%d_%H%M%S.ini")
    ruta = os.path.join(COPIAS, nombre)
    r = _run_adb(adb, ["-s", t, "pull", CFG_ROBOT, ruta], timeout=10)
    if r.returncode != 0 or not os.path.isfile(ruta):
        raise RuntimeError("No se pudo guardar la copia: " + ((r.stderr or r.stdout or "").strip() or "error desconocido"))
    return nombre


def _lista_copias():
    if not os.path.isdir(COPIAS):
        return []
    out = []
    for n in sorted(os.listdir(COPIAS), reverse=True):
        if n.endswith(".ini"):
            ruta = os.path.join(COPIAS, n)
            try:
                host = _parse_cfg(open(ruta, encoding="utf-8", errors="replace").read()).get("mqtt_host", "")
            except Exception:
                host = ""
            out.append({"archivo": n, "mqtt_host": host})
    return out[:30]


def accion_adb(d):
    adb = buscar_adb()
    if not adb:
        return {"ok": False, "error": "No encuentro adb.exe (ni en el PATH ni en la carpeta del Pudu Installer)."}
    acc = d.get("accion", "")
    try:
        t = _destino(d)
        if acc == "desconectar":
            r = _run_adb(adb, ["disconnect", t], timeout=5)
            return {"ok": True, "texto": ((r.stdout or "") + (r.stderr or "")).strip()}
        _asegurar(adb, t)

        if acc == "conectar":
            modelo, _, _ = _sh(adb, t, "getprop", "ro.product.model")
            return {"ok": True, "texto": f"Conectado a {t}", "modelo": modelo}

        if acc == "info":
            cfg, _, _ = _sh(adb, t, "cat", CFG_ROBOT)
            datos = _parse_cfg(cfg)
            bat, _, _ = _sh(adb, t, "dumpsys", "battery")
            def campo(nombre):
                m = re.search(r"^\s*" + nombre + r":\s*(.+)$", bat, re.M)
                return m.group(1).strip() if m else ""
            estado_carga = {"2": "Cargando", "3": "Descargando", "4": "No carga", "5": "Llena"}.get(campo("status"), campo("status"))
            temp = campo("temperature")
            ipt, _, _ = _sh(adb, t, "ip", "-4", "addr", "show", "wlan0")
            ip_m = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", ipt)
            wifi, _, _ = _sh(adb, t, "dumpsys", "wifi", timeout=10)
            ssid = ""
            m = re.search(r'mWifiInfo\s+SSID:\s*"?([^",\r\n]+)"?', wifi) or re.search(r'\bSSID:\s*"?([^",\r\n]+)"?', wifi)
            if m and m.group(1).strip().lower() not in ("<unknown ssid>", "none", "null"):
                ssid = m.group(1).strip()
            fecha, _, _ = _sh(adb, t, "date")
            android, _, _ = _sh(adb, t, "getprop", "ro.build.version.release")
            modelo, _, _ = _sh(adb, t, "getprop", "ro.product.model")
            df, _, _ = _sh(adb, t, "df", "-h", "/sdcard")
            pid, _, _ = _sh(adb, t, "pidof", PKG_VDA)
            ver, _, _ = _sh(adb, t, "dumpsys", "package", PKG_VDA, timeout=10)
            vm = re.search(r"versionName=(\S+)", ver)
            cfg_ls, _, _ = _sh(adb, t, "ls", "-l", CFG_ROBOT)
            hist, _, _ = _sh(adb, t, "ls", "-l", f"/sdcard/Android/data/{PKG_VDA}/files/MqttConnection/")
            return {"ok": True, "config": cfg, "mqtt_host": datos.get("mqtt_host", ""), "mqtt_port": datos.get("mqtt_port", ""),
                    "mqtt_user": datos.get("mqtt_username", ""), "client_id": datos.get("mqtt_client_id", ""),
                    "serial": datos.get("serialNumber", ""), "state_freq": datos.get("state_report_frequency", ""),
                    "vis_freq": datos.get("visualization_report_frequency", ""),
                    "bateria": campo("level"), "carga": estado_carga,
                    "temperatura": (f"{int(temp)/10:.1f} °C" if int(temp) >= 100 else f"{int(temp)} °C") if temp.isdigit() else temp,
                    "ip": ip_m.group(1) if ip_m else "", "wifi": ssid, "fecha": fecha, "android": android, "modelo": modelo,
                    "espacio": df.splitlines()[-1] if df else "", "vda_abierta": bool(pid.strip()),
                    "vda_version": vm.group(1) if vm else "", "config_fecha": cfg_ls, "historial": hist}

        if acc == "registro":
            n = max(100, min(int(d.get("lineas") or 1000), 20000))
            palabras = [w for w in re.split(r"\s+", (d.get("filtro") or "").strip()) if w][:8]
            r = _run_adb(adb, ["-s", t, "logcat", "-d", "-t", str(n)], timeout=20)
            lineas = (r.stdout or "").splitlines()
            if palabras:
                pat = re.compile("|".join(re.escape(w) for w in palabras), re.I)
                lineas = [l for l in lineas if pat.search(l)]
            return {"ok": True, "lineas": lineas[-600:], "total": len(lineas)}

        if acc == "pantalla":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = subprocess.run([adb, "-s", t, "exec-out", "screencap", "-p"], capture_output=True, timeout=15, creationflags=flags)
            datos = r.stdout or b""
            if not datos.startswith(b"\x89PNG"):
                return {"ok": False, "error": "El robot no ha devuelto una imagen: " + (r.stderr or b"").decode("utf-8", "replace")[:200]}
            import base64
            return {"ok": True, "png": base64.b64encode(datos).decode("ascii")}

        if acc == "tocar":
            x, y = int(d["x"]), int(d["y"])
            if not (0 <= x <= 5000 and 0 <= y <= 5000):
                raise ValueError("Coordenadas fuera de rango")
            _sh(adb, t, "input", "tap", str(x), str(y))
            return {"ok": True}

        if acc == "deslizar":
            v = [int(d[k]) for k in ("x1", "y1", "x2", "y2")]
            if not all(0 <= c <= 5000 for c in v):
                raise ValueError("Coordenadas fuera de rango")
            _sh(adb, t, "input", "swipe", *map(str, v), "300")
            return {"ok": True}

        if acc == "joystick":
            # Un «empujón» corto: pone el dedo en el centro del joystick, lo lleva en una dirección
            # durante ms milisegundos y lo suelta. Al soltar, el joystick vuelve al centro y el robot para.
            cx, cy, dx, dy = int(d["cx"]), int(d["cy"]), int(d["dx"]), int(d["dy"])
            ms = max(100, min(int(d.get("ms") or 350), 600))
            if not (0 <= cx <= 5000 and 0 <= cy <= 5000 and abs(dx) <= 400 and abs(dy) <= 400):
                raise ValueError("Coordenadas del joystick fuera de rango")
            _sh(adb, t, "input", "swipe", str(cx), str(cy), str(cx + dx), str(cy + dy), str(ms), timeout=5)
            return {"ok": True}

        if acc == "tecla":
            codigo = {"atras": "4", "inicio": "3"}.get(d.get("tecla"))
            if not codigo:
                raise ValueError("Tecla no permitida")
            _sh(adb, t, "input", "keyevent", codigo)
            return {"ok": True}

        if acc == "abrir_vda":
            _sh(adb, t, "monkey", "-p", PKG_VDA, "-c", "android.intent.category.LAUNCHER", "1")
            return {"ok": True, "texto": "Abriendo la pantalla de VDA5050 en el robot."}

        if acc == "copia":
            return {"ok": True, "archivo": _copia_config(adb, t), "copias": _lista_copias()}

        if acc == "copias":
            return {"ok": True, "copias": _lista_copias()}

        # ---- Acciones que cambian el robot: exigen confirmación explícita ----
        if d.get("confirmo") != "SI":
            return {"ok": False, "error": "Falta la confirmación."}

        if acc == "cambiar_broker":
            host = (d.get("host") or "").strip()
            puerto = str(d.get("puerto") or "1883").strip()
            if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host) or not puerto.isdigit():
                raise ValueError("IP o puerto no válidos.")
            cfg, err, rc = _sh(adb, t, "cat", CFG_ROBOT)
            if rc != 0 or "mqtt_host" not in cfg:
                raise RuntimeError("No se pudo leer el config.ini del robot: " + (err or cfg))
            copia = _copia_config(adb, t)
            nuevo = re.sub(r"(?m)^(\s*mqtt_host\s*=).*$", r"\g<1> " + host, cfg)
            nuevo = re.sub(r"(?m)^(\s*mqtt_port\s*=).*$", r"\g<1> " + puerto, nuevo)
            tmp = os.path.join(COPIAS, "_nuevo_config.tmp")
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(nuevo.replace("\r\n", "\n") + "\n")
            r = _run_adb(adb, ["-s", t, "push", tmp, CFG_ROBOT], timeout=15)
            if r.returncode != 0:
                raise RuntimeError("No se pudo subir el config.ini: " + (r.stderr or r.stdout))
            return {"ok": True, "copia": copia, "texto": f"config.ini cambiado a {host}:{puerto}. Copia de antes: {copia}. Reinicia el robot (o sal y entra en VDA5050 → Conectar MQTT) para aplicarlo.", "copias": _lista_copias()}

        if acc == "restaurar":
            nombre = os.path.basename(d.get("archivo") or "")
            ruta = os.path.join(COPIAS, nombre)
            if not nombre.endswith(".ini") or not os.path.isfile(ruta):
                raise ValueError("Esa copia no existe.")
            r = _run_adb(adb, ["-s", t, "push", ruta, CFG_ROBOT], timeout=15)
            if r.returncode != 0:
                raise RuntimeError("No se pudo subir la copia: " + (r.stderr or r.stdout))
            return {"ok": True, "texto": f"Restaurada {nombre}. Reinicia el robot para aplicarla."}

        if acc == "reiniciar":
            _run_adb(adb, ["-s", t, "reboot"], timeout=10)
            return {"ok": True, "texto": "El robot se está reiniciando. Después, activa «Wifi Debug model» y entra en VDA5050."}

        if acc == "cerrar_vda":
            _sh(adb, t, "am", "force-stop", PKG_VDA)
            return {"ok": True, "texto": "App de VDA5050 cerrada: el robot se ha desconectado del broker."}

        return {"ok": False, "error": "Acción desconocida."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Tiempo agotado hablando con el robot por ADB (¿sigue encendido y con «Wifi Debug model»?)."}
    except (ValueError, KeyError, RuntimeError) as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": f"Error: {e}"}


class Manejador(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def responder(self, codigo, datos, tipo="application/json"):
        cuerpo = datos if isinstance(datos, bytes) else json.dumps(datos).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def leer_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(PAGINA, "rb") as f:
                return self.responder(200, f.read(), "text/html; charset=utf-8")
        if self.path == "/api/hello":
            return self.responder(200, {"ok": True, **estado_evento(), "defaults": DEFAULTS})
        if self.path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q = queue.Queue(maxsize=2000)
            with oyentes_lock:
                oyentes.append(q)
            q.put(estado_evento())
            try:
                while True:
                    try:
                        ev = q.get(timeout=15)
                        self.wfile.write(b"data: " + json.dumps(ev).encode("utf-8") + b"\n\n")
                    except queue.Empty:
                        self.wfile.write(b": latido\n\n")
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                with oyentes_lock:
                    if q in oyentes:
                        oyentes.remove(q)
            return
        self.responder(404, {"error": "no existe"})

    def do_POST(self):
        try:
            d = self.leer_json()
        except Exception:
            return self.responder(400, {"error": "JSON no válido"})
        if self.path == "/api/connect":
            ahora = time.time()
            if ahora - estado.get("ult_conn", 0) < 3:
                return self.responder(429, {"error": "Espera unos segundos antes de volver a conectar"})
            estado["ult_conn"] = ahora
            conectar(d.get("host") or DEFAULTS["host"], d.get("port") or 1883, d.get("user", ""), d.get("pass", ""))
            return self.responder(200, {"ok": True})
        if self.path == "/api/subscribe":
            c = cliente["c"]
            for t in d.get("unsubscribe", []):
                estado["temas"].discard(t)
                if c: c.unsubscribe(t)
            for t in d.get("topics", []):
                estado["temas"].add(t)
                if c and estado["conectado"]: c.subscribe(t)
            return self.responder(200, {"ok": True})
        if self.path == "/api/publish":
            c = cliente["c"]
            if not c or not estado["conectado"]:
                return self.responder(503, {"error": "Sin conexión con el broker"})
            info = c.publish(d["topic"], d.get("payload", ""), qos=int(d.get("qos", 0)))
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                msg_err = f"Error al publicar en {d['topic']} (rc={info.rc})"
                print(msg_err)
                return self.responder(502, {"error": msg_err})
            print("Enviado a", d["topic"])
            return self.responder(200, {"ok": True})
        if self.path == "/api/disconnect":
            c = cliente["c"]
            cliente["c"] = None
            if c:
                parar(c)
            estado.update(conectado=False, error="")
            emitir(estado_evento())
            return self.responder(200, {"ok": True})
        if self.path == "/api/probe":
            host = (d.get("host") or "").strip()
            if not host:
                return self.responder(400, {"error": "Falta la IP del broker"})
            return self.responder(200, comprobar_broker(host, d.get("port") or 1883, d.get("user", ""), d.get("pass", "")))
        if self.path == "/api/adb":
            return self.responder(200, accion_adb(d))
        if self.path == "/api/adb_info":
            return self.responder(200, consultar_robot_adb(d.get("target") or "10.10.70.240:5555"))
        self.responder(404, {"error": "no existe"})


def main():
    global DEFAULTS
    ap = argparse.ArgumentParser(description="Panel T300 por MQTT normal")
    ap.add_argument("--broker", default="10.10.70.180", help="IP del broker de clase")
    ap.add_argument("--puerto", type=int, default=1883)
    ap.add_argument("--usuario", default="pd")
    ap.add_argument("--clave", default="pd")
    ap.add_argument("--web", type=int, default=8050, help="puerto de la página en este ordenador")
    ap.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    ap.add_argument("--pagina", default="Panel T300.html", help="archivo HTML del panel que se abre")
    a = ap.parse_args()
    global PAGINA
    PAGINA = os.path.join(CARPETA, os.path.basename(a.pagina))
    if not os.path.exists(PAGINA):
        raise SystemExit(f"No encuentro «Panel T300.html» en {CARPETA}")
    DEFAULTS = {"host": a.broker, "port": a.puerto, "user": a.usuario, "pass": a.clave}
    url = f"http://localhost:{a.web}/"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.web), Manejador)
    except OSError:
        print("Ya hay otro Panel T300 abierto en este ordenador. Uso ese y no abro otra conexión.")
        webbrowser.open(url)
        return
    conectar(a.broker, a.puerto, a.usuario, a.clave)
    print(f"Panel abierto en {url}  (Ctrl + C para salir)")
    if not a.no_abrir:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nAdiós.")
    finally:
        c = cliente["c"]
        if c:
            c.loop_stop(); c.disconnect()


DEFAULTS = {}
if __name__ == "__main__":
    main()
