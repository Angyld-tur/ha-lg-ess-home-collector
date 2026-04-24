const API_URL = './api/metrics';
let pollingTimer = null;

async function fetchMetrics() {
    try {
        const response = await fetch(API_URL);
        if (!response.ok) throw new Error('Network response was not ok');
        const data = await response.json();
        
        updateDashboard(data);
        setConnectionState(true);
    } catch (error) {
        console.error('Failed to fetch metrics:', error);
        setConnectionState(false);
    }
}

function setConnectionState(connected) {
    const dot = document.getElementById('connection-dot');
    const text = document.getElementById('connection-text');
    if (connected) {
        dot.className = 'dot green';
        text.textContent = 'Live';
    } else {
        dot.className = 'dot red';
        text.textContent = 'Disconnected';
    }
}

function formatValue(val) {
    if (val === undefined || val === null) return '--';
    return parseFloat(val).toLocaleString();
}

function updateDashboard(data) {
    // PV Power
    const pvPower = data.pv_generation_power || 0;
    document.getElementById('val-pv_generation_power').textContent = `${formatValue(pvPower)} W`;
    
    // Home Consumption
    const homePower = data.home_consumption_power || 0;
    document.getElementById('val-home_consumption_power').textContent = `${formatValue(homePower)} W`;
    
    // Grid Power
    const gridPower = (data.grid_consumption_power || 0) - (data.grid_feed_in_power || 0);
    const gridEl = document.getElementById('val-grid_power');
    gridEl.textContent = `${Math.abs(gridPower).toLocaleString()} W`;
    document.getElementById('node-grid').querySelector('.label').textContent = gridPower >= 0 ? 'Grid Import' : 'Grid Export';

    // Battery Power
    const batPower = (data.battery_discharging_power || data.battery_consumption_power || 0) - (data.battery_charging_power || 0);
    const batEl = document.getElementById('val-battery_power');
    batEl.textContent = `${Math.abs(batPower).toLocaleString()} W`;
    
    // Inverter status
    document.getElementById('val-inverter_status').textContent = data.inverter_status || '--';
    document.getElementById('val-battery_soc').textContent = `${data.battery_soc || 0}%`;

    // Flow diagram animations
    document.getElementById('node-pv').className = `flow-node ${pvPower > 0 ? 'active' : ''}`;
    
    const gridNode = document.getElementById('node-grid');
    gridNode.className = 'flow-node';
    if (gridPower > 0) gridNode.classList.add('active-charge');
    else if (gridPower < 0) gridNode.classList.add('active-discharge');
    
    const batNode = document.getElementById('node-battery');
    batNode.className = 'flow-node';
    if (batPower > 0) batNode.classList.add('active-discharge');
    else if (batPower < 0) batNode.classList.add('active-charge');
    
    document.getElementById('node-home').className = `flow-node ${homePower > 0 ? 'active' : ''}`;
    
    // Metrics updates
    const metrics = [
        ['inverter_ac_power', ' W'],
        ['inverter_self_consumption_power', ' W'],
        ['cabinet_temperature', ' °C'],
        ['transformer_temperature', ' °C'],
        ['ac_frequency', ' Hz'],
        ['pv_voltage', ' V'],
        ['battery_dod', ' %'],
        ['battery_voltage', ' V'],
        ['battery_current', ' A'],
        ['pv_generation_energy', ' Wh'],
        ['grid_purchase_energy', ' Wh'],
        ['grid_feed_in_energy', ' Wh'],
        ['home_consumption_energy', ' Wh'],
        ['battery_charging_energy', ' Wh'],
        ['battery_discharging_energy', ' Wh']
    ];

    metrics.forEach(([key, unit]) => {
        const el = document.getElementById(`val-${key}`);
        if (el && data[key] !== undefined) {
            el.textContent = `${formatValue(data[key])}${unit}`;
        }
    });

    const batStatusEl = document.getElementById('val-battery_status');
    if (batStatusEl) batStatusEl.textContent = data.battery_status || '--';

    const progress = document.getElementById('battery-progress');
    if (progress && data.battery_soc !== undefined) {
        progress.style.width = `${data.battery_soc}%`;
    }
}

fetchMetrics();
pollingTimer = setInterval(fetchMetrics, 2000);
