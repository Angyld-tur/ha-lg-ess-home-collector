# LG ESS Home Modbus Collector

This Home Assistant Add-on connects to an LG ESS Home 10 series inverter via Modbus TCP (default port `6502`) to collect power and battery metrics based on the official LG SunSpec implementation (v1.3), and publishes them to an MQTT broker.

## Configuration

The add-on can be configured through the Home Assistant UI. The following options are available:

- `inverter_ip`: The IP address of your LG ESS Home 10 inverter.
- `inverter_port`: The Modbus TCP port (default is `6502`).
- `mqtt_host`: The IP address or hostname of your MQTT broker.
- `mqtt_port`: The MQTT broker port (default is `1883`).
- `mqtt_user`: (Optional) MQTT username.
- `mqtt_password`: (Optional) MQTT password.
- `target_topic`: The MQTT topic where the JSON payload will be published (default: `lg_ess/metrics`).
- `poll_interval`: How often to poll the inverter in seconds (default: `10`).
- `inverter_base_load`: The base power consumption of the inverter in Watts (default: `45`).
- `inverter_loss_percentage`: The percentage of converted DC power lost as heat (default: `3.5`).
- `publish_mode`: Set to `changes_only` to reduce MQTT traffic, or `all` to publish every interval unconditionally (default: `all`).
- `publish_heartbeat`: If `publish_mode` is `changes_only`, force an update every X seconds to prevent sensors from going offline (default: `60`).
- `state_file_path`: Absolute path to store persistent energy counters (default: `/data/state.json`).

### Collected Metrics

The add-on continuously polls the designated SunSpec models to provide a comprehensive dataset:

**Grid / Power Meter (Model 64256)**
- Grid Consumption Power (W)
- Grid Feed-in Power (W)
- Grid Purchase Energy (Wh, Lifetime)
- Grid Feed-in Energy (Wh, Lifetime)
- PV Generation Energy (Wh, Lifetime)

**Inverter / PV Data (Model 103)**
- Inverter Operating Status (Text: MPPT, Sleeping, Fault, etc.)
- PV Generation Power (W)
- PV Voltage (V)
- AC Voltage Phase A, B, C (V)
- AC Current Phase A, B, C (A)
- AC Frequency (Hz)
- Cabinet Temperature (°C)
- Transformer Temperature (°C)

**Battery Telemetry (Model 802 & Computed)**
- Battery Operating Status (Text: Charging, Discharging, Empty, Full, etc.)
- Battery State of Charge (SoC %)
- Battery Depth of Discharge (DoD %)
- Battery Charging Power (W)
- Battery Discharging Power (W)
- Battery Voltage (V)
- Battery Current (A)
- Battery Charging Energy (Wh, Riemann Integral Session Total)
- Battery Discharging Energy (Wh, Riemann Integral Session Total)

**Computed Home Metrics**
- Home Consumption Power (W) (Calculated dynamically using exact flow logic)
- Inverter Self Consumption Power (W) (Power lost due to inverter conversion/standby, estimated via heuristic)
- Home Consumption Energy (Wh) (Riemann sum for Home Assistant Energy Dashboard, persisted across restarts)
- Inverter Self Consumption Energy (Wh) (Riemann sum for Home Assistant Energy Dashboard, persisted across restarts)

## Home Assistant Integration

This add-on supports **MQTT Auto-Discovery**, **MQTT Availability (LWT)**, and **Dynamic Device Registry**. 

As soon as it successfully connects to your MQTT broker and Modbus Inverter, it will extract the actual **Hardware Serial Number, Firmware Version, Manufacturer, and Model** straight from the inverter's memory. It will then automatically register a new device in your Home Assistant Devices list using your exact hardware details, complete with all the individual sensors natively populated! You do NOT need to write any manual YAML configuration.

If the Add-on is stopped or the Inverter goes completely offline, Home Assistant will be notified immediately via the MQTT Availability feature, and all sensors will turn gray ("Unavailable") instead of freezing on old values.

The add-on publishes a JSON payload to the `target_topic` every `poll_interval` seconds containing all the requested metrics, including the newly added AC Voltage, Frequencies, and Lifetime Energy metrics.

## Self-Consumption Calculation

Because the LG ESS Home system's grid meter measures power at the main grid tie-in, the computed "Home Consumption" (`PV + Battery + Grid`) accurately reflects the actual load of the house. This is because LG's firmware mathematically balances its reported DC measurements (PV and Battery) against its AC output, effectively erasing the physical heat loss of the inverter from the Modbus data stream.

Because the true physical loss is not exposed by the hardware over Modbus, this add-on isolates the inverter's self-consumption using a purely mathematical **heuristic** model.

The heuristic method assumes a base standby load and adds a conversion loss percentage based on the total active DC power (PV + Battery activity). This provides a very clean, stable graph in Home Assistant without erratic spikes.

You can customize the heuristic formula via the configuration:
- **`inverter_base_load`**: Constant baseline power draw (e.g. 45W).
- **`inverter_loss_percentage`**: Variable efficiency loss (e.g. 3.5%).

## Advanced Architecture Features
This add-on uses a high-performance Python `asyncio` architecture to ensure maximum reliability:
- **Real-Time Web Dashboard (Ingress):** Features a premium, dynamic web UI built right into Home Assistant. Provides an animated, glassmorphism dashboard that fetches metrics directly from the internal API every 2 seconds.
- **Modbus Batch Reading:** Reduces network load by reading Modbus registers in large blocks rather than sequentially.
- **Delta-Publishing:** (Configurable) Reduces Home Assistant database bloat by only publishing data over MQTT when values meaningfully change.
- **State Persistence:** Calculated Energy counters (Wh) are persisted to disk so they survive add-on restarts.
- **Exponential Backoff:** Gracefully handles inverter disconnects or updates without spamming the network.

