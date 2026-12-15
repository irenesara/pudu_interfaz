"""
robot_de_mentira.py — Un T300 «de mentira» para practicar VDA5050 sin el robot.

Usa los mismos temas que el robot de clase (manual VDA5050 de Pudu, archivo config.ini):
    VDA/V2.0.0/T300/001/robot/connection      en línea / desconectado
    VDA/V2.0.0/T300/001/robot/state           estado completo (tarea, batería, errores…)
    VDA/V2.0.0/T300/001/robot/visualization   posición y velocidad
    VDA/V2.0.0/T300/001/robot/factsheet       ficha técnica (cuando se pide)
y escucha:
    VDA/V2.0.0/T300/001/robot/order           órdenes de movimiento
    VDA/V2.0.0/T300/001/robot/instantActions  pausar, reanudar, cancelar, subir/bajar, ficha…

Cuando recibe una orden, «va» hasta el último punto a 0,5 m/s. No mueve nada de verdad.
Si algo no se puede hacer, responde con los mismos códigos de error que el robot real (900xx).

Uso:
    pip install paho-mqtt
    python robot_de_mentira.py --broker 127.0.0.1
"""
import argparse, json, math, threading, time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

FABRICANTE, SERIE, VERSION = "T300", "001", "1.0.23"
BASE = f"VDA/V2.0.0/{FABRICANTE}/{SERIE}/robot"
MAPA = "0#0#gonvicire"
VELOCIDAD, GIRO = 0.5, 1.2   # m/s, rad/s

robot = {"x": 0.03, "y": -0.01, "theta": 0.03, "v": 0.0, "bateria": 99.0, "orden": "", "cola": [], "espera": 0.0,
         "ultimo_nodo": "Base", "seq": 0, "pausa": False, "elevador": False, "acciones": [], "error": None,
         "ruedas_bloqueadas": False}
bloqueo = threading.Lock()
cabecera = {"n": 0}


def ahora():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def mensaje(**datos):
    cabecera["n"] += 1
    return {"headerId": cabecera["n"], "timestamp": ahora(), "version": VERSION,
            "manufacturer": FABRICANTE, "serialNumber": SERIE, **datos}


def tema(nombre):
    return f"{BASE}/{nombre}"


def poner_error(codigo, texto):
    robot["error"] = {"errorType": codigo, "errorLevel": "WARNING", "errorDescription": texto,
                      "errorReferences": [], "_hasta": time.time() + 8}
    print(f"  Error {codigo}: {texto}")


def estado():
    r = robot
    pendientes = [{"nodeId": n["nombre"], "sequenceId": n["seq"], "released": True, "nodeDescription": n["accion"] or "Paso",
                   "nodePosition": {"x": n["x"], "y": n["y"], "theta": n["th"], "mapId": MAPA}} for n in r["cola"]]
    tramos, previo = [], r["ultimo_nodo"]
    for n in r["cola"]:
        tramos.append({"edgeId": f"{previo}-{n['nombre']}", "sequenceId": n["seq"] - 1, "released": True})
        previo = n["nombre"]
    errores = []
    if r["error"] and r["error"]["_hasta"] > time.time():
        errores = [{k: v for k, v in r["error"].items() if not k.startswith("_")}]
    return mensaje(
        orderId=r["orden"], orderUpdateId=0, zoneSetId="", lastNodeId=r["ultimo_nodo"], lastNodeSequenceId=r["seq"],
        driving=r["v"] > 0.01, paused=r["pausa"], newBaseRequest=False, operatingMode="AUTOMATIC",
        nodeStates=pendientes,
        edgeStates=tramos,
        actionStates=r["acciones"], errors=errores, information=[],
        loads=[{"loadId": "estanteria-1", "loadType": "estantería"}] if r["elevador"] else [],
        agvPosition={"x": round(r["x"], 3), "y": round(r["y"], 3), "theta": round(r["theta"], 3), "mapId": MAPA,
                     "mapDescription": "", "positionInitialized": True, "localizationScore": 0.93, "deviationRange": 0},
        velocity={"vx": round(r["v"], 3), "vy": 0, "omega": 0},
        batteryState={"batteryCharge": round(r["bateria"]), "batteryVoltage": 25.6, "batteryHealth": 0,
                      "charging": False, "reach": 0},
        safetyState={"eStop": "NONE", "fieldViolation": False})


def ficha():
    return mensaje(
        physicalParameters={"accelerationMax": 1.5, "angularSpeedMax": 1.2, "angularSpeedMin": 0, "decelerationMax": 1.5,
                            "heightMax": 1.35, "heightMin": 1.35, "length": 0.835, "speedMax": 1.2, "speedMin": 0.2, "width": 0.5},
        typeSpecification={"agvClass": "FORKLIFT", "agvKinematic": "DIFF", "localizationTypes": ["DMC"], "maxLoadMass": 300,
                           "navigationTypes": ["AUTONOMOUS"], "seriesDescription": SERIE, "seriesName": SERIE},
        agvGeometry=None, loadSpecification=None, localizationParameters=None, protocolFeatures=None,
        protocolLimits=None, vehicleConfig=None)


def al_conectar(cli, ud, flags, rc, props=None):
    if rc != 0:
        print("No se pudo conectar al broker:", rc)
        return
    cli.subscribe(tema("order"))
    cli.subscribe(tema("instantActions"))
    cli.publish(tema("connection"), json.dumps(mensaje(connectionState="ONLINE")), qos=1, retain=True)
    print(f"Robot de mentira en línea en {BASE}/…")


def accion_instantanea(cli, a):
    r, t = robot, a.get("actionType")
    print("Acción instantánea:", t)
    ok = True
    if t == "startPause":
        if not r["orden"]:
            poner_error("90017", "No order task is being executed"); ok = False
        elif r["pausa"]:
            poner_error("90027", "Order is already in the pause state"); ok = False
        else:
            r["pausa"] = True
    elif t == "stopPause":
        if not r["pausa"]:
            poner_error("90032", "stop pause error,order is not a pause state"); ok = False
        else:
            r["pausa"] = False
    elif t == "cancelOrder":
        if not r["orden"]:
            poner_error("90019", "No order to cancel"); ok = False
        else:
            r["orden"], r["cola"], r["v"], r["pausa"] = "", [], 0.0, False
    elif t == "pick":
        if r["elevador"]:
            poner_error("90031", "Start node with pick error, lift is already pick"); ok = False
        else:
            r["elevador"] = True
    elif t == "drop":
        r["elevador"] = False
    elif t == "lockWheel":
        r["ruedas_bloqueadas"] = True
    elif t == "unlockWheel":
        r["ruedas_bloqueadas"] = False
    elif t == "factsheetRequest":
        cli.publish(tema("factsheet"), json.dumps(ficha()))
    elif t == "switchMap":
        pass
    else:
        poner_error("90014", "Not support action"); ok = False
    r["acciones"] = [{"actionId": a.get("actionId", ""), "actionType": t, "actionStatus": "FINISHED" if ok else "FAILED",
                      "resultDescription": ""}]


def al_recibir(cli, ud, msg):
    try:
        d = json.loads(msg.payload.decode("utf-8"))
    except Exception:
        with bloqueo:
            poner_error("90028", "The json data is incorrect")
        return
    with bloqueo:
        if msg.topic.endswith("instantActions"):
            for a in d.get("actions", []):
                accion_instantanea(cli, a)
        else:
            nodos, tramos = d.get("nodes") or [], d.get("edges") or []
            if not nodos or not tramos:
                poner_error("90007", "node Or Edge is empty")
            elif robot["orden"] and d.get("orderId") != robot["orden"]:
                poner_error("90006", "newOrderId rec,But Order is Running")
            elif "nodePosition" not in nodos[-1]:
                poner_error("90012", "order's nodePosition not in map")
            else:
                # el primer nodo es donde está el robot; los demás se recorren en orden
                cola = []
                for n in nodos[1:] or nodos:
                    p = n.get("nodePosition") or {}
                    acc = (n.get("actions") or [{}])[0]
                    cola.append({"nombre": n.get("nodeId", "?"), "seq": n.get("sequenceId", 0), "x": float(p.get("x", 0)),
                                 "y": float(p.get("y", 0)), "th": float(p.get("theta", 0)),
                                 "accion": acc.get("actionType", ""), "accion_id": acc.get("actionId", "")})
                robot["orden"], robot["cola"], robot["pausa"] = d.get("orderId", ""), cola, False
                print(f"Orden {robot['orden']}: " + " → ".join(n["nombre"] + (f" ({n['accion']})" if n["accion"] else "") for n in cola))
        cli.publish(tema("state"), json.dumps(estado()))


def bucle(cli):
    t0, n = time.time(), 0
    while True:
        time.sleep(0.1)
        n += 1
        dt, t0 = time.time() - t0, time.time()
        with bloqueo:
            r, cambio = robot, False
            r["v"] = 0.0
            if r["espera"] > 0:
                r["espera"] -= dt
            elif r["cola"] and not r["pausa"]:
                n0 = r["cola"][0]
                x, y, th, nombre = n0["x"], n0["y"], n0["th"], n0["nombre"]
                dx, dy = x - r["x"], y - r["y"]
                d = math.hypot(dx, dy)
                if d > 0.02:
                    dif = (math.atan2(dy, dx) - r["theta"] + math.pi) % (2 * math.pi) - math.pi
                    if abs(dif) > 0.1:      # primero gira hacia el destino
                        r["theta"] += max(-GIRO * dt, min(GIRO * dt, dif)); r["v"] = 0.02
                    else:
                        paso = min(d, VELOCIDAD * dt)
                        r["x"] += dx / d * paso; r["y"] += dy / d * paso; r["v"] = VELOCIDAD
                else:
                    dif = (th - r["theta"] + math.pi) % (2 * math.pi) - math.pi
                    if abs(dif) > 0.05:     # al llegar, se orienta como dice el punto
                        r["theta"] += max(-GIRO * dt, min(GIRO * dt, dif)); r["v"] = 0.02
                    else:
                        r["ultimo_nodo"], r["seq"] = nombre, n0["seq"]
                        r["cola"].pop(0)
                        print("He llegado a", nombre)
                        if n0["accion"] in ("pick", "drop"):
                            if n0["accion"] == "pick" and r["elevador"]:
                                poner_error("90031", "Start node with pick error, lift is already pick")
                                estado_acc = "FAILED"
                            else:
                                r["elevador"] = n0["accion"] == "pick"
                                estado_acc = "FINISHED"
                                print("  Elevador", "arriba" if r["elevador"] else "abajo")
                            r["acciones"] = [{"actionId": n0["accion_id"], "actionType": n0["accion"],
                                              "actionStatus": estado_acc, "resultDescription": ""}]
                            r["espera"] = 2.0
                        if not r["cola"]:
                            r["orden"] = ""
                        cambio = True
            r["bateria"] = max(5.0, r["bateria"] - (0.002 if r["v"] > 0 else 0.0002))
            vis = mensaje(agvPosition={"x": round(r["x"], 3), "y": round(r["y"], 3), "theta": round(r["theta"], 3),
                                       "mapId": MAPA, "positionInitialized": True},
                          velocity={"vx": round(r["v"], 3), "vy": 0, "omega": 0})
            est = estado()
        if n % 5 == 0:                    # posición: 2 veces por segundo
            cli.publish(tema("visualization"), json.dumps(vis))
        if cambio or n % 10 == 0:         # estado: cada segundo y cuando cambia algo
            cli.publish(tema("state"), json.dumps(est))
        if n % 100 == 0:                  # latido de conexión cada 10 s
            cli.publish(tema("connection"), json.dumps(mensaje(connectionState="ONLINE")), qos=1, retain=True)


def main():
    ap = argparse.ArgumentParser(description="T300 de mentira para practicar VDA5050")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--puerto", type=int, default=1883)
    ap.add_argument("--usuario", default="pd")
    ap.add_argument("--clave", default="pd")
    a = ap.parse_args()
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="robot-de-mentira")
    cli.username_pw_set(a.usuario, a.clave)
    cli.will_set(tema("connection"), json.dumps(mensaje(connectionState="CONNECTIONBROKEN")), qos=1, retain=True)
    cli.on_connect, cli.on_message = al_conectar, al_recibir
    cli.connect(a.broker, a.puerto, 10)
    cli.loop_start()
    try:
        bucle(cli)
    except KeyboardInterrupt:
        cli.publish(tema("connection"), json.dumps(mensaje(connectionState="OFFLINE")), qos=1, retain=True).wait_for_publish(2)
        print("\nRobot de mentira apagado.")
    finally:
        cli.loop_stop()
        cli.disconnect()


if __name__ == "__main__":
    main()
