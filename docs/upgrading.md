# Upgrading from DiFluid 0.7.0 / 1.0.0b

With 1.0.0 DiFluid Microbalance is a pure scale integration. Brew recording and history, the brew card, auto-stop, pump profiles and pump throttle, beans, recipes and the profile editor moved to the separate integration **[Coffee Assistant](https://github.com/radecke/ha-coffee-assistant)**.

The complete upgrade guide, with the steps, the mapping of every old entity ID, service, event, websocket command and card name to the new one, and what happens when you go back, is in Coffee Assistant: **[From DiFluid 0.7.0 / 1.0.0b to DiFluid 1.0.0 + Coffee Assistant 1.0.0](https://github.com/radecke/ha-coffee-assistant/blob/main/docs/upgrading.md)**.

## In short

1. **Back up** Home Assistant (at least `.storage/core.config_entries` and `.storage/difluid_scale.*`).
2. **Update DiFluid Microbalance to 1.0.0** and restart. On the first start it removes the brew entities from the entity registry (the entities of the scale stay: weight, flow rate, timer, battery, device state, connected, tare, timer buttons, auto timer start/stop, weight unit, key press) and removes the old brew card resource `/difluid_scale/…` from your dashboards. It shows a repair issue *Brew features moved to Coffee Assistant*. Your stored brews, learning, beans, recipes and options are **not** touched yet.
3. **Install Coffee Assistant** and add a station with **Import data from DiFluid** (German: *Daten aus DiFluid übernehmen*). Name it like your old scale to keep the entity IDs.
4. **Update dashboards, automations and scripts** with the mapping tables of the [upgrade guide](https://github.com/radecke/ha-coffee-assistant/blob/main/docs/upgrading.md).
5. After the import DiFluid deletes its old stores and brew options, and the repair issue disappears.

## Going back

- DiFluid 1.0.0 stores its config entry as version 1.6. DiFluid 0.7.0 and 1.0.0b9 only convert entries with an older minor version, so they load an entry that is already at 1.6 without changing it.
- **Before the import**, nothing was deleted: the older version loads its stores and options again and creates its brew entities again.
- **After the import**, DiFluid has deleted its old stores and brew options; the older version starts without brews, learning, beans and recipes. Restore your backup to get them back.
