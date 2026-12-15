# Panel T300 · VDA5050

Interfaz para **ver y controlar el robot Pudu T300** del aula usando el protocolo **VDA5050** sobre **MQTT**.

![Panel T300](captura_panel.jpg)

## Qué hace

- Muestra en tiempo real el **mapa del aula** con la posición del robot, su rastro y la ruta de la tarea.
- **Batería**, modo (automático o manual) y movimiento del robot. Avisos si el robot está en manual o tiene cargado otro mapa.
- **Dar órdenes al robot** en dos pasos (elegir destino y enviar, siempre con confirmación), pausar, reanudar y cancelar; en «Más opciones», elevador, ruedas y formato de la orden.
- **Misiones** y **ruta del mapa** punto a punto (des_01 → des_02 → des_03 → des_04 → ini_01), con el mapa del equipo **MapaEquipo04**.
- Lista de **todas las órdenes que recibe el robot**, de este panel o de otros ordenadores, con su resultado.
- Pestaña **Avanzado**: estadísticas de la sesión (con exportación a CSV), tarea actual, errores traducidos al español, acciones y registro.

## Cómo funciona

```
Navegador (localhost:8050) ⇄ panel_t300.py (puente, paho-mqtt) ⇄ Broker MQTT 10.10.70.180:1883 ⇄ Robot T300
```

Un navegador no puede usar MQTT por TCP directamente, así que `panel_t300.py` hace de puente entre el broker y la interfaz.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `Abrir Panel T300 sin ADB.bat` | Arranca el panel con doble clic (Windows). |
| `panel_t300.py` | Puente MQTT ↔ navegador. |
| `Panel T300 sin ADB.html` | Pantallas del panel y mapa (no se abre directamente: lo abre el `.bat`). |
| `robot_de_mentira.py` | Robot T300 simulado para hacer pruebas. |
| `mosquitto_clase.conf` | Ejemplo de configuración de un broker Mosquitto propio. |
| `Panel T300 - especificaciones_irene_soto.pdf` | Documentación completa del programa. |
| `Panel T300 - spec-driven_irene_soto.pdf` | Especificación previa (requisitos), resumida. |

## Requisitos

- Windows con **Python 3** (marcar «Add Python to PATH» al instalar).
- La librería **paho-mqtt** (el `.bat` la instala sola la primera vez).
- Estar en la misma red que el broker y el robot.

## Puesta en marcha

**Dónde se arranca:** en tu ordenador, no en GitHub.

1. **Descargar** el proyecto: en esta página, botón verde **Code → Download ZIP**.
2. **Descomprimir** el ZIP en una carpeta (por ejemplo, en el Escritorio). Los archivos tienen que estar todos juntos en la misma carpeta.
3. En el robot, cargar el mapa **MapaEquipo04** y dejar delante la pantalla **VDA5050**.
4. En esa carpeta, hacer **doble clic en `Abrir Panel T300 sin ADB.bat`**. Se abre una ventana negra (no cerrarla mientras se usa el panel) y el panel aparece solo en el navegador, en `http://localhost:8050`.
5. Comprobar arriba **Broker: conectado** y **Robot: en línea**.
6. Para mandar órdenes: en **Dar órdenes al robot**, elegir el destino y pulsar **Enviar ➜**.

Para cerrar el panel, cerrar la ventana negra.

> **Importante:** el archivo `Panel T300 sin ADB.html` no se puede ver aquí en GitHub ni funciona abriéndolo con doble clic. Hay que arrancarlo siempre con `Abrir Panel T300 sin ADB.bat`, que lanza `panel_t300.py` y abre el panel en el navegador.

Para usar otro broker: botón **Conexión** del panel, o editar la IP en el `.bat`.

## Protocolo

Temas: `VDA/V2.0.0/T300/001/robot/{state, visualization, connection, factsheet, order, instantActions}`.
Los detalles del formato de las órdenes, las acciones y los errores 900xx están en el PDF de especificaciones.

---

Irene Sara Soto Santos · Grupo 4 · IES La Misericordia · Curso de especialización en Robótica Colaborativa.
Desarrollado con ayuda de IA (Claude, de Anthropic).
