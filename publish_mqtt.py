import json
import time
from typing import Dict, Any, Optional

import paho.mqtt.client as mqtt
# MQTT Configuration
from mqtt_config import (
    MQTT_BROKER,
    MQTT_PORT,
    MQTT_USERNAME,
    MQTT_PASSWORD,
    MQTT_CLIENT_ID,
)
from NovaApi.ListDevices.nbe_list_devices import request_device_list
from NovaApi.ExecuteAction.LocateTracker.location_request import get_location_data_for_device
from ProtoDecoders.decoder import parse_device_list_protobuf, get_canonic_ids

# Home Assistant MQTT Discovery
DISCOVERY_PREFIX = "homeassistant"
DEVICE_PREFIX = "google_find_my"

def on_connect(client, userdata, flags, result_code, properties):
    """Callback when connected to MQTT broker"""
    print(f"Connected to MQTT broker with result code {result_code}")

    if result_code != 0:
        print(f"[MQTT] Connection failed with result code {result_code}")

def ensure_mqtt_connection(client: mqtt.Client) -> None:
    """Ensure the MQTT client is connected before publishing."""
    if client.is_connected():
        return

    print("[MQTT] Client disconnected, reconnecting...")
    client.reconnect()
    print("[MQTT] Reconnected successfully")

def publish_device_config(client: mqtt.Client, device_name: str, canonic_id: str) -> None:
    """Publish Home Assistant MQTT discovery configuration for a device"""
    base_topic = f"{DISCOVERY_PREFIX}/device_tracker/{DEVICE_PREFIX}_{canonic_id}"

    ensure_mqtt_connection(client)

    # Device configuration for Home Assistant
    config = {
        "unique_id": f"{DEVICE_PREFIX}_{canonic_id}",
        "state_topic": f"{base_topic}/state",
        "json_attributes_topic": f"{base_topic}/attributes",
        "source_type": "gps",
        "device": {
            "identifiers": [f"{DEVICE_PREFIX}_{canonic_id}"],
            "name": device_name,
            "model": "Google Find My Device",
            "manufacturer": "Google"
        }
    }
    print(f"{base_topic}/config")
    # Publish discovery config
    r = client.publish(f"{base_topic}/config", json.dumps(config), retain=True)
    return r

def publish_device_state(client: mqtt.Client, device_name: str, canonic_id: str, location_data: Dict) -> Optional[mqtt.MQTTMessageInfo]:
    """Publish device state and attributes to MQTT. Retourne None quand rien n'est publié dans /attributes."""
    base_topic = f"{DISCOVERY_PREFIX}/device_tracker/{DEVICE_PREFIX}_{canonic_id}"

    ensure_mqtt_connection(client)

    if location_data is None:
        # Device not locatable (phone off, out of network, etc.)
        print(f"[WARN] No location returned for {device_name}. Publishing unknown state.")

        client.publish(f"{base_topic}/state", "unknown")

        attributes = {
            "source_type": "gps",
            "last_updated": time.time(),
            "note": "Device unreachable or no recent location"
        }

        return client.publish(f"{base_topic}/attributes", json.dumps(attributes))

    # Normal case (location found)
    lat = location_data.get('latitude')
    lon = location_data.get('longitude')

    if lat is None or lon is None:
        print(f"[WARN] {device_name}: pas de coordonnées (localisation sémantique ?), rien publié.")
        return None

    accuracy = location_data.get('accuracy')
    altitude = location_data.get('altitude')
    timestamp = location_data.get('timestamp', time.time())

    client.publish(f"{base_topic}/state", "unknown")

    attributes = {
        "latitude": lat,
        "longitude": lon,
        "altitude": altitude,
        "gps_accuracy": accuracy,
        "source_type": "gps",
        "last_updated": timestamp
    }

    return client.publish(f"{base_topic}/attributes", json.dumps(attributes))

def main():
    # Initialize MQTT client
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, MQTT_CLIENT_ID)
    client.on_connect = on_connect

    if MQTT_USERNAME and MQTT_PASSWORD:
        client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
    
    try:
        client.connect(MQTT_BROKER, MQTT_PORT)
        client.loop_start()
        
        print("Loading devices...")
        result_hex = request_device_list()
        device_list = parse_device_list_protobuf(result_hex)
        canonic_ids = get_canonic_ids(device_list)
        
        print(f"Found {len(canonic_ids)} devices")
        
        # Publish discovery config and state for each device
        for device_name, canonic_id in canonic_ids:
            print(f"Processing device: {device_name}")
            
            # Publish discovery configuration
            msg_info = publish_device_config(client, device_name, canonic_id)
            msg_info.wait_for_publish()
            
            # Get and publish location data
            location_data = get_location_data_for_device(canonic_id, device_name)
            msg_info = publish_device_state(client, device_name, canonic_id, location_data)
            if msg_info:
                msg_info.wait_for_publish()

            print(f"Published data for {device_name}")
            
        print("\nAll devices have been published to MQTT")
        print("Devices will now be discoverable in Home Assistant")
        print("You may need to restart Home Assistant or trigger device discovery")
        
    except Exception as e:
        print(f"Error: {e}")
    finally:
        client.loop_stop()
        client.disconnect()

if __name__ == '__main__':
    main()
