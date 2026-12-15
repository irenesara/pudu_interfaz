# Panel T300 · VDA5050

Aplicación para **ver y controlar el robot Pudu T300** del aula usando el protocolo **VDA5050** sobre **MQTT**.

![Panel T300](captura_panel.jpg)

## Qué hace

- Muestra en tiempo real el **mapa del aula** con la posición del robot, su rastro y la ruta de la tarea.
- **Batería**, modo, movimiento, localización, elevador, ruedas, tarea actual, errores (traducidos al español) y acciones.
- **Mando** (bloqueado por defecto): ir a un punto, misiones de varios puntos, pausar, reanudar, cancelar, subir/bajar elevador, bloquear ruedas.
- Lista de **todas las órdenes que recibe el robot**, de este panel o de otros ordenadores, con su resultado.
- **Estadísticas** de la sesión y exportación a CSV.
- **Modo demo** con un robot simulado para practicar sin robot ni broker.

## Cómo funciona

```
Navegador (localhost:8050) ⇄ panel_t300.py (puente, paho-mqtt) ⇄ Broker MQTT 10.10.70.180:1883 ⇄ Robot T300
```

Un navegador no puede usar MQTT por TCP directamente, así que `panel_t300.py` hace de puente entre el broker y la página.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `Abrir Panel T300 sin ADB.bat` | Arranca el panel con doble clic (Windows). |
| `panel_t300.py` | Puente MQTT ↔ navegador. |
| `Panel T300 sin ADB.html` | Interfaz del panel. |
| `robot_de_mentira.py` | Robot T300 simulado para hacer pruebas. |
| `mosquitto_clase.conf` | Ejemplo de configuración de un broker Mosquitto propio. |
| `Panel T300 - especificaciones.pdf` | Documentación completa del programa. |

## Requisitos

- Windows con **Python 3** (marcar «Add Python to PATH» al instalar).
- La librería **paho-mqtt** (el `.bat` la instala sola la primera vez).
- Estar en la misma red que el broker y el robot.

## Puesta en marcha

1. En el robot, abrir la pantalla **VDA5050** y dejarla delante.
2. Doble clic en **`Abrir Panel T300 sin ADB.bat`** (no cerrar la ventana negra).
3. Comprobar arriba **Broker: conectado** y **Robot: en línea**.
4. Para mandar órdenes, activar el interruptor del **Mando**.

Para usar otro broker: botón **Conexión** del panel, o editar la IP en el `.bat`.

## Protocolo

Temas: `VDA/V2.0.0/T300/001/robot/{state, visualization, connection, factsheet, order, instantActions}`.
Los detalles del formato de las órdenes, las acciones y los errores 900xx están en el PDF de especificaciones.

---

Proyecto de clase. Desarrollado con ayuda de IA (Claude, de Anthropic).
