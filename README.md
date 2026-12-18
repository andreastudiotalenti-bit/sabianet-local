# SabiaNet Local

Home Assistant integration for **Sabiana** fan coils connected to a **SabiaNet touch panel**.
It talks to the panel's own web interface on your local network: no cloud, no account.

Unofficial project, not made or supported by Sabiana.

## What you get, for every fan coil

| Type | Entities |
|---|---|
| Thermostat | room temperature, target temperature, off / heat / cool / fan only (auto on 4-pipe units), fan auto / low / medium / high, what it is doing (heating, cooling, fan, idle) |
| Sensors | room temperature, water temperature (T3), T2 temperature (if the probe is fitted), set point in use, fan output 0-10, alarms (text) |
| Binary sensors | thermostat request, fan running, alarm, window contact (IN2), hotel reduction active, electric heater (if fitted), remote off (IN1) |
| Settings (number / switch / select) | summer and winter set points, set point limits, keypad locks, energy saving (on/off and delta T), antifreeze (on/off and temperature), hotel mode (on/off and 3-6 °C reduction), IAQ, thermoregulation hysteresis, proportional bands, T-MB probe offset |
| Installer settings (disabled by default) | fan speed voltages, auto fan voltages, T3 fan thresholds and hysteresis, antistratification times, post-ventilation, T2 change-over, dead zone, T-MB set point range, ±3 mode value, pump times (where present) |
| Diagnostics (disabled by default) | relays 1-7, inputs IN1/IN2, LNC/LNA, season change-over, 0-10 V input, last contact, dip switches, network group, raw counters |
| Button | sync the T-MB keypad clock with Home Assistant |

Data is read every 30 seconds. After a command the integration reads the panel again after 3 and 10 seconds.

## Install (HACS)

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/andreastudiotalenti-bit/sabianet-local`, type *Integration*
2. Search **SabiaNet Local**, download it, restart Home Assistant
3. *Settings → Devices & services → Add integration → SabiaNet Local*, enter the panel's IP address

Tip: give the panel a fixed IP address in your router.

## How it works

- `GET /status`, `/units`, `/groups` on the panel
- `POST /cmd` with `add1`, `add2`, `add3`, `start` and `data`:
  - `start=1792`: on/off, mode, fan, set point, set point limits and keypad locks, always all together;
  - `start=768`: the whole parameter block, as the panel's "advanced settings" page sends it.

  Every command sends back unchanged all the values it does not change, and checks the same ranges the panel's page checks.

Tested with SabiaNet touch panel software 3.2 and Sabiana ECM fan coils (unit type 5003).
The thermostat commands (`1792`) were tried on a real panel; the parameter writes (`768`) follow the panel's own page
but were only tested with a simulated panel. Other unit types (heat pumps, RVU, I/O boards) are ignored.
Slave units are read only (change their master).

The panel's local interface has no password: anyone on your network can use it.

---

## Italiano

Integrazione per Home Assistant che comanda i fan coil **Sabiana** attraverso il **pannello touch SabiaNet**,
dentro casa, senza internet. Per ogni fan coil crea un termostato, i sensori (temperature, ventola, allarmi,
finestra…) e le impostazioni (setpoint estate/inverno, limiti, blocchi tastiera, risparmio energetico, antigelo,
modo Hotel, isteresi, bande proporzionali…). Le impostazioni da installatore sono nascoste: si attivano da
*Impostazioni → Entità*.

Installazione: HACS → *Archivi digitali personalizzati* → `https://github.com/andreastudiotalenti-bit/sabianet-local`
(tipo *Integrazione*) → scarica **SabiaNet Local** → riavvia → *Impostazioni → Dispositivi e servizi → Aggiungi
integrazione → SabiaNet Local* → scrivi l'indirizzo IP del pannello.

Progetto non ufficiale, non realizzato da Sabiana.
