# Upgrading from DiFluid 0.7.0 / 1.0.0b

With 1.0.0, DiFluid Microbalance is only a scale integration. These brew features moved to the separate integration **[Coffee Assistant](https://github.com/radecke/ha-coffee-assistant)**:

- brew recording and history
- the brew card
- auto-stop
- pump profiles and pump throttle
- beans and recipes
- the profile editor

The complete upgrade guide is in Coffee Assistant: **[From DiFluid 0.7.0 / 1.0.0b to DiFluid 1.0.0 + Coffee Assistant 1.0.0](https://github.com/radecke/ha-coffee-assistant/blob/main/docs/upgrading.md)**. It contains these items:

- the steps
- the new name of each old entity ID, service, event, websocket command and card name
- what occurs when you return to the old version

## In short

1. **Make a backup** of Home Assistant. The backup must contain at minimum `.storage/core.config_entries` and `.storage/difluid_scale.*`.
2. **Update DiFluid Microbalance to 1.0.0**.
3. Restart Home Assistant.

   At the first start, the integration does these steps:

   - It removes the brew entities from the entity registry. The entities of the scale stay: weight, flow rate, timer, battery, device state, connected, tare, timer buttons, auto timer start/stop, weight unit, key press.
   - It removes the old resource of the brew card `/difluid_scale/…` from your dashboards.
   - It shows the repair issue *Brew features of {name} moved to Coffee Assistant*. `{name}` is the name of your scale.
   - It does **not** change your stored brews, learned stop model, beans, recipes and options yet.
4. **Install Coffee Assistant**.
5. Add a station with **Import data from DiFluid** (German: *Daten aus DiFluid übernehmen*).
6. Give the station the same name as your old scale. Then the entity IDs stay the same.
7. **Update dashboards, automations and scripts** with the tables of the [upgrade guide](https://github.com/radecke/ha-coffee-assistant/blob/main/docs/upgrading.md).

After the import, DiFluid deletes its old stores and brew options. Then the repair issue disappears.

## Going back

- DiFluid 1.0.0 stores its config entry as version 1.6. DiFluid 0.7.0 and 1.0.0b9 convert only entries with an older minor version. Thus they load an entry at version 1.6 without changes.
- **Before the import**, DiFluid deleted no data. The older version loads its stores and options again and creates its brew entities again.
- **After the import**, DiFluid deleted its old stores and brew options. The older version starts without brews, learned stop model, beans and recipes. To get them again, restore your backup.
