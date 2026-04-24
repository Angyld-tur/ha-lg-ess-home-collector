import os
import json
import time
import logging
import signal
import sys
import math
import requests
import asyncio
import aiomqtt
from aiohttp import web
from pymodbus.client import AsyncModbusTcpClient
from pymodbus.payload import BinaryPayloadDecoder
from pymodbus.constants import Endian

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

CONFIG_PATH = '/data/options.json'

latest_metrics = {}

async def api_metrics(request):
    return web.json_response(latest_metrics)

async def start_web_server():
    app = web.Application()
    app.router.add_get('/api/metrics', api_metrics)
    
    web_dir = '/web' if os.path.isdir('/web') else 'web' if os.path.isdir('web') else None
    
    if web_dir:
        # Serve index.html explicitly for the root route
        async def index_handler(request):
            return web.FileResponse(os.path.join(web_dir, 'index.html'))
        app.router.add_get('/', index_handler)
        app.router.add_static('/', web_dir)
        
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', 8099)
    await site.start()
    logging.info("Web Dashboard started on port 8099")
    return runner

def load_config():
    try:
        with open(CONFIG_PATH, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        logging.warning("Config file not found, trying to proceed with defaults.")
        return {}

def get_ha_mqtt_config():
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    try:
        headers = {"Authorization": f"Bearer {token}"}
        res = requests.get("http://supervisor/services/mqtt", headers=headers, timeout=5)
        if res.status_code == 200:
            return res.json().get("data", {})
    except Exception as e:
        logging.warning(f"Could not fetch MQTT credentials from Supervisor API: {e}")
    return None

def load_state(filepath):
    if os.path.exists(filepath):
        try:
            with open(filepath, 'r') as f:
                return json.load(f)
        except Exception as e:
            logging.error(f"Error loading state from {filepath}: {e}")
    return {}

def save_state(filepath, state):
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, 'w') as f:
            json.dump(state, f)
    except Exception as e:
        logging.error(f"Error saving state to {filepath}: {e}")

async def read_string(client, address, count, slave):
    try:
        res = await client.read_holding_registers(address=address, count=count, slave=slave)
        if not res.isError():
            decoder = BinaryPayloadDecoder.fromRegisters(res.registers, byteorder=Endian.BIG, wordorder=Endian.BIG)
            return decoder.decode_string(count * 2).decode('utf-8', errors='ignore').strip('\x00').strip()
    except Exception as e:
        logging.error(f"Error reading string at {address}: {e}")
    return None

async def publish_discovery(mqtt_client, target_topic, availability_topic, device_info, poll_interval):
    sensors = [
        {"id": "grid_consumption_power", "name": "Grid Consumption Power", "unit": "W", "class": "power", "state_class": "measurement", "icon": "mdi:transmission-tower-export"},
        {"id": "grid_feed_in_power", "name": "Grid Feed-in Power", "unit": "W", "class": "power", "state_class": "measurement", "icon": "mdi:transmission-tower-import"},
        {"id": "grid_purchase_energy", "name": "Grid Purchase Energy", "unit": "Wh", "class": "energy", "state_class": "total_increasing"},
        {"id": "grid_feed_in_energy", "name": "Grid Feed-in Energy", "unit": "Wh", "class": "energy", "state_class": "total_increasing"},
        {"id": "pv_generation_energy", "name": "PV Generation Energy", "unit": "Wh", "class": "energy", "state_class": "total_increasing"},
        
        {"id": "pv_generation_power", "name": "PV Generation Power", "unit": "W", "class": "power", "state_class": "measurement", "icon": "mdi:solar-power"},
        {"id": "pv_voltage", "name": "PV Voltage", "unit": "V", "class": "voltage", "state_class": "measurement"},
        {"id": "ac_voltage_a", "name": "AC Voltage Phase A", "unit": "V", "class": "voltage", "state_class": "measurement"},
        {"id": "ac_voltage_b", "name": "AC Voltage Phase B", "unit": "V", "class": "voltage", "state_class": "measurement"},
        {"id": "ac_voltage_c", "name": "AC Voltage Phase C", "unit": "V", "class": "voltage", "state_class": "measurement"},
        {"id": "ac_current_a", "name": "AC Current Phase A", "unit": "A", "class": "current", "state_class": "measurement"},
        {"id": "ac_current_b", "name": "AC Current Phase B", "unit": "A", "class": "current", "state_class": "measurement"},
        {"id": "ac_current_c", "name": "AC Current Phase C", "unit": "A", "class": "current", "state_class": "measurement"},
        {"id": "ac_frequency", "name": "AC Frequency", "unit": "Hz", "class": "frequency", "state_class": "measurement"},
        {"id": "cabinet_temperature", "name": "Cabinet Temperature", "unit": "°C", "class": "temperature", "state_class": "measurement"},
        {"id": "transformer_temperature", "name": "Transformer Temperature", "unit": "°C", "class": "temperature", "state_class": "measurement"},

        {"id": "battery_soc", "name": "Battery SoC", "unit": "%", "class": "battery", "state_class": "measurement"},
        {"id": "battery_dod", "name": "Battery Depth of Discharge", "unit": "%", "class": "battery", "state_class": "measurement"},
        {"id": "battery_consumption_power", "name": "Battery Discharging Power", "unit": "W", "class": "power", "state_class": "measurement", "icon": "mdi:battery-arrow-down"},
        {"id": "battery_charging_power", "name": "Battery Charging Power", "unit": "W", "class": "power", "state_class": "measurement", "icon": "mdi:battery-arrow-up"},
        {"id": "battery_discharging_energy", "name": "Battery Discharging Energy", "unit": "Wh", "class": "energy", "state_class": "total_increasing"},
        {"id": "battery_charging_energy", "name": "Battery Charging Energy", "unit": "Wh", "class": "energy", "state_class": "total_increasing"},
        {"id": "battery_voltage", "name": "Battery Voltage", "unit": "V", "class": "voltage", "state_class": "measurement"},
        {"id": "battery_current", "name": "Battery Current", "unit": "A", "class": "current", "state_class": "measurement"},
        
        {"id": "home_consumption_power", "name": "Home Consumption Power", "unit": "W", "class": "power", "state_class": "measurement", "icon": "mdi:home-lightning-bolt"},
        {"id": "inverter_self_consumption_power", "name": "Inverter Self Consumption Power", "unit": "W", "class": "power", "state_class": "measurement", "icon": "mdi:lightning-bolt-outline"},
        {"id": "home_consumption_energy", "name": "Home Consumption Energy", "unit": "Wh", "class": "energy", "state_class": "total_increasing"},
        {"id": "inverter_self_consumption_energy", "name": "Inverter Self Consumption Energy", "unit": "Wh", "class": "energy", "state_class": "total_increasing"}
    ]
    
    text_sensors = [
        {"id": "inverter_status", "name": "Inverter Status", "icon": "mdi:information"},
        {"id": "battery_status", "name": "Battery Status", "icon": "mdi:information"}
    ]

    expire_after = max(30, poll_interval * 3)

    for sensor in sensors:
        topic = f"homeassistant/sensor/lg_ess/{sensor['id']}/config"
        payload = {
            "name": sensor['name'],
            "state_topic": target_topic,
            "value_template": f"{{{{ value_json.{sensor['id']} }}}}",
            "unit_of_measurement": sensor['unit'],
            "device_class": sensor['class'],
            "state_class": sensor['state_class'],
            "unique_id": f"lg_ess_{sensor['id']}",
            "availability_topic": availability_topic,
            "expire_after": expire_after,
            "device": device_info
        }
        if "icon" in sensor:
            payload["icon"] = sensor["icon"]
        await mqtt_client.publish(topic, payload=json.dumps(payload), retain=True)

    for sensor in text_sensors:
        topic = f"homeassistant/sensor/lg_ess/{sensor['id']}/config"
        payload = {
            "name": sensor['name'],
            "state_topic": target_topic,
            "value_template": f"{{{{ value_json.{sensor['id']} }}}}",
            "icon": sensor['icon'],
            "unique_id": f"lg_ess_{sensor['id']}",
            "availability_topic": availability_topic,
            "expire_after": expire_after,
            "device": device_info
        }
        await mqtt_client.publish(topic, payload=json.dumps(payload), retain=True)

    logging.info(f"Published MQTT auto-discovery configs (Expire after: {expire_after}s).")

def safe_round(val, decimals=2):
    return round(float(val), decimals)

INVERTER_STATES = {
    1: "Off", 2: "Sleeping", 3: "Starting", 4: "MPPT",
    5: "Throttled", 6: "Shutting Down", 7: "Fault", 8: "Standby"
}

BATTERY_STATES = {
    1: "Off", 2: "Empty", 3: "Discharging", 4: "Charging",
    5: "Full", 6: "Holding", 7: "Testing"
}

async def run():
    config = load_config()

    inverter_ip = config.get('inverter_ip', '192.168.1.100')
    inverter_port = config.get('inverter_port', 6502)
    modbus_unit_id = config.get('modbus_unit_id', 1)
    target_topic = config.get('target_topic', 'lg_ess/metrics')
    availability_topic = config.get('target_topic', 'lg_ess/metrics') + "/status"
    poll_interval = config.get('poll_interval', 10)
    mqtt_auto_discovery = config.get('mqtt_auto_discovery', True)
    
    inverter_base_load = float(config.get('inverter_base_load', 45.0))
    inverter_loss_percentage = float(config.get('inverter_loss_percentage', 3.5))
    publish_mode = config.get('publish_mode', 'all')
    publish_heartbeat = config.get('publish_heartbeat', 60)
    state_file_path = config.get('state_file_path', '/data/state.json')
    
    log_level_str = config.get('log_level', 'info').upper()
    log_level = getattr(logging, log_level_str, logging.INFO)
    logging.getLogger().setLevel(log_level)
    
    ha_mqtt = get_ha_mqtt_config()
    if ha_mqtt:
        mqtt_host = ha_mqtt.get('host')
        mqtt_port = ha_mqtt.get('port')
        mqtt_user = ha_mqtt.get('username')
        mqtt_password = ha_mqtt.get('password')
    else:
        mqtt_host = config.get('mqtt_host')
        mqtt_port = config.get('mqtt_port', 1883)
        mqtt_user = config.get('mqtt_user', '')
        mqtt_password = config.get('mqtt_password', '')

    if not mqtt_host:
        logging.error("No MQTT host specified. Exiting.")
        sys.exit(1)

    state = load_state(state_file_path)
    battery_charging_energy_wh = state.get('battery_charging_energy_wh', 0.0)
    battery_discharging_energy_wh = state.get('battery_discharging_energy_wh', 0.0)
    home_consumption_energy_wh = state.get('home_consumption_energy_wh', 0.0)
    inverter_self_consumption_energy_wh = state.get('inverter_self_consumption_energy_wh', 0.0)

    shutdown_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    
    def handle_sigint():
        logging.info("Received termination signal.")
        shutdown_event.set()
        
    loop.add_signal_handler(signal.SIGINT, handle_sigint)
    loop.add_signal_handler(signal.SIGTERM, handle_sigint)

    device_info = {
        "identifiers": ["lg_ess_home_10"],
        "name": "LG ESS Home 10",
        "manufacturer": "LG Electronics",
        "model": "ESS Home 8/10"
    }
    
    device_info_fetched = False

    web_runner = await start_web_server()

    while not shutdown_event.is_set():
        try:
            will = aiomqtt.Will(topic=availability_topic, payload=b"offline", retain=True)
            async with aiomqtt.Client(hostname=mqtt_host, port=mqtt_port, username=mqtt_user, password=mqtt_password, will=will) as mqtt_client:
                logging.info("Connected to MQTT broker.")
                await mqtt_client.publish(availability_topic, payload=b"online", retain=True)
                
                modbus_client = AsyncModbusTcpClient(inverter_ip, port=inverter_port, timeout=3)
                
                last_poll_time = time.time()
                last_publish_time = 0
                last_payload = {}
                consecutive_errors = 0
                
                while not shutdown_event.is_set():
                    if not modbus_client.connected:
                        await modbus_client.connect()
                        if modbus_client.connected:
                            logging.info("Connected to Modbus inverter.")
                            if not device_info_fetched:
                                manufacturer = await read_string(modbus_client, 4, 16, modbus_unit_id)
                                model = await read_string(modbus_client, 20, 16, modbus_unit_id)
                                version = await read_string(modbus_client, 44, 8, modbus_unit_id)
                                serial = await read_string(modbus_client, 52, 16, modbus_unit_id)
                                if serial: device_info["identifiers"] = [f"lg_ess_{serial}"]
                                if manufacturer: device_info["manufacturer"] = manufacturer
                                if model: device_info["name"] = f"{manufacturer} {model}"
                                if version: device_info["sw_version"] = version
                                device_info_fetched = True
                            
                            if mqtt_auto_discovery:
                                await publish_discovery(mqtt_client, target_topic, availability_topic, device_info, poll_interval)

                    if modbus_client.connected:
                        payload = {}
                        try:
                            # BATCH 64256
                            res = await modbus_client.read_holding_registers(address=304, count=20, slave=modbus_unit_id)
                            if not res.isError():
                                regs = res.registers
                                def get_dec_64(addr, cnt):
                                    idx = addr - 304
                                    return BinaryPayloadDecoder.fromRegisters(regs[idx:idx+cnt], byteorder=Endian.BIG, wordorder=Endian.BIG)

                                dec = get_dec_64(304, 2)
                                grid_power = safe_round(dec.decode_32bit_int() / 100.0)
                                payload['grid_consumption_power'] = grid_power if grid_power > 0 else 0
                                payload['grid_feed_in_power'] = abs(grid_power) if grid_power < 0 else 0

                                dec = get_dec_64(313, 4)
                                payload['grid_purchase_energy'] = safe_round(dec.decode_64bit_int() * 10.0)

                                dec = get_dec_64(317, 4)
                                payload['grid_feed_in_energy'] = safe_round(dec.decode_64bit_int() * 10.0)

                                dec = get_dec_64(322, 2)
                                payload['pv_generation_energy'] = safe_round(dec.decode_32bit_uint())

                            # BATCH 103
                            res = await modbus_client.read_holding_registers(address=73, count=36, slave=modbus_unit_id)
                            if not res.isError():
                                regs = res.registers
                                def get_dec_103(addr, cnt):
                                    idx = addr - 73
                                    return BinaryPayloadDecoder.fromRegisters(regs[idx:idx+cnt], byteorder=Endian.BIG, wordorder=Endian.BIG)

                                dec = get_dec_103(84, 2)
                                ac_power_raw = dec.decode_16bit_int()
                                ac_power_sf = dec.decode_16bit_int()
                                if ac_power_sf != -32768:
                                    payload['inverter_ac_power'] = safe_round(ac_power_raw * math.pow(10, ac_power_sf))

                                dec = get_dec_103(80, 3)
                                payload['ac_voltage_a'] = safe_round(dec.decode_16bit_uint() / 10.0)
                                payload['ac_voltage_b'] = safe_round(dec.decode_16bit_uint() / 10.0)
                                payload['ac_voltage_c'] = safe_round(dec.decode_16bit_uint() / 10.0)

                                dec = get_dec_103(73, 3)
                                payload['ac_current_a'] = safe_round(dec.decode_16bit_uint() / 10.0)
                                payload['ac_current_b'] = safe_round(dec.decode_16bit_uint() / 10.0)
                                payload['ac_current_c'] = safe_round(dec.decode_16bit_uint() / 10.0)

                                payload['ac_frequency'] = safe_round(regs[86-73] / 10.0)

                                dec = get_dec_103(103, 3)
                                payload['cabinet_temperature'] = safe_round(dec.decode_16bit_int() / 10.0)
                                dec.skip_bytes(2)
                                payload['transformer_temperature'] = safe_round(dec.decode_16bit_int() / 10.0)

                                payload['pv_voltage'] = safe_round(regs[99-73] / 10.0)

                                dec = get_dec_103(101, 1)
                                payload['pv_generation_power'] = max(0, safe_round(dec.decode_16bit_int() / 1.0))

                                state_code = regs[108-73]
                                payload['inverter_status'] = INVERTER_STATES.get(state_code, f"Unknown ({state_code})")

                            # BATCH 802
                            res = await modbus_client.read_holding_registers(address=249, count=37, slave=modbus_unit_id)
                            if not res.isError():
                                regs = res.registers
                                def get_dec_802(addr, cnt):
                                    idx = addr - 249
                                    return BinaryPayloadDecoder.fromRegisters(regs[idx:idx+cnt], byteorder=Endian.BIG, wordorder=Endian.BIG)

                                payload['battery_soc'] = safe_round(regs[249-249] / 10.0)
                                payload['battery_dod'] = safe_round(regs[250-249] / 10.0)
                                payload['battery_voltage'] = safe_round(regs[272-249] / 10.0)

                                dec = get_dec_802(282, 1)
                                payload['battery_current'] = safe_round(dec.decode_16bit_int() / 10.0)

                                dec = get_dec_802(285, 1)
                                bat_power = safe_round(dec.decode_16bit_int() / 1.0)
                                payload['battery_consumption_power'] = bat_power if bat_power > 0 else 0
                                payload['battery_charging_power'] = abs(bat_power) if bat_power < 0 else 0

                                state_code = regs[254-249]
                                payload['battery_status'] = BATTERY_STATES.get(state_code, f"Unknown ({state_code})")

                            if payload:
                                consecutive_errors = 0
                                
                                current_time = time.time()
                                elapsed_hours = (current_time - last_poll_time) / 3600.0
                                last_poll_time = current_time

                                if 'battery_consumption_power' in payload:
                                    battery_discharging_energy_wh += payload['battery_consumption_power'] * elapsed_hours
                                if 'battery_charging_power' in payload:
                                    battery_charging_energy_wh += payload['battery_charging_power'] * elapsed_hours

                                payload['battery_discharging_energy'] = safe_round(battery_discharging_energy_wh)
                                payload['battery_charging_energy'] = safe_round(battery_charging_energy_wh)

                                home_power = (
                                    payload.get('pv_generation_power', 0)
                                    + payload.get('grid_consumption_power', 0)
                                    - payload.get('grid_feed_in_power', 0)
                                    + payload.get('battery_consumption_power', 0)
                                    - payload.get('battery_charging_power', 0)
                                )
                                payload['home_consumption_power'] = max(0, safe_round(home_power))

                                dc_power_total = payload.get('pv_generation_power', 0) + payload.get('battery_consumption_power', 0)
                                converted_dc = dc_power_total + payload.get('battery_charging_power', 0)
                                
                                if payload.get('inverter_status') == 'Off':
                                    inverter_loss = 0.0
                                else:
                                    inverter_loss = inverter_base_load + (converted_dc * (inverter_loss_percentage / 100.0))
                                
                                payload['inverter_self_consumption_power'] = max(0, safe_round(inverter_loss))

                                home_consumption_energy_wh += payload['home_consumption_power'] * elapsed_hours
                                inverter_self_consumption_energy_wh += payload['inverter_self_consumption_power'] * elapsed_hours

                                payload['home_consumption_energy'] = safe_round(home_consumption_energy_wh)
                                payload['inverter_self_consumption_energy'] = safe_round(inverter_self_consumption_energy_wh)

                                global latest_metrics
                                latest_metrics = payload.copy()

                                should_publish = False
                                if publish_mode == 'changes_only':
                                    if (current_time - last_publish_time) >= publish_heartbeat:
                                        should_publish = True
                                    else:
                                        for k, v in payload.items():
                                            old_v = last_payload.get(k)
                                            if isinstance(v, (int, float)) and isinstance(old_v, (int, float)):
                                                if old_v == 0:
                                                    if v != 0:
                                                        should_publish = True
                                                        break
                                                elif abs(v - old_v) / abs(old_v) > 0.01:
                                                    should_publish = True
                                                    break
                                            else:
                                                if v != old_v:
                                                    should_publish = True
                                                    break
                                else:
                                    should_publish = True

                                if should_publish:
                                    logging.debug(f"Publishing metrics to {target_topic}: {payload}")
                                    await mqtt_client.publish(target_topic, payload=json.dumps(payload))
                                    last_publish_time = current_time
                                    last_payload = payload.copy()
                                    
                                    state = {
                                        "battery_charging_energy_wh": battery_charging_energy_wh,
                                        "battery_discharging_energy_wh": battery_discharging_energy_wh,
                                        "home_consumption_energy_wh": home_consumption_energy_wh,
                                        "inverter_self_consumption_energy_wh": inverter_self_consumption_energy_wh
                                    }
                                    save_state(state_file_path, state)
                            else:
                                raise Exception("Empty payload")
                        except Exception as e:
                            logging.error(f"Error during Modbus polling: {e}")
                            consecutive_errors += 1
                            modbus_client.close()
                    else:
                        consecutive_errors += 1

                    if consecutive_errors > 0:
                        sleep_time = min(60, poll_interval * (2 ** (consecutive_errors - 1)))
                        logging.warning(f"Connection/Polling error. Backing off for {sleep_time}s")
                        await asyncio.sleep(sleep_time)
                    else:
                        await asyncio.sleep(poll_interval)
                        
        except aiomqtt.MqttError as error:
            logging.warning(f"MQTT Error: {error}. Reconnecting in 5s...")
            await asyncio.sleep(5)
            
    # On shutdown
    try:
        await web_runner.cleanup()
        # aiomqtt client might already be disconnected, but we try.
        if 'mqtt_client' in locals():
            await mqtt_client.publish(availability_topic, payload=b"offline", retain=True)
    except:
        pass

def main():
    asyncio.run(run())

if __name__ == '__main__':
    main()
