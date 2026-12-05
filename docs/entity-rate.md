# Update rate of the entities

This page describes how often the entities of DiFluid Microbalance write a new state, and where to get every weight frame.

## Why

The scale sends 4 to 5 weight frames per second while it measures. A state write for each frame loads the Home Assistant event loop and fills the recorder. Dashboards and history do not need more than two values per second. Automations on short weight windows are different, see "Automations" below.

## What the entities do

| Entity | Rule |
|---|---|
| **Weight**, **Flow rate**, **Timer** | Normally at most one write every 0.5 s. A final value after standstill, a tare, a unit change and connection changes write at once. |
| All other entities | A write only when their own state or attributes change. A weight frame does not write them. |

The rule for **Weight**, **Flow rate** and **Timer**:

1. The first change writes at once.
2. A change that comes less than 0.5 s after the last write waits.
3. The waiting value writes when the first frame without a change arrives. The scale stands still then, so this is the final value.
4. If no frame arrives, the waiting value writes 0.5 s after the last write at the latest.
5. These events write at once and do not wait: the first value after the start (`unknown` to a value), the first value after the connection returns, a change of the weight unit (also to or from "Gering", which has no gram value), a tare (the weight goes to zero), a lost connection and the return of the connection.

The values are not changed. Only the number of state writes is smaller. Statistics and history show the written values.

## Automations

A short intermediate value can stay up to 0.5 s before the entity shows it. Use a `for:` of at least 0.5 s in an automation on a weight window (`numeric_state` with `for:`). A shorter `for:` can miss a value that was only briefly in the window.

If you need every frame, use the scale interface (next section).

## Every frame

The scale interface (provider interface) gets every weight frame. It is not limited and it runs before the entities are written. Use it if you need every frame, for example to record a brew. [Coffee Assistant](https://github.com/radecke/ha-coffee-assistant) uses it. The [scale interface documentation](https://github.com/radecke/ha-coffee-assistant/blob/main/docs/scale_provider.md) describes it.

The sensors are not the source for a brew recording. Use the scale interface for this.
